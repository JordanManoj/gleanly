"""``search(query)``: web search with trust, compliance and provenance on every result.

Pipeline:

1. **Query** every configured backend in parallel (official APIs only; see backends.py).
2. **Fuse** the result lists with reciprocal rank fusion; pages several engines agree on
   rise to the top.
3. **Fetch** the top pages through the normal ``load()`` pipeline, so each result is a
   full :class:`~gleanly.models.Document`: clean Markdown, trust score, AI-use compliance
   verdict and block provenance. robots.txt and per-host rate limits apply as usual.
4. **Rank** v1: how well the page matches the query (whole page, the best 30- and
   80-word passage, the title; names and numbers count double), plus the fused rank,
   weighted by the page's trust score. Pages whose AI use is disallowed can be dropped
   (``exclude_disallowed=True``). Weights chosen on the search benchmark's dev questions
   (``bench/search_tune.py``); on its held-out questions the answer is in the first
   result for 55% (v0: 46%) and in the top 5 for 64% (v0: 61%; any order: 64%).
"""

from __future__ import annotations

import asyncio
import math
import re
from collections.abc import Sequence
from typing import Any

from gleanly.client import Client
from gleanly.config import LoadOptions
from gleanly.errors import AcquisitionError
from gleanly.models import SearchHit, SearchResponse, SearchResult
from gleanly.search.agreement import check_agreement
from gleanly.search.backends import (
    BACKENDS,
    Backend,
    RawHit,
    SearchBackendError,
    default_backends,
    key_terms,
)
from gleanly.search.fusion import fuse, normalise_url

_WORD = re.compile(r"\w+", re.UNICODE)
_STOP_TEXT = (
    "a an and are as at be by for from how in is it of on or that the this to was what "
    "when where which who why with does do did"
)
_STOP = frozenset(_STOP_TEXT.split())
# Ranking v1, weights from bench/search_tune.py (SimpleQA dev questions).
W_FUSION = 0.25  # x 1 / log2(1 + position in the fused list)
W_RELEVANCE = 0.5  # whole page + title, see relevance()
W_PASSAGE_SHORT = 1.0  # best 30-word passage
W_PASSAGE_LONG = 1.0  # best 80-word passage
W_TITLE = 0.5
TRUST_FLOOR = 0.5  # score is scaled by TRUST_FLOOR + (1 - TRUST_FLOOR) * trust
_W_TEXT = W_RELEVANCE + W_PASSAGE_SHORT + W_PASSAGE_LONG + W_TITLE


def _stem(t: str) -> str:
    """Very light English plural folding: "pools" -> "pool", but "glass" stays."""
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def _terms(text: str) -> list[str]:
    return [_stem(t) for t in (m.lower() for m in _WORD.findall(text)) if t not in _STOP]


def relevance(query: str, title: str, text: str) -> float:
    """0-1: share of the query's distinct terms in the page, with a bonus for the title.

    (share in body + 0.5 x share in title) / 1.5, so a page with every term in both its
    text and its title scores 1.
    """
    q = set(_terms(query))
    if not q:
        return 0.0
    body = set(_terms(text))
    head = set(_terms(title))
    in_body = sum(t in body for t in q) / len(q)
    in_title = sum(t in head for t in q) / len(q)
    return (in_body + 0.5 * in_title) / 1.5


def _weights(query: str) -> dict[str, float]:
    """The query's terms; names and numbers (see key_terms) count double."""
    keys = set(_terms(key_terms(query)))
    return {t: (2.0 if t in keys else 1.0) for t in _terms(query)}


def passage(query: str, text: str, window: int = 50) -> float:
    """0-1: weighted share of the query's terms inside the best window of ``window`` words.

    A long page contains every common word somewhere; the answer usually sits where the
    question's words come together.
    """
    w = _weights(query)
    total = sum(w.values())
    if not total:
        return 0.0
    toks = _terms(text)
    counts: dict[str, int] = {}
    best = cur = 0.0
    for i, t in enumerate(toks):
        if t in w:
            counts[t] = counts.get(t, 0) + 1
            if counts[t] == 1:
                cur += w[t]
        if i >= window:
            old = toks[i - window]
            if old in w:
                counts[old] -= 1
                if counts[old] == 0:
                    cur -= w[old]
        best = max(best, cur)
    return best / total


def title_match(query: str, title: str) -> float:
    """0-1: weighted share of the query's terms in the title."""
    w = _weights(query)
    head = set(_terms(title))
    return sum(v for t, v in w.items() if t in head) / (sum(w.values()) or 1.0)


def text_match(query: str, title: str, text: str) -> float:
    """0-1: ranking v1's match of a page to the query (without rank or trust)."""
    score = (
        W_RELEVANCE * relevance(query, title, text)
        + W_PASSAGE_SHORT * passage(query, text, 30)
        + W_PASSAGE_LONG * passage(query, text, 80)
        + W_TITLE * title_match(query, title)
    )
    return score / _W_TEXT


