"""Search benchmark: does the answer appear in what each search engine returns?

Questions and answers come from SimpleQA (OpenAI, MIT license): short fact questions with
one indisputable answer, written to test search. The CSV is downloaded into
``bench/data/search/`` on first use (git-ignored). A fixed, hash-based sample is used, split
into dev (tuning) and test (report) like the other benchmarks.

    uv run python -m bench.search --split test -n 100                 # gleanly, Wikipedia
    uv run python -m bench.search -e gleanly-brave -n 100            # needs BRAVE_API_KEY
    $env:TAVILY_API_KEY = "tvly-..."; uv run python -m bench.search -e tavily -n 100
    uv run python -m bench.search -e gleanly,tavily --offline        # re-score cached runs

Scoring needs no model: a question counts as answered at k when the answer appears in the
text of one of the top k results (the full page for gleanly, which loads every hit;
Tavily's extracted page text when it returns one, else its snippet). Text is compared
lower-cased, without accents or punctuation; "tokens" also accepts every answer word
appearing in the same result (so "15 May 1990" matches "May 15, 1990"). Containment can
miss a paraphrased answer and can hit an answer mentioned in passing, equally for every
engine, so read it as a retrieval measure, not answer accuracy.

Every engine's answer per question is cached in ``bench/data/search/<engine>/`` so a
question costs at most one API call per engine, however often the comparison is re-run.
SimpleQA's questions were checked against web pages, many of them on Wikipedia; that suits
a Wikipedia-only engine, so the report gives the share of answers found on Wikipedia.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
import os
import re
import statistics
import time
import unicodedata
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from bench.datasets import DATA_DIR

URL = "https://openaipublic.blob.core.windows.net/simple-evals/simple_qa_test_set.csv"
DIR = DATA_DIR / "search"
RESULTS = Path(__file__).parent / "results"
KS = (1, 3, 5)


@dataclass(frozen=True)
class Question:
    id: str
    problem: str
    answer: str
    topic: str


def questions(split: str, n: int) -> list[Question]:
    csv_path = DIR / "simple_qa_test_set.csv"
    if not csv_path.exists():
        DIR.mkdir(parents=True, exist_ok=True)
        r = httpx.get(URL, timeout=60, follow_redirects=True)
        r.raise_for_status()
        csv_path.write_bytes(r.content)
    rows = csv.DictReader(io.StringIO(csv_path.read_text("utf-8")))
    out = []
    for row in rows:
        qid = hashlib.sha1(row["problem"].encode()).hexdigest()[:12]
        in_test = int(qid, 16) % 3 == 0  # about 1/3 held out
        if split == "all" or (split == "test") == in_test:
            topic = re.search(r"'topic': '([^']*)'", row["metadata"])
            out.append(Question(qid, row["problem"], row["answer"], topic[1] if topic else ""))
    out.sort(key=lambda q: q.id)  # a fixed sample, independent of the file's order
    return out[:n]


# ----------------------------------------------------------------------------- scoring
def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def found(answer: str, text: str) -> tuple[bool, bool]:
    """(exact, tokens): the normalised answer as a phrase, or every answer word, in text."""
    a, t = _norm(answer), _norm(text)
    if not a:
        return False, False
    exact = f" {a} " in f" {t} "
    words = set(t.split())
    return exact, exact or all(w in words for w in a.split())


# ----------------------------------------------------------------------------- engines
Result = dict[str, Any]  # {"url": str, "text": str, "ai_use"?: str, "quality"?: float}
Engine = Callable[[str, int], Coroutine[Any, Any, list[Result]]]


def _gleanly(backends: list[str]) -> Engine:
    async def run(query: str, k: int) -> list[Result]:
        from gleanly import asearch

        resp = await asearch(query, backends=backends, max_results=k, min_delay=0.5)
        out = []
        for r in resp.results:
            doc = r.document
            out.append(
                {
                    "url": r.hit.url,
                    "text": doc.markdown if doc else (r.hit.snippet or ""),
                    "ai_use": doc.compliance.ai_use if doc else None,
                    "quality": doc.quality.score if doc else None,
                }
            )
        return out

    return run


async def _tavily(query: str, k: int) -> list[Result]:
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        raise SystemExit("Set TAVILY_API_KEY (your own key) to run the Tavily engine.")
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {key}"},
            json={"query": query, "max_results": k, "include_raw_content": True},
        )
        r.raise_for_status()
    return [
        {"url": x.get("url", ""), "text": x.get("raw_content") or x.get("content") or ""}
        for x in r.json().get("results", [])
    ]


ENGINES: dict[str, Engine] = {
    "gleanly": _gleanly(["wikipedia"]),
    "gleanly-brave": _gleanly(["brave"]),
    "gleanly-searxng": _gleanly(["searxng"]),
    "tavily": _tavily,
}


async def answers(engine: str, qs: list[Question], *, offline: bool) -> dict[str, Any]:
    """Each question's results for one engine, from the cache or the engine."""
    cache = DIR / engine
    cache.mkdir(parents=True, exist_ok=True)
    out: dict[str, Any] = {}
    for i, q in enumerate(qs, 1):
        path = cache / f"{q.id}.json"
        if path.exists():
            out[q.id] = json.loads(path.read_text("utf-8"))
            continue
        if offline:
            continue
        start = time.perf_counter()
        try:
            results = await ENGINES[engine](q.problem, max(KS))
            entry: dict[str, Any] = {"results": results}
        except SystemExit:
            raise
        except Exception as exc:  # recorded, so one failure does not stop the run
            entry = {"results": [], "error": f"{type(exc).__name__}: {exc}"}
        entry["seconds"] = round(time.perf_counter() - start, 2)
        path.write_text(json.dumps(entry, ensure_ascii=False), "utf-8")
        out[q.id] = entry
        print(f"  {engine} {i}/{len(qs)} {entry['seconds']:.1f}s", flush=True)
    return out


