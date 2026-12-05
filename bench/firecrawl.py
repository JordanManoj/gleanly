"""gleanly against Firecrawl on the same saved, human-labelled pages.

Firecrawl's ``/v2/parse`` endpoint takes an uploaded HTML file, so both tools read exactly
the same bytes and are scored against the same ground truth (no live-site drift). Each
Firecrawl answer is cached in ``bench/data/firecrawl/`` (git-ignored): a page costs at most
one Firecrawl credit, however often the comparison is re-run.

    # the API key is read from the environment, never from a file in the repository
    $env:FIRECRAWL_API_KEY = "fc-..."          # PowerShell
    uv run python -m bench.firecrawl --per-dataset 15             # held-out pages
    uv run python -m bench.firecrawl --per-dataset 15 --offline   # cached answers only

Every extractor's output is turned into plain text the same way (Markdown syntax
removed) before scoring with ``bench.metrics`` (token-level F1, as in ``bench.run``).
Pages Firecrawl could not answer because of an API error (not an empty extraction) are
left out for every extractor and counted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from bench.datasets import DATA_DIR, DATASETS, Page, pages
from bench.extractors import available, gleanly_extract
from bench.metrics import Score, score, summarize
from gleanly.clean import markdown_to_plain

API = "https://api.firecrawl.dev/v2/parse"
CACHE = DATA_DIR / "firecrawl"
RESULTS = Path(__file__).parent / "results"


class ApiError(Exception):
    """Firecrawl did not answer (network, quota, server); not an extraction result."""


def _key(page: Page) -> str:
    return hashlib.sha256(page.html.encode("utf-8")).hexdigest()[:32]


def firecrawl_markdown(page: Page, *, offline: bool, client: httpx.Client | None) -> str:
    """Firecrawl's main-content Markdown for the page (cached)."""
    path = CACHE / f"{_key(page)}.md"
    if path.exists():
        return path.read_text("utf-8")
    if offline or client is None:
        raise ApiError("not cached")
    options = {"formats": [{"type": "markdown"}], "onlyMainContent": True}
    err = "no attempt made"
    for attempt in range(3):
        try:
            resp = client.post(
                API,
                files={
                    "file": ("page.html", page.html.encode("utf-8"), "text/html"),
                    "options": (None, json.dumps(options), "application/json"),
                },
            )
        except httpx.HTTPError as exc:
            err = f"{type(exc).__name__}: {exc}"
        else:
            if resp.status_code == 200 and resp.json().get("success"):
                markdown = (resp.json().get("data") or {}).get("markdown") or ""
                CACHE.mkdir(parents=True, exist_ok=True)
                path.write_text(markdown, "utf-8")
                return markdown
            err = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if resp.status_code in (401, 402, 403):  # bad key or out of credits: stop
                raise SystemExit(f"Firecrawl refused the request: {err}")
        time.sleep(2 * (attempt + 1))
    raise ApiError(err)


def _plain_markdown(markdown: str) -> str:
    return "\n".join(markdown_to_plain(p) for p in markdown.split("\n\n"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench.firecrawl")
    parser.add_argument("-d", "--datasets", default="all", help="Comma-separated, or all.")
    parser.add_argument("--split", default="test", choices=["dev", "test", "all"])
    parser.add_argument("--per-dataset", type=int, default=15, help="Pages per dataset.")
    parser.add_argument("--offline", action="store_true", help="Use cached answers only.")
    parser.add_argument("--save", action="store_true", help="Write bench/results/firecrawl.json")
    args = parser.parse_args(argv)

    names = list(DATASETS) if args.datasets == "all" else args.datasets.split(",")
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key and not args.offline:
        print("Set FIRECRAWL_API_KEY (or use --offline for cached answers).", file=sys.stderr)
        return 2
    client = (
        httpx.Client(headers={"Authorization": f"Bearer {key}"}, timeout=90)
        if key and not args.offline
        else None
    )
    others: dict[str, Callable[[str, str | None], str]] = {"gleanly": gleanly_extract}
    others |= {k: v for k, v in available().items() if k in ("trafilatura", "readability")}
    tools = ["firecrawl", *others]
    table: dict[str, dict[str, float]] = {}
    report: dict[str, object] = {"split": args.split, "per_dataset": args.per_dataset}
    skipped_total = 0
    for name in names:
        ds = DATASETS[name]
        chosen = list(pages(ds, args.per_dataset, args.split))  # type: ignore[arg-type]
        scores: dict[str, list[Score]] = {t: [] for t in tools}
        skipped = 0
        for i, page in enumerate(chosen, 1):
            try:
                fc = _plain_markdown(firecrawl_markdown(page, offline=args.offline, client=client))
            except ApiError as exc:
                skipped += 1
                print(f"  {name} {page.id}: Firecrawl gave no answer ({exc}); page left out")
                continue
            scores["firecrawl"].append(score(fc, page.truth))
            for tool, fn in others.items():
                try:
                    text = fn(page.html, page.url)
                except Exception:  # a crash counts as an empty extraction
                    text = ""
                scores[tool].append(score(text, page.truth))
            print(f"  {name}: {i}/{len(chosen)}", end="\r", flush=True)
        skipped_total += skipped
        n = len(scores["firecrawl"])
        print(f"\n{name}: {n} pages" + (f" ({skipped} left out)" if skipped else ""))
        table[name] = {}
        for tool in tools:
            if n:
                s = summarize(scores[tool])
                table[name][tool] = s.f1
                print(f"  {tool:<12} F1 {s.f1:.3f}  median {s.f1_median:.3f}  F1<0.5: {s.failures}")
    if client is not None:
        client.close()

    print(f"\nMacro F1 over {len(table)} datasets ({args.split} split):")
    macro = {}
    for tool in tools:
        vals = [row[tool] for row in table.values() if tool in row]
        if vals:
            macro[tool] = statistics.mean(vals)
            print(f"  {tool:<12} {macro[tool]:.3f}")
    if skipped_total:
        print(f"({skipped_total} pages left out: Firecrawl API errors)")
    if args.save:
        report |= {"per_dataset_f1": table, "macro_f1": macro, "left_out": skipped_total}
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / "firecrawl.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
