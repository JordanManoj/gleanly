"""Tavily-compatible endpoints, so tools that already speak Tavily's public API (the
Tavily Python client, LangChain's and LlamaIndex's Tavily tools, workflow tools with a
Tavily option) work against a local gleanly: start ``gleanly serve`` and set their API
base URL to ``http://127.0.0.1:8787/tavily``.

Written from Tavily's public API reference only (request and response formats); no Tavily
code is used. Served: ``POST /tavily/search`` and ``POST /tavily/extract``. The paths sit
under ``/tavily`` (Tavily's clients keep a path in the base URL), so they are served next
to gleanly's own API and next to ``--firecrawl``.

What is supported: search ``query``, ``max_results``, ``chunks_per_source``,
``include_raw_content`` (markdown or text), ``include_domains`` (restrict or prefer),
``exclude_domains``, ``include_published_date``; extract ``urls`` (1-20), ``query`` with
``chunks_per_source``, ``format``. Search results are found by gleanly's own backends
(Wikipedia without a key, Brave with ``BRAVE_API_KEY``, SearXNG with ``SEARXNG_URL``) and
every result is loaded through gleanly, so ``content`` is taken from the cleaned page.
Every result also carries a ``gleanly`` object (quality score, AI-use verdict and its
evidence), which Tavily clients ignore.

What is refused with a clear 400 instead of being silently ignored: AI-written answers
(``include_answer``), images, news and finance topics, date filters, exact-match and
strict language filtering. Options about Tavily's hosted service (search depth, cache
age, country and language boosts, auto parameters, favicons, timeouts) are accepted and
ignored.
"""

# No `from __future__ import annotations`: FastAPI reads these hints at runtime.
import asyncio
import re
import time
import uuid
from collections.abc import Callable
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Body  # this module is only imported with the server extra installed

from gleanly.clean.html import markdown_to_plain
from gleanly.config import LoadOptions
from gleanly.errors import AcquisitionError
from gleanly.models import Document
from gleanly.serving import MAX_CHARS, MAX_SEARCH_RESULTS, SourceRefused, check_source

JsonBody = Annotated[dict[str, Any], Body()]
PREFIX = "/tavily"
DEFAULT_MAX_RESULTS = 5  # Tavily's is 10; every gleanly result is a full page load
MAX_EXTRACT_URLS = 20
SEARCH_CHUNK_CHARS = 500
EXTRACT_CHUNK_CHARS = 800

# request fields that would change the answer in ways gleanly cannot honour
_REFUSED = {
    "include_answer": "AI-written answers are not produced by gleanly; read the results",
    "include_images": "image results are not produced by gleanly",
    "include_image_descriptions": "image results are not produced by gleanly",
    "time_range": "date filters are not supported",
    "start_date": "date filters are not supported",
    "end_date": "date filters are not supported",
    "days": "date filters are not supported",
    "filter_by_published_date": "date filters are not supported",
    "exact_match": "exact-match search is not supported",
    "filter_by_language": "strict language filtering is not supported",
}

_WORD = re.compile(r"\w+", re.UNICODE)
_STOP = frozenset(
    re.findall(
        r"\w+",
        "the a an and or of to in on for is are was were be by with at as from that this it "
        "what who when where which how why does do did",
    )
)


class TavilyError(Exception):
    """An error answer in Tavily's shape: ``{"detail": {"error": message}}``."""

    def __init__(self, status: int, message: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra or {}


def _refuse(field: str, why: str) -> TavilyError:
    return TavilyError(400, f"{field}: {why} (unsupported by gleanly).")


def _check_refused(body: dict[str, Any]) -> None:
    for field, why in _REFUSED.items():
        if body.get(field):
            raise _refuse(field, why)


def _terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 1 and w not in _STOP}


def chunks(text: str, size: int) -> list[str]:
    """Paragraphs packed into pieces of about ``size`` characters (long ones are cut)."""
    out: list[str] = []
    cur = ""
    for para in (p.strip() for p in re.split(r"\n\s*\n", text)):
        if not para:
            continue
        while len(para) > size:
            if cur:
                out.append(cur)
                cur = ""
            cut = para.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            out.append(para[:cut].strip())
            para = para[cut:].strip()
        if cur and len(cur) + 2 + len(para) > size:
            out.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        out.append(cur)
    return out


