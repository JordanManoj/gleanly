"""Recipe and shop pages: does the extractor get the recipe, or the product description?

Recipe and shop pages are where main-content extractors fail most: the recipe card or the
product copy sits apart from the story or the reviews around it. Most such sites publish
that part for search engines as schema.org JSON-LD (``Recipe``: ingredients and steps;
``Product``: the description). The answer key is that publisher-written text, but only
the lines that are visible on the page itself, so a key is something a reader sees and any
extractor could get.

Score: recall, the share of the key's words found in the extractor's output (the key is
part of the content, not all of it, so precision is not measured), with the output's length
in words beside it so a bloated output is visible.

Honesty note: gleanly also reads that JSON-LD (it adds the recipe or product description
when its page extraction missed it). "gleanly" below is page extraction alone; "gleanly+data"
is what ``load()`` returns, with that step. Its edge over the others is partly by design.

Pages are picked by a fixed hash from each site's own sitemap, robots.txt respected, one
request per second per site. URLs go in bench/structured_pages.json (committed); pages and
keys in bench/data/structured/ (git-ignored).

    uv run python -m bench.structured build [--pick]
    uv run python -m bench.structured run [--split test]
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from bench.datasets import DATA_DIR, Split, split_of
from bench.extractors import available, gleanly_pipeline
from bench.metrics import tokens
from gleanly.clean import markdown_to_plain, parse_html
from gleanly.client import Client

HERE = Path(__file__).parent
MANIFEST = HERE / "structured_pages.json"
ROOT = DATA_DIR / "structured"
PER_SITE = 8
CANDIDATES = 30  # pages tried per site to find PER_SITE with a usable key
LINE_VISIBLE = 0.8  # a key line counts when this share of its words is on the page
MIN_KEY_WORDS = 40

# Sites chosen for publishing schema.org data, across countries and platforms; which pages
# are used is decided by hash, not by hand.
SITES: dict[str, list[str]] = {
    "recipe": [
        "www.bbcgoodfood.com",
        "www.seriouseats.com",
        "www.simplyrecipes.com",
        "www.budgetbytes.com",
        "cookieandkate.com",
        "minimalistbaker.com",
        "www.loveandlemons.com",
        "www.recipetineats.com",
        "www.allrecipes.com",
        "www.bonappetit.com",
        "www.chefkoch.de",
        "www.marmiton.org",
        "www.giallozafferano.it",
        "www.indianhealthyrecipes.com",
    ],
    "product": [
        "www.allbirds.com",
        "www.tentree.com",
        "www.patagonia.com",
        "www.decathlon.co.uk",
        "www.bookshop.org",
        "www.muji.us",
        "www.gymshark.com",
        "www.ikea.com",
        "www.lego.com",
        "www.thomann.de",
    ],
}
_HINTS = {"recipe": ("recipe", "post", "rezept", "ricetta", "recette"), "product": ("product",)}
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)", re.I)


@dataclass(frozen=True)
class Entry:
    kind: str
    site: str
    url: str

    @property
    def id(self) -> str:
        return hashlib.sha256(self.url.encode()).hexdigest()[:16]


def _rank(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


# ------------------------------------------------------------------ the answer key
def _types(obj: dict[str, Any]) -> set[str]:
    t = obj.get("@type")
    values = t if isinstance(t, list) else [t]
    return {v.rsplit("/", 1)[-1].lower() for v in values if isinstance(v, str)}


def _objects(data: Any) -> Iterator[dict[str, Any]]:
    if isinstance(data, list):
        for item in data:
            yield from _objects(item)
    elif isinstance(data, dict):
        if "@graph" in data:
            yield from _objects(data["@graph"])
        yield data


def _json_ld(html: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in re.findall(
        r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html, re.S | re.I
    ):
        try:
            out += list(_objects(json.loads(raw.strip())))
        except ValueError:
            continue
    return out


def _strings(value: Any) -> list[str]:
    """Text of a schema.org value: a string, a list, a HowToStep/HowToSection tree."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    if isinstance(value, dict):
        if "itemListElement" in value:
            return _strings(value["itemListElement"])
        for key in ("text", "name", "description"):
            if isinstance(value.get(key), str):
                return [value[key]]
    return []


