"""Tune search ranking offline: record every candidate page once, then try rankings.

``bench/search.py`` caches only the final top 5 of each question, so it cannot compare
rankings. This records, per SimpleQA question, every candidate the backends return (up to
``--pool``, fetched through ``load()`` like ``search()`` does) with what ranking can use:
fused rank and score, title, Markdown, trust score. Records go to
``bench/data/search/candidates/<qid>.json.gz`` (git-ignored).

    uv run python -m bench.search_tune collect --split dev -n 200
    uv run python -m bench.search_tune collect --split test -n 100
    uv run python -m bench.search_tune rank --split dev -n 200        # grid on dev
    uv run python -m bench.search_tune rank --split test -n 100 --quick    # v0 vs v1

A question counts as answered at k when the answer phrase appears in one of the top k
pages (``found`` from bench/search.py, "exact"). ``recall`` is the share answered by any
candidate: no ranking can beat it.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import math
from collections.abc import Callable
from typing import Any

from bench.search import DIR, Question, found, questions
from gleanly.search import passage, relevance, text_match, title_match

CAND = DIR / "candidates"  # --tag X records to candidates-X (another backend setup)
Cand = dict[str, Any]


# ----------------------------------------------------------------------------- collect
async def _collect(qs: list[Question], pool: int, backends: list[str]) -> None:
    from gleanly import Client
    from gleanly.errors import AcquisitionError
    from gleanly.search import _query_all, _resolve
    from gleanly.search.fusion import fuse

    CAND.mkdir(parents=True, exist_ok=True)
    async with Client(min_delay=0.5) as client:
        for i, q in enumerate(qs, 1):
            path = CAND / f"{q.id}.json.gz"
            if path.exists():
                continue
            lists, warnings = await _query_all(client, _resolve(backends), q.problem, pool)
            hits = fuse(lists)[:pool]

            async def one(rank: int, hit: Any) -> Cand:
                c: Cand = {
                    "rank": rank,
                    "url": hit.url,
                    "title": hit.title,
                    "snippet": hit.snippet,
                    "fused": hit.fused_score,
                    "engines": hit.engines,
                }
                try:
                    doc = await client.aload(hit.url)
                    c.update(
                        doc_title=doc.metadata.title or "",
                        text=doc.markdown,
                        trust=doc.quality.score,
                        ai_use=doc.compliance.ai_use,
                    )
                except AcquisitionError as exc:
                    c["error"] = str(exc)[:200]
                return c

            cands = list(await asyncio.gather(*(one(r, h) for r, h in enumerate(hits, 1))))
            entry = {"question": q.problem, "answer": q.answer, "warnings": warnings}
            entry["candidates"] = cands
            path.write_bytes(gzip.compress(json.dumps(entry, ensure_ascii=False).encode()))
            ok = sum("text" in c for c in cands)
            print(f"  {i}/{len(qs)} {len(cands)} candidates, {ok} loaded", flush=True)


def load_entries(qs: list[Question]) -> list[dict[str, Any]]:
    out = []
    for q in qs:
        path = CAND / f"{q.id}.json.gz"
        if path.exists():
            e = json.loads(gzip.decompress(path.read_bytes()))
            for c in e["candidates"]:
                c["hit"] = found(q.answer, c.get("text") or c.get("snippet") or "")[0]
            out.append(e)
    return out


# ----------------------------------------------------------------------------- rankers
Ranker = Callable[[str, list[Cand]], list[float]]


def _fusion(cands: list[Cand]) -> list[float]:
    top = max((c["fused"] for c in cands), default=0.0) or 1.0
    return [c["fused"] / top for c in cands]


def current(query: str, cands: list[Cand], pool: int = 10) -> list[float]:
    """Ranking v0 (until 0.1.0a14): (0.6 relevance + 0.4 fusion) x (0.5 + 0.5 trust)."""
    fus = _fusion(cands)
    out = []
    for c, f in zip(cands, fus, strict=True):
        if c["rank"] > pool:
            out.append(-1.0)
            continue
        if "text" in c:
            rel, trust = relevance(query, c["doc_title"] or c["title"], c["text"]), c["trust"]
        else:
            rel, trust = relevance(query, c["title"], c["snippet"]), 0.0
        out.append((0.6 * rel + 0.4 * f) * (0.5 + 0.5 * trust))
    return out


def backend_order(query: str, cands: list[Cand]) -> list[float]:
    """No re-ranking: the backends' own (fused) order."""
    return [1 / c["rank"] for c in cands]


def linear(w_rel: float, w_fus: float, floor: float, pool: int = 10, rrf: str = "score") -> Ranker:
    def rank(query: str, cands: list[Cand]) -> list[float]:
        # "rank": fusion as 1/log2(1 + rank), steeper than RRF with k=60
        fus = [1 / math.log2(1 + c["rank"]) for c in cands] if rrf == "rank" else _fusion(cands)
        out = []
        for c, f in zip(cands, fus, strict=True):
            if c["rank"] > pool:
                out.append(-1.0)
                continue
            if "text" in c:
                rel = relevance(query, c["doc_title"] or c["title"], c["text"])
                trust = c["trust"]
            else:
                rel, trust = relevance(query, c["title"], c["snippet"]), 0.0
            out.append((w_rel * rel + w_fus * f) * (floor + (1 - floor) * trust))
        return out

    return rank


_FEAT: dict[tuple[str, str], dict[str, float]] = {}


def features(query: str, c: Cand) -> dict[str, float]:
    key = (query, c["url"])
    if key not in _FEAT:
        text = c.get("text") or c.get("snippet") or ""
        title = c.get("doc_title") or c["title"]
        _FEAT[key] = {
            "rel": relevance(query, title, text),
            "p30": passage(query, text, 30),
            "p80": passage(query, text, 80),
            "title": title_match(query, title),
            "trust": c.get("trust", 0.0) if "text" in c else 0.0,
        }
    return _FEAT[key]