def best_chunks(text: str, query: str, n: int, size: int) -> str:
    """The ``n`` pieces of ``text`` sharing most words with ``query``, in page order,
    joined with `` [...] `` as Tavily does. The whole text when it has no more pieces."""
    pieces = chunks(text, size)
    if len(pieces) <= n:
        return "\n\n".join(pieces)
    want = _terms(query)
    ranked = sorted(range(len(pieces)), key=lambda i: (-len(want & _terms(pieces[i])), i))[:n]
    return " [...] ".join(pieces[i] for i in sorted(ranked))


def plain_text(doc: Document) -> str:
    parts = (markdown_to_plain(b.text) for b in doc.blocks)
    return "\n\n".join(p for p in parts if p) or markdown_to_plain(doc.markdown)


def _host_matches(url: str, domains: list[str]) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    for d in domains:
        d = d.lower().strip().lstrip(".")
        if "://" in d:
            d = (urlsplit(d).hostname or "").lower()
        if d and (host == d or host.endswith("." + d)):
            return True
    return False


def _gleanly_extras(doc: Document) -> dict[str, Any]:
    return {
        "quality": doc.quality.score,
        "warnings": doc.quality.warnings,
        "aiUse": doc.compliance.ai_use,
        "compliance": doc.compliance.model_dump(mode="json", exclude_none=True),
        "fetchedBy": doc.fetch_trace.final_rung,
    }


