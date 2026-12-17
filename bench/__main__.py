"""Re-run every published benchmark with one command.

    uv run python -m bench all          # every benchmark that can run here
    uv run python -m bench list         # what would run, and what each one needs

Each benchmark runs as its own process (so one failure does not stop the rest) on the
held-out split, as the README reports it. Benchmarks whose requirement is missing (a key,
the Tesseract program) are skipped with the reason, never faked.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Bench:
    name: str
    args: list[str]
    what: str
    needs: str = ""
    ready: Callable[[], bool] = lambda: True
    saves: bool = True  # accepts --save (writes bench/results/)


def _tesseract() -> bool:
    return shutil.which("tesseract") is not None or os.path.exists(
        r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    )


BENCHES = [
    Bench(
        "extraction",
        ["bench.run", "-d", "all", "--split", "test"],
        "main-content F1 on 8 labelled datasets (gleanly, trafilatura with and without "
        "comments, readability)",
        "downloads the datasets on first use",
    ),
    Bench(
        "modern",
        ["bench.modern", "run", "--split", "test"],
        "main-content F1 on today's pages labelled by their publishers (Wikipedia in 7 "
        "languages, MDN, Kubernetes docs, Go blog)",
        "run `python -m bench.modern build` once (downloads the pages)",
        lambda: (Path(__file__).parent / "modern_pages.json").exists(),
    ),
    Bench(
        "structured",
        ["bench.structured", "run", "--split", "all"],
        "recipe and shop pages: share of the publisher's recipe or product text captured",
        "run `python -m bench.structured build` once (downloads the pages)",
        lambda: (Path(__file__).parent / "structured_pages.json").exists(),
    ),
    Bench(
        "confidence",
        ["bench.confidence", "--split", "test"],
        "does gleanly's extraction confidence spot bad pages (AUROC)",
        saves=False,
    ),
    Bench(
        "ocr",
        ["bench.ocr", "--split", "test"],
        "OCR character error on generated pages, plain Tesseract vs gleanly's preprocessing",
        "the Tesseract program",
        _tesseract,
        saves=False,
    ),
    Bench(
        "search",
        ["bench.search", "--split", "test", "-n", "100"],
        "answer in the top k results on 100 SimpleQA questions (Wikipedia, no key)",
        "internet (answers are cached after the first run)",
    ),
    Bench(
        "firecrawl",
        ["bench.firecrawl", "--per-dataset", "15"],
        "gleanly vs Firecrawl on 89 held-out labelled pages",
        "FIRECRAWL_API_KEY (about 89 credits; cached after the first run)",
        lambda: bool(os.environ.get("FIRECRAWL_API_KEY")),
    ),
]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else "list"
    if command not in ("all", "list"):
        print(__doc__)
        return 2
    if command == "list":
        for b in BENCHES:
            state = "ready" if b.ready() else f"skipped: needs {b.needs}"
            print(f"{b.name:<11} {b.what}\n{'':<11} python -m {' '.join(b.args)}  [{state}]")
        return 0
    results: list[tuple[str, str]] = []
    for b in BENCHES:
        if not b.ready():
            results.append((b.name, f"skipped (needs {b.needs})"))
            continue
        print(f"\n=== {b.name}: {b.what}\n", flush=True)
        t0 = time.perf_counter()
        code = subprocess.call([sys.executable, "-m", *b.args, *(["--save"] if b.saves else [])])
        took = time.perf_counter() - t0
        results.append((b.name, f"{'ok' if code == 0 else f'FAILED (exit {code})'}, {took:.0f}s"))
    print("\nSummary (saved results in bench/results/):")
    for name, state in results:
        print(f"  {name:<11} {state}")
    return 0 if all("FAILED" not in s for _, s in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