def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    for a, b in (("&amp;", "&"), ("&nbsp;", " "), ("&#39;", "'"), ("&quot;", '"')):
        s = s.replace(a, b)
    return " ".join(s.split())


def key_lines(kind: str, html: str) -> list[str]:
    """The publisher's recipe (ingredients, steps) or product description, as lines."""
    for obj in _json_ld(html):
        types = _types(obj)
        if kind == "recipe" and "recipe" in types:
            lines = _strings(obj.get("recipeIngredient") or obj.get("ingredients"))
            lines += _strings(obj.get("recipeInstructions"))
            return [c for c in (_clean(x) for x in lines) if c]
        if kind == "product" and types & {"product", "productgroup"}:
            return [c for c in (_clean(x) for x in _strings(obj.get("description"))) if c]
    return []


def visible_key(kind: str, html: str) -> str:
    """The key lines that a reader sees on the page, joined; empty if too little is left."""
    root = parse_html(html)
    for el in root.xpath("//script|//style|//noscript|//template"):
        el.drop_tree()
    page = tokens(" ".join(root.itertext()))
    kept = []
    for line in key_lines(kind, html):
        want = tokens(line)
        if want and sum((page & want).values()) >= LINE_VISIBLE * sum(want.values()):
            kept.append(line)
    text = "\n".join(kept)
    if kind == "recipe" and len(kept) < 5:
        return ""
    return text if len(text.split()) >= MIN_KEY_WORDS else ""


# ------------------------------------------------------------------ picking pages
async def _sitemap(client: Client, url: str) -> list[str]:
    resp = await client.fetch_raw(url)
    if resp is None:
        return []
    data = resp.content
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return _LOC.findall(data.decode("utf-8", "replace"))


async def _site_urls(client: Client, kind: str, host: str) -> list[str]:
    roots: list[str] = []
    robots = await client.fetch_raw(f"https://{host}/robots.txt")
    if robots is not None:
        roots = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots.text())
    roots = roots or [f"https://{host}/sitemap.xml"]
    pages: list[str] = []
    queue = sorted(roots, key=lambda u: not any(h in u.lower() for h in _HINTS[kind]))[:3]
    seen: set[str] = set()
    while queue and len(seen) < 8:
        sm = queue.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        for loc in await _sitemap(client, sm):
            if re.search(r"\.xml(\.gz)?$", loc, re.I):
                if any(h in loc.lower() for h in _HINTS[kind]):
                    queue.insert(0, loc)
                else:
                    queue.append(loc)
            elif urlsplit(loc).netloc.endswith(host.removeprefix("www.")):
                pages.append(loc)
        if len(pages) > 2000:
            break
    return pages


async def build(pick: bool) -> list[Entry]:
    ROOT.mkdir(parents=True, exist_ok=True)
    entries = [] if pick else load_manifest()
    kept: list[Entry] = []
    async with Client(min_delay=1.0, archive="never", browser="never") as client:
        if pick or not entries:
            for kind, hosts in SITES.items():
                for host in hosts:
                    urls = await _site_urls(client, kind, host)
                    urls = sorted(set(urls), key=_rank)[:CANDIDATES]
                    entries += [Entry(kind, host, u) for u in urls]
                    print(f"  {host}: {len(urls)} candidates", flush=True)
        per_site: dict[str, int] = defaultdict(int)
        for e in entries:
            if per_site[e.site] >= PER_SITE:
                continue
            html_file, key_file = ROOT / f"{e.id}.html", ROOT / f"{e.id}.key.txt"
            if not html_file.exists():
                resp = await client.fetch_raw(e.url)
                if resp is None or "html" not in resp.content_type:
                    continue
                html_file.write_text(resp.text(), encoding="utf-8")
            html = html_file.read_text(encoding="utf-8")
            key = visible_key(e.kind, html)
            if not key:
                html_file.unlink()
                key_file.unlink(missing_ok=True)
                continue
            key_file.write_text(key, encoding="utf-8")
            per_site[e.site] += 1
            kept.append(e)
            print(f"  {e.kind:<7} {e.url}", flush=True)
    return kept