def _int(body: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    raw = body.get(name)
    if raw is None:
        return default
    try:
        n = int(raw)
    except (TypeError, ValueError) as exc:
        raise TavilyError(400, f"{name}: expected a whole number.") from exc
    return max(low, min(n, high))


def _list(body: dict[str, Any], name: str) -> list[str]:
    raw = body.get(name) or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise TavilyError(400, f"{name}: expected a list of strings.")
    return raw


def _content_format(raw: Any, name: str) -> str | None:
    """None (off), "markdown" or "text"."""
    if raw in (None, False):
        return None
    if raw is True or raw == "markdown":
        return "markdown"
    if raw == "text":
        return "text"
    raise TavilyError(400, f"{name}: markdown or text.")


def add_tavily_routes(
    app: Any, *, options: LoadOptions, key_matches: Callable[[Any], bool]
) -> None:
    """Mount Tavily's ``/search`` and ``/extract`` under ``/tavily`` on the gleanly app."""
    from fastapi import APIRouter, Depends, Request
    from fastapi.responses import JSONResponse

    from gleanly import aload, asearch

    opts = options

    async def check_key(request: Request) -> None:
        if not key_matches(request):
            raise TavilyError(401, "Unauthorized: missing or invalid API key.")

    router = APIRouter(prefix=PREFIX, tags=["Tavily-compatible"], dependencies=[Depends(check_key)])

    @app.exception_handler(TavilyError)
    async def _tv_error(_: Request, err: TavilyError) -> JSONResponse:
        return JSONResponse({"detail": {"error": err.message, **err.extra}}, status_code=err.status)

    @router.post("/search", name="tavily_search")
    async def search(body: JsonBody) -> dict[str, Any]:
        started = time.perf_counter()
        query = body.get("query")
        if not isinstance(query, str) or not query.strip():
            raise TavilyError(400, "query is required.")
        _check_refused(body)
        topic = body.get("topic") or "general"
        if topic != "general":
            raise _refuse("topic", f"{topic!r} search is not available, only general")
        if body.get("include_domains_mode") and not body.get("include_domains"):
            raise TavilyError(400, "include_domains_mode needs include_domains.")
        mode = body.get("include_domains_mode") or "restrict"
        if mode not in ("restrict", "prefer"):
            raise TavilyError(400, "include_domains_mode: restrict or prefer.")
        include, exclude = _list(body, "include_domains"), _list(body, "exclude_domains")
        raw_format = _content_format(body.get("include_raw_content"), "include_raw_content")
        n_chunks = _int(body, "chunks_per_source", 3, 1, 3)
        asked = _int(body, "max_results", DEFAULT_MAX_RESULTS, 0, 1_000)
        n = min(asked, MAX_SEARCH_RESULTS)
        warnings: list[str] = []
        if asked > n:
            warnings.append(f"max_results {asked} lowered to {n}")
        if body.get("safe_search"):
            warnings.append("safe_search is not applied by gleanly's backends")
        results: list[dict[str, Any]] = []
        backends: list[str] = []
        if n > 0:
            # ask for more when results are filtered by domain afterwards
            fetch_n = min(MAX_SEARCH_RESULTS, n * 2) if (include or exclude) else n
            try:
                res = await asearch(query, max_results=fetch_n, options=opts)
            except (AcquisitionError, ValueError) as exc:
                raise TavilyError(400, str(exc)) from exc
            backends, warnings = res.backends, warnings + list(res.warnings)
            found = [r for r in res.results if not (exclude and _host_matches(r.hit.url, exclude))]
            if include and mode == "restrict":
                found = [r for r in found if _host_matches(r.hit.url, include)]
            elif include:
                found.sort(key=lambda r: not _host_matches(r.hit.url, include))
            for r in found[:n]:
                doc = r.document
                item: dict[str, Any] = {
                    "title": r.hit.title,
                    "url": r.hit.url,
                    "content": r.hit.snippet or "",
                    "score": round(max(0.0, min(float(r.score), 1.0)), 6),
                    "raw_content": None,
                }
                if doc is not None:
                    item["title"] = r.hit.title or doc.metadata.title or ""
                    item["content"] = (
                        best_chunks(doc.markdown, query, n_chunks, SEARCH_CHUNK_CHARS)
                        or item["content"]
                    )
                    if raw_format:
                        text = doc.markdown if raw_format == "markdown" else plain_text(doc)
                        item["raw_content"] = text[:MAX_CHARS]
                    if body.get("include_published_date"):
                        item["published_date"] = doc.metadata.published_at
                    item["gleanly"] = _gleanly_extras(doc)
                else:
                    if body.get("include_published_date"):
                        item["published_date"] = None
                    item["gleanly"] = {"error": r.error}
                results.append(item)
            if include and mode == "restrict" and len(results) < n:
                warnings.append("fewer results: include_domains filters gleanly's results")
        out: dict[str, Any] = {
            "query": query,
            "answer": None,
            "images": [],
            "results": results,
            "follow_up_questions": None,
            "response_time": round(time.perf_counter() - started, 2),
            "request_id": str(uuid.uuid4()),
            "gleanly": {"backends": backends, "warnings": warnings},
        }
        if body.get("include_usage"):
            out["usage"] = {"credits": 0}
        return out

    @router.post("/extract", name="tavily_extract")
    async def extract(body: JsonBody) -> dict[str, Any]:
        started = time.perf_counter()
        raw = body.get("urls")
        urls = [raw] if isinstance(raw, str) else raw
        if not isinstance(urls, list) or not urls or not all(isinstance(u, str) for u in urls):
            raise TavilyError(400, "urls is required: a URL or a list of 1-20 URLs.")
        if len(urls) > MAX_EXTRACT_URLS:
            raise TavilyError(400, f"Max {MAX_EXTRACT_URLS} URLs are allowed.")
        if body.get("include_images"):
            raise _refuse("include_images", "image results are not produced by gleanly")
        fmt = body.get("format") or "markdown"
        if fmt not in ("markdown", "text"):
            raise TavilyError(400, "format: markdown or text.")
        query = body.get("query")
        if query is not None and not isinstance(query, str):
            raise TavilyError(400, "query: expected a string.")
        n_chunks = _int(body, "chunks_per_source", 3, 1, 5)

        failed: list[dict[str, str]] = []
        valid: list[str] = []
        for u in urls:
            try:
                s = check_source(u, ())
                if "://" not in s and "." not in s:
                    raise SourceRefused("Validation Error: Invalid URL format")
                valid.append(s)
            except SourceRefused as exc:
                failed.append({"url": u, "error": str(exc)})
        if not valid:
            raise TavilyError(400, "All URLs failed validation.", {"failed_results": failed})

        async def one(url: str) -> Document | Exception:
            try:
                return await aload(url, opts)
            except AcquisitionError as exc:
                return exc

        docs = await asyncio.gather(*(one(u) for u in valid))
        results: list[dict[str, Any]] = []
        for url, doc in zip(valid, docs, strict=True):
            if isinstance(doc, Exception):
                failed.append({"url": url, "error": f"{type(doc).__name__}: {doc}"})
                continue
            text = doc.markdown if fmt == "markdown" else plain_text(doc)
            if query:
                text = best_chunks(text, query, n_chunks, EXTRACT_CHUNK_CHARS)
            item: dict[str, Any] = {"url": url, "raw_content": text[:MAX_CHARS]}
            if body.get("include_published_date"):
                item["published_date"] = doc.metadata.published_at
            item["gleanly"] = _gleanly_extras(doc)
            results.append(item)
        out: dict[str, Any] = {
            "results": results,
            "failed_results": failed,
            "response_time": round(time.perf_counter() - started, 2),
            "request_id": str(uuid.uuid4()),
        }
        if body.get("include_usage"):
            out["usage"] = {"credits": 0}
        return out

    app.include_router(router)


__all__ = ["PREFIX", "TavilyError", "add_tavily_routes", "best_chunks", "chunks"]
