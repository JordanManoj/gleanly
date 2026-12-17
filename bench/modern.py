"""Modern pages, labelled by their publishers: main-content extraction on today's web.

The older datasets (bench/datasets.py) are 2007-2018 snapshots. This set is today's
pages, and its answer key comes from the publishers themselves, not from us:

    wikipedia  articles in 7 languages; key: Wikipedia's own plain-text extract
    mdn        MDN developer docs;       key: the page's Markdown in mdn/content
    k8s        Kubernetes docs;          key: the page's Markdown in kubernetes/website
    goblog     the Go blog;              key: the post's Markdown in golang/website

Pages are chosen by a fixed hash of their URL from each site's own index (sitemap, blog
index, Wikipedia's random list), never by hand. The chosen URLs are kept in
bench/modern_pages.json (URLs only, committed); the pages and keys are downloaded into
bench/data/modern/ (git-ignored, third-party content). Every fetch goes through gleanly
(honest User-Agent, robots.txt, one request per second per site).

    uv run python -m bench.modern build            # download what is missing
    uv run python -m bench.modern build --pick     # choose new pages (rewrites the list)
    uv run python -m bench.modern run --split test # score every extractor

Limits: the keys are source files, so they can hold a little text the page does not show
(and miss text a template adds); that costs every extractor alike. No shop pages: no shop
publishes its pages' source.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import re
import sys
import time
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from bench.datasets import DATA_DIR, Split, split_of
from bench.extractors import available
from bench.metrics import score, summarize, tokens
from gleanly.client import Client

HERE = Path(__file__).parent
MANIFEST = HERE / "modern_pages.json"
ROOT = DATA_DIR / "modern"
WIKI_LANGS = ("en", "de", "hi", "ml", "he", "ar", "ru")  # no CJK: the metric splits on spaces
PER_WIKI = 12
PER_SITE = 40
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")


@dataclass(frozen=True)
class Entry:
    source: str
    lang: str
    url: str
    key_url: str

    @property
    def id(self) -> str:
        return hashlib.sha256(self.url.encode()).hexdigest()[:16]


async def _api(client: Client, url: str) -> str | None:
    """A Wikipedia API call. The API is made for programs (robots.txt's /w/ rule is for
    crawlers): honest User-Agent, one call per second."""
    await asyncio.sleep(1.0)
    try:
        resp = await client.http.get(url)
    except Exception:
        return None
    return resp.text if resp.status_code == 200 else None


def _rank(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


# ------------------------------------------------------------------ the answer keys
_FRONT = re.compile(r"\A(?:---\n.*?\n---|\+\+\+\n.*?\n\+\+\+)\n", re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_SHORTCODE = re.compile(r"\{\{[<%].*?[%>]\}\}", re.S)  # Hugo
_MACRO = re.compile(r"\{\{.*?\}\}", re.S)  # MDN KumaScript, Go templates
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_REFLINK = re.compile(r"\[([^\]]*)\]\[[^\]]*\]")
_REFDEF = re.compile(r"^\s*\[[^\]]+\]:\s*\S+.*$", re.M)
_TAG = re.compile(r"<[^>]+>")
_MARKS = re.compile(r"[*_`#>|~]+")


def markdown_text(md: str) -> str:
    """The words a reader sees from a Markdown source (front matter, comments, template
    macros, link targets and markup removed; code kept: it is on the page)."""
    md = md.replace("\r\n", "\n")
    md = _FRONT.sub("", md)
    for rx in (_COMMENT, _SHORTCODE, _MACRO, _IMAGE, _REFDEF):
        md = rx.sub(" ", md)
    md = _LINK.sub(r"\1", md)
    md = _REFLINK.sub(r"\1", md)
    md = _TAG.sub(" ", md)
    md = _MARKS.sub(" ", md)
    return re.sub(r"[ \t]+", " ", md).strip()


def _front_title(md: str) -> str:
    m = re.search(r"^title:\s*['\"]?(.+?)['\"]?\s*$", md, re.M)
    return m.group(1) if m else ""


# ------------------------------------------------------------------ picking pages
async def _pick_wikipedia(client: Client, lang: str) -> list[Entry]:
    api = f"https://{lang}.wikipedia.org/w/api.php"
    params = (
        "action=query&format=json&generator=random&grnnamespace=0&grnlimit=50&prop=info&inprop=url"
    )
    out: list[Entry] = []
    for _ in range(6):
        raw = await _api(client, f"{api}?{params}")
        if raw is None:
            break
        for page in json.loads(raw).get("query", {}).get("pages", {}).values():
            if page.get("length", 0) < 12_000:  # stubs and lists say little about extraction
                continue
            title = page["title"]
            key = (
                f"{api}?action=query&format=json&prop=extracts&explaintext=1"
                f"&exsectionformat=plain&redirects=1&titles={quote(title)}"
            )
            out.append(Entry("wikipedia", lang, page["fullurl"], key))
        if len(out) >= PER_WIKI:
            break
    return sorted(out, key=lambda e: _rank(e.url))[:PER_WIKI]


async def _sitemap_urls(client: Client, url: str) -> list[str]:
    resp = await client.fetch_raw(url)
    if resp is None:
        return []
    data = resp.content
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return _LOC.findall(data.decode("utf-8", "replace"))


async def _pick_mdn(client: Client) -> list[Entry]:
    urls = await _sitemap_urls(
        client, "https://developer.mozilla.org/sitemaps/en-us/sitemap.xml.gz"
    )
    keep = []
    for u in urls:
        path = urlsplit(u).path
        if not path.startswith("/en-US/docs/Web/") or ":" in unquote(path):
            continue
        slug = unquote(path[len("/en-US/docs/") :]).lower()
        key = f"https://raw.githubusercontent.com/mdn/content/main/files/en-us/{slug}/index.md"
        keep.append(Entry("mdn", "en", u, key))
    return sorted(keep, key=lambda e: _rank(e.url))[: PER_SITE * 2]  # some keys are missing


async def _pick_k8s(client: Client) -> list[Entry]:
    urls = await _sitemap_urls(client, "https://kubernetes.io/en/sitemap.xml")
    keep = []
    for u in urls:
        path = urlsplit(u).path
        if not path.startswith("/docs/") or path.count("/") < 4:
            continue
        rel = path.strip("/")
        base = "https://raw.githubusercontent.com/kubernetes/website/main/content/en/"
        keep.append(Entry("k8s", "en", u, f"{base}{rel}.md|{base}{rel}/_index.md"))
    return sorted(keep, key=lambda e: _rank(e.url))[: PER_SITE * 2]


async def _pick_goblog(client: Client) -> list[Entry]:
    resp = await client.fetch_raw("https://go.dev/blog/all")
    names = sorted(set(re.findall(r'href="/blog/([a-z0-9][\w.-]*)"', resp.text() if resp else "")))
    keep = [
        Entry(
            "goblog",
            "en",
            f"https://go.dev/blog/{n}",
            f"https://raw.githubusercontent.com/golang/website/master/_content/blog/{n}.md",
        )
        for n in names
        if n not in ("all",)
    ]
    return sorted(keep, key=lambda e: _rank(e.url))[: PER_SITE * 2]


async def pick() -> list[Entry]:
    async with Client(min_delay=1.0, archive="never", browser="never") as client:
        entries: list[Entry] = []
        for lang in WIKI_LANGS:
            entries += await _pick_wikipedia(client, lang)
        entries += await _pick_mdn(client)
        entries += await _pick_k8s(client)
        entries += await _pick_goblog(client)
    return entries


# ------------------------------------------------------------------ downloading
def _key_text(entry: Entry, raw: str) -> str:
    if entry.source == "wikipedia":
        pages = json.loads(raw).get("query", {}).get("pages", {})
        page = next(iter(pages.values()), {})
        return f"{page.get('title', '')}\n{page.get('extract', '')}"
    title = _front_title(raw)
    return f"{title}\n{markdown_text(raw)}"


async def download(entries: list[Entry]) -> list[Entry]:
    """Download pages and keys that are missing; return the entries that have both."""
    ROOT.mkdir(parents=True, exist_ok=True)
    have: list[Entry] = []
    per_source: dict[tuple[str, str], int] = defaultdict(int)
    async with Client(min_delay=1.0, archive="never", browser="never") as client:
        for e in entries:
            limit = PER_WIKI if e.source == "wikipedia" else PER_SITE
            if per_source[(e.source, e.lang)] >= limit:
                continue
            html_file, key_file = ROOT / f"{e.id}.html", ROOT / f"{e.id}.key.txt"
            if not key_file.exists():
                text = None
                for key_url in e.key_url.split("|"):
                    if e.source == "wikipedia":
                        raw = await _api(client, key_url)
                    else:
                        resp = await client.fetch_raw(key_url)
                        raw = resp.text() if resp is not None else None
                    if raw is not None:
                        text = _key_text(e, raw)
                        break
                if not text or len(text.split()) < 80:
                    continue
                key_file.write_text(text, encoding="utf-8")
            if not html_file.exists():
                resp = await client.fetch_raw(e.url)
                if resp is None or "html" not in resp.content_type:
                    continue
                html_file.write_text(resp.text(), encoding="utf-8")
            html, key = html_file.read_text(encoding="utf-8"), key_file.read_text(encoding="utf-8")
            if key_visible(html, key) < KEY_VISIBLE:
                html_file.unlink()
                key_file.unlink()
                continue
            per_source[(e.source, e.lang)] += 1
            have.append(e)
            print(f"  {e.source:<9} {e.lang} {e.url}", flush=True)
    return have


KEY_VISIBLE = 0.8  # a key less visible than this on its page is a mismatch, not a label


def key_visible(html: str, key: str) -> float:
    """Share of the key's words that appear in the page's text (scripts and styles out)."""
    from gleanly.clean import parse_html

    root = parse_html(html)
    for el in root.xpath("//script|//style|//noscript"):
        el.drop_tree()
    page, want = tokens(" ".join(root.itertext())), tokens(key)
    return sum((page & want).values()) / max(1, sum(want.values()))


def load_manifest() -> list[Entry]:
    if not MANIFEST.exists():
        return []
    return [Entry(**d) for d in json.loads(MANIFEST.read_text(encoding="utf-8"))["pages"]]


def save_manifest(entries: list[Entry]) -> None:
    data = {
        "description": "Modern pages for bench/modern.py: URLs and answer-key URLs only.",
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


def run(split: Split, wanted: list[str] | None, save: bool) -> int:
    extractors = available()
    if wanted:
        extractors = {k: v for k, v in extractors.items() if k in wanted}
    groups: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    timing: dict[str, float] = defaultdict(float)
    n = 0
    for e, html, key in pages(split):
        n += 1
        group = e.source if e.source != "wikipedia" else f"wikipedia-{e.lang}"
        for name, fn in extractors.items():
            t0 = time.perf_counter()
            try:
                text = fn(html, e.url)
            except Exception:
                text = ""
            timing[name] += time.perf_counter() - t0
            groups[group][name].append(score(text, key))
    if not n:
        print("No pages yet: run `python -m bench.modern build` first.", file=sys.stderr)
        return 1
    names = list(extractors)
    print(f"\nModern pages, split={split}: {n} pages\n")
    print(f"{'group':<14} {'pages':>5} " + " ".join(f"{x:>24}" for x in names))
    macro: dict[str, list[float]] = defaultdict(list)
    for group in sorted(groups):
        row = groups[group]
        cells = []
        for x in names:
            f1 = summarize(row[x]).f1
            macro[x].append(f1)
            cells.append(f"{f1:>24.3f}")
        print(f"{group:<14} {len(row[names[0]]):>5} " + " ".join(cells))
    print(
        f"{'macro':<14} {'':>5} "
        + " ".join(f"{sum(macro[x]) / len(macro[x]):>24.3f}" for x in names)
    )
    print(f"{'ms/page':<14} {'':>5} " + " ".join(f"{1000 * timing[x] / n:>24.1f}" for x in names))
    if save:
        out = HERE / "results" / f"modern-{split}.json"
        out.parent.mkdir(exist_ok=True)
        result = {
            x: {
                "macro_f1": sum(macro[x]) / len(macro[x]),
                "ms_per_page": 1000 * timing[x] / n,
                "groups": {g: vars(summarize(groups[g][x])) for g in groups},
            }
            for x in names
        }
        out.write_text(json.dumps({"split": split, "pages": n, "results": result}, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench.modern", description="Modern pages benchmark.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="Download the pages and answer keys.")
    b.add_argument("--pick", action="store_true", help="Choose new pages first.")
    r = sub.add_parser("run", help="Score the extractors.")
    r.add_argument("--split", default="test", choices=["all", "dev", "test"])
    r.add_argument("-e", "--extractors", help="Comma-separated subset.")
    r.add_argument("--save", action="store_true", help="Write bench/results/modern-<split>.json")
    args = parser.parse_args(argv)
    if args.cmd == "build":
        entries = load_manifest()
        if args.pick or not entries:
            entries = asyncio.run(pick())
        kept = asyncio.run(download(entries))
        save_manifest(kept)
        print(f"{len(kept)} pages with their answer keys in {ROOT}")
        return 0
    return run(args.split, args.extractors.split(",") if args.extractors else None, args.save)


if __name__ == "__main__":
    raise SystemExit(main())