def combo(w: dict[str, float], floor: float, pool: int = 10) -> Ranker:
    def rank(query: str, cands: list[Cand]) -> list[float]:
        fus = [1 / math.log2(1 + c["rank"]) for c in cands]
        out = []
        for c, f in zip(cands, fus, strict=True):
            if c["rank"] > pool:
                out.append(-1.0)
                continue
            ft = features(query, c)
            base = w.get("fus", 0) * f + sum(
                w.get(k, 0) * ft[k] for k in ("rel", "p30", "p80", "title")
            )
            out.append(base * (floor + (1 - floor) * ft["trust"]))
        return out

    return rank


def production(query: str, cands: list[Cand], pool: int = 10) -> list[float]:
    """search() as shipped (ranking v1): gleanly.search.text_match + rank + trust."""
    from gleanly.search import _W_TEXT, TRUST_FLOOR, W_FUSION

    out = []
    for c in cands:
        if c["rank"] > pool:
            out.append(-1.0)
            continue
        if "text" in c:
            m, trust = text_match(query, c["doc_title"] or c["title"], c["text"]), c["trust"]
        else:
            m, trust = text_match(query, c["title"], c["snippet"]), 0.0
        base = W_FUSION / math.log2(1 + c["rank"]) + _W_TEXT * m
        out.append(base * (TRUST_FLOOR + (1 - TRUST_FLOOR) * trust))
    return out


# ----------------------------------------------------------------------------- scoring
def evaluate(
    entries: list[dict[str, Any]], ranker: Ranker, ks: tuple[int, ...] = (1, 3, 5)
) -> dict[str, float]:
    n = max(len(entries), 1)
    s = dict.fromkeys([f"@{k}" for k in ks], 0.0)
    for e in entries:
        cands = e["candidates"]
        scores = ranker(e["question"], cands)
        order = [
            c for _, c in sorted(zip(scores, cands, strict=True), key=lambda x: -x[0]) if _ >= 0
        ]
        for k in ks:
            s[f"@{k}"] += any(c["hit"] for c in order[:k]) / n
    return s


def recall(entries: list[dict[str, Any]], pool: int) -> float:
    return sum(any(c["hit"] for c in e["candidates"] if c["rank"] <= pool) for e in entries) / max(
        len(entries), 1
    )


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m bench.search_tune")
    ap.add_argument("cmd", choices=["collect", "rank"])
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("-n", type=int, default=200)
    ap.add_argument("--pool", type=int, default=20, help="Candidates per question to record.")
    ap.add_argument("--backends", default="wikipedia")
    ap.add_argument("--quick", action="store_true", help="Only backend order, v0 and v1.")
    ap.add_argument("--tag", default="", help="Record to / rank from candidates-<tag>.")
    ap.add_argument(
        "--first-query-only",
        action="store_true",
        help="Wikipedia without the query ladder (the setup before ranking v1's release).",
    )
    args = ap.parse_args()
    qs = questions(args.split, args.n)
    if args.tag:
        global CAND
        CAND = DIR / f"candidates-{args.tag}"
    if args.cmd == "collect":
        if args.first_query_only:
            import sys

            from gleanly.search.backends import Wikipedia

            # the module itself ("gleanly.search" is also the search() function's name)
            backends = sys.modules[Wikipedia.__module__]
            backends.query_ladder = lambda q: [backends.key_terms(q)]  # type: ignore[attr-defined]
        asyncio.run(_collect(qs, args.pool, args.backends.split(",")))
        return
    entries = load_entries(qs)
    print(f"{len(entries)} questions with candidates")
    for p in (5, 10, 20):
        print(f"recall in top {p} candidates: {recall(entries, p):.3f}")
    rows: list[tuple[str, dict[str, float]]] = [
        ("backend order", evaluate(entries, backend_order)),
        ("ranking v0", evaluate(entries, current)),
        ("ranking v1 (shipped)", evaluate(entries, production)),
    ]
    if args.quick:
        for name, sc in rows:
            print(f"{name:40s} " + " ".join(f"{k} {v:.3f}" for k, v in sc.items()))
        return
    for pool in (10, 20):
        for rrf in ("score", "rank"):
            for w_rel in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
                for floor in (0.0, 0.5, 1.0):
                    name = f"pool={pool} {rrf} rel={w_rel} floor={floor}"
                    rows.append(
                        (name, evaluate(entries, linear(w_rel, 1 - w_rel, floor, pool, rrf)))
                    )
    import itertools

    for pool in (10, 20):
        for fus, rel, p30, p80, title in itertools.product(
            (0.0, 0.25, 0.5, 1.0), (0.0, 0.5), (0.0, 0.5, 1.0), (0.0, 0.5, 1.0), (0.0, 0.25, 0.5)
        ):
            if not any((fus, rel, p30, p80, title)):
                continue
            w = {"fus": fus, "rel": rel, "p30": p30, "p80": p80, "title": title}
            for floor in (0.5, 1.0):
                name = (
                    f"combo pool={pool} "
                    + " ".join(f"{k}={v}" for k, v in w.items())
                    + f" floor={floor}"
                )
                rows.append((name, evaluate(entries, combo(w, floor, pool))))
    rows.sort(key=lambda r: -(r[1]["@5"] + r[1]["@1"] / 10))
    for name, s in rows[:15] + [
        r for r in rows if r[0] in ("backend order", "ranking v0", "ranking v1 (shipped)")
    ]:
        print(f"{name:40s} " + " ".join(f"{k} {v:.3f}" for k, v in s.items()))


if __name__ == "__main__":
    main()