def load_manifest() -> list[Entry]:
    if not MANIFEST.exists():
        return []
    return [Entry(**d) for d in json.loads(MANIFEST.read_text(encoding="utf-8"))["pages"]]


def save_manifest(entries: list[Entry]) -> None:
    data = {
        "description": "Recipe and shop pages for bench/structured.py: URLs only.",
        "picked": time.strftime("%Y-%m-%d"),
        "pages": [vars(e) for e in entries],
    }
    MANIFEST.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ scoring
def pages(split: Split = "all") -> Iterator[tuple[Entry, str, str]]:
    for e in load_manifest():
        html_file, key_file = ROOT / f"{e.id}.html", ROOT / f"{e.id}.key.txt"
        if not (html_file.exists() and key_file.exists()):
            continue
        if split != "all" and split_of(e.id) != split:
            continue
        yield e, html_file.read_text(encoding="utf-8"), key_file.read_text(encoding="utf-8")


def gleanly_with_data(html: str, url: str | None) -> str:
    """What load() returns: page extraction, then the structured-data finishing step."""
    from gleanly.clean.finish import finish_html

    extraction, root = gleanly_pipeline(html, url)
    extraction = finish_html(extraction, root)[0]
    return "\n".join(markdown_to_plain(b.text) for b in extraction.blocks)


def recall(text: str, key: str) -> float:
    want = tokens(key)
    return sum((tokens(text) & want).values()) / max(1, sum(want.values()))


def run(split: Split, wanted: list[str] | None) -> int:
    extractors = {"gleanly+data": gleanly_with_data, **available()}
    extractors.pop("gleanly-comments", None)
    extractors.pop("trafilatura-no-comments", None)
    if wanted:
        extractors = {k: v for k, v in extractors.items() if k in wanted}
    rec: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    words: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    n = 0
    for e, html, key in pages(split):
        n += 1
        for name, fn in extractors.items():
            try:
                text = fn(html, e.url)
            except Exception:
                text = ""
            rec[e.kind][name].append(recall(text, key))
            words[e.kind][name].append(len(text.split()))
    if not n:
        print("No pages yet: run `python -m bench.structured build` first.", file=sys.stderr)
        return 1
    names = list(extractors)
    print(f"\nRecipe and shop pages, split={split}: {n} pages; recall of the publisher's text")
    print(
        f"(median words output in brackets)\n\n{'kind':<9}{'pages':>6} "
        + "".join(f"{x:>22}" for x in names)
    )
    for kind in sorted(rec):
        cells = "".join(
            f"{statistics.mean(rec[kind][x]):>14.3f} ({statistics.median(words[kind][x]):>5.0f})"
            for x in names
        )
        print(f"{kind:<9}{len(rec[kind][names[0]]):>6} {cells}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench.structured", description="Recipe and shop pages.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="Download the pages and build the keys.")
    b.add_argument("--pick", action="store_true", help="Choose new pages first.")
    r = sub.add_parser("run", help="Score the extractors.")
    r.add_argument("--split", default="test", choices=["all", "dev", "test"])
    r.add_argument("-e", "--extractors", help="Comma-separated subset.")
    args = parser.parse_args(argv)
    if args.cmd == "build":
        kept = asyncio.run(build(args.pick))
        save_manifest(kept)
        print(f"{len(kept)} pages with keys in {ROOT}")
        return 0
    return run(args.split, args.extractors.split(",") if args.extractors else None)


if __name__ == "__main__":
    raise SystemExit(main())