def _resolve(backends: Sequence[str | Backend] | None) -> list[Backend]:
    if backends is None:
        return default_backends()
    out: list[Backend] = []
    for b in backends:
        if isinstance(b, str):
            if b not in BACKENDS:
                raise ValueError(f"Unknown backend {b!r}; choose from {sorted(BACKENDS)}")
            out.append(BACKENDS[b]())
        else:
            out.append(b)
    return out


async def _query_all(
    client: Client, backends: list[Backend], query: str, count: int
) -> tuple[dict[str, list[RawHit]], list[str]]:
    async def one(b: Backend) -> tuple[str, list[RawHit] | str]:
        try:
            return b.name, await b.search(client.http, query, count)
        except SearchBackendError as exc:
            return b.name, str(exc)

    lists: dict[str, list[RawHit]] = {}
    warnings: list[str] = []
    for name, res in await asyncio.gather(*(one(b) for b in backends)):
        if isinstance(res, str):
            warnings.append(f"Backend {name} failed: {res}")
        else:
            lists[name] = res
    return lists, warnings


def _rank(query: str, results: list[SearchResult]) -> None:
    """Score and sort ``results``, which arrive in fused order (best first)."""
    for position, r in enumerate(results, start=1):
        fusion = 1.0 / math.log2(1 + position)
        doc = r.document
        if doc is None:
            match = text_match(query, r.hit.title, r.hit.snippet)
            trust = 0.0
        else:
            match = text_match(query, doc.metadata.title or r.hit.title, doc.markdown)
            trust = doc.quality.score
        r.relevance = round(match, 3)
        base = (W_FUSION * fusion + _W_TEXT * match) / (W_FUSION + _W_TEXT)
        r.score = round(base * (TRUST_FLOOR + (1 - TRUST_FLOOR) * trust), 4)
    results.sort(key=lambda r: -r.score)


async def search_with(
    client: Client,
    query: str,
    *,
    backends: Sequence[str | Backend] | None = None,
    max_results: int = 5,
    candidates: int = 10,
    fetch: bool = True,
    exclude_disallowed: bool = False,
) -> SearchResponse:
    """Run a search with an existing :class:`Client` (shared rate limits and caches)."""
    chosen = _resolve(backends)
    lists, warnings = await _query_all(client, chosen, query, candidates)
    hits: list[SearchHit] = fuse(lists)[: max(candidates, max_results)]
    if not lists:
        warnings.append("No backend answered; nothing to return.")

    async def fetch_one(hit: SearchHit) -> SearchResult:
        if not fetch:
            return SearchResult(hit=hit)
        try:
            return SearchResult(hit=hit, document=await client.aload(hit.url))
        except AcquisitionError as exc:
            return SearchResult(hit=hit, error=str(exc))

    pool = hits[: max_results * 2] if fetch else hits  # fetch a margin for drops/failures
    results = list(await asyncio.gather(*(fetch_one(h) for h in pool)))
    if exclude_disallowed:
        dropped = [
            r for r in results if r.document and r.document.compliance.ai_use == "disallowed"
        ]
        if dropped:
            warnings.append(f"{len(dropped)} result(s) dropped: AI use disallowed by the site.")
        results = [r for r in results if r not in dropped]
    _rank(query, results)
    kept = results[:max_results]
    docs = [(r.hit.url, r.document) for r in kept if r.document is not None]
    agreement = check_agreement(query, docs) if len(docs) >= 2 else None
    return SearchResponse(
        query=query,
        results=kept,
        backends=sorted(lists),
        agreement=agreement,
        warnings=warnings,
    )


async def asearch(
    query: str,
    *,
    backends: Sequence[str | Backend] | None = None,
    max_results: int = 5,
    fetch: bool = True,
    exclude_disallowed: bool = False,
    options: LoadOptions | None = None,
    **overrides: Any,
) -> SearchResponse:
    """Search the web and return cleaned, scored results (async).

    ``backends``: names ("wikipedia", "brave", "searxng") or backend objects; default is
    every backend configured here. Keyword overrides map to :class:`LoadOptions`.
    """
    async with Client(options, **overrides) as client:
        return await search_with(
            client,
            query,
            backends=backends,
            max_results=max_results,
            fetch=fetch,
            exclude_disallowed=exclude_disallowed,
        )


def search(query: str, **kwargs: Any) -> SearchResponse:
    """Search the web and return cleaned, scored results. See :func:`asearch`."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(asearch(query, **kwargs))
    raise RuntimeError(
        "search() was called from a running event loop; use `await asearch(...)` instead."
    )


__all__ = [
    "asearch",
    "normalise_url",
    "passage",
    "relevance",
    "search",
    "search_with",
    "text_match",
    "title_match",
]