def score(qs: list[Question], got: dict[str, Any]) -> dict[str, Any]:
    rows = [(q, got[q.id]) for q in qs if q.id in got]
    s: dict[str, Any] = {"questions": len(rows)}
    for k in KS:
        exact = tokens = 0
        for q, entry in rows:
            hits = [found(q.answer, r["text"]) for r in entry["results"][:k]]
            exact += any(e for e, _ in hits)
            tokens += any(t for _, t in hits)
        s[f"exact@{k}"] = exact / max(len(rows), 1)
        s[f"tokens@{k}"] = tokens / max(len(rows), 1)
    results = [r for _, e in rows for r in e["results"]]
    s["errors"] = sum(1 for _, e in rows if e.get("error"))
    s["no_results"] = sum(1 for _, e in rows if not e["results"])
    s["median_s"] = statistics.median([e["seconds"] for _, e in rows]) if rows else 0
    s["wikipedia_share"] = sum("wikipedia.org" in r["url"] for r in results) / max(len(results), 1)
    flagged = [r for r in results if r.get("ai_use")]
    if flagged:
        s["ai_use_disallowed"] = sum(r["ai_use"] == "disallowed" for r in flagged) / len(flagged)
    return s


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m bench.search")
    ap.add_argument("-e", "--engines", default="gleanly", help=f"Comma list of {list(ENGINES)}")
    ap.add_argument("--split", default="test", choices=["dev", "test", "all"])
    ap.add_argument("-n", type=int, default=100, help="Questions (a fixed sample).")
    ap.add_argument("--offline", action="store_true", help="Score cached answers only.")
    ap.add_argument("--save", action="store_true", help="Write the scores to bench/results/.")
    args = ap.parse_args()

    qs = questions(args.split, args.n)
    print(f"SimpleQA {args.split}: {len(qs)} questions")
    report = {}
    for engine in args.engines.split(","):
        got = asyncio.run(answers(engine, qs, offline=args.offline))
        report[engine] = score(qs, got)

    cols = [
        "questions",
        *[f"exact@{k}" for k in KS],
        "tokens@5",
        "errors",
        "median_s",
        "wikipedia_share",
    ]
    print("\n| engine | " + " | ".join(cols) + " |")
    print("|" + " --- |" * (len(cols) + 1))
    for engine, s in report.items():
        cells = [f"{s[c]:.3f}" if isinstance(s[c], float) else str(s[c]) for c in cols]
        print(f"| {engine} | " + " | ".join(cells) + " |")
    if args.save:
        RESULTS.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = RESULTS / f"search-{args.split}-{stamp}.json"
        out.write_text(json.dumps(report, indent=1), "utf-8")
        print(f"saved {out}")


if __name__ == "__main__":
    main()
