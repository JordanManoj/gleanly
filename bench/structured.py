"""Recipe and shop pages: does the extractor get the recipe, or the product description?

Recipe and shop pages are where main-content extractors fail most: the recipe card or the
product copy sits apart from the story or the reviews around it. Most such sites publish
that part for search engines as schema.org JSON-LD (``Recipe``: ingredients and steps;
``Product``: the description). The answer key is that publisher-written text, but only
the lines that are visible on the page itself, so a key is something a reader sees and any
extractor could get.

Scores, per kind and separately for the sites looked at while tuning gleanly and for
sites added afterwards and never looked at (``TUNED_ON``):

- recall: the share of the key's words found in the extractor's output;
- furniture: the share of the output's words that are page furniture, lines shown only in
  the page's navigation, header, footer or sidebars, as the page itself marks them (HTML5
  ``nav``/``header``/``footer``/``aside`` outside ``main``/``article``, or the matching ARIA
  roles), never by guessing from class names. Lower is better. It is a lower bound on junk:
  a sidebar built from plain ``div``s is not counted, nor are comments or reviews;
- the output's median length in words.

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
from collections import Counter, defaultdict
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
LINE_VISIBLE = 0.5  # a key line counts when this share of its 4-word runs is on the page
MIN_KEY_WORDS = 40

# Sites looked at while tuning gleanly (its rules or thresholds); every other site was added
# after the tuning and never looked at, so its numbers are held out.
TUNED_ON = {
    "www.bbcgoodfood.com",
    "www.budgetbytes.com",
    "minimalistbaker.com",
    "www.loveandlemons.com",
    "www.recipetineats.com",
    "www.marmiton.org",
    "www.jamieoliver.com",
    "www.cuisineaz.com",
    "www.lecker.de",
    "www.gymshark.com",
    "www.ikea.com",
    "ruggable.com",
    "www.adafruit.com",
    "www.halfords.com",
    "www.hema.nl",
    "www.food.com",
    "www.bettybossi.ch",
}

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
        # added 2026-12-20, after tuning: held out
        "www.jamieoliver.com",
        "www.kingarthurbaking.com",
        "www.taste.com.au",
        "www.justonecookbook.com",
        "www.hebbarskitchen.com",
        "www.kwestiasmaku.com",
        "www.cuisineaz.com",
        "www.lecker.de",
        "pinchofyum.com",
        "www.skinnytaste.com",
        "sallysbakingaddiction.com",
        "www.gimmesomeoven.com",
        "smittenkitchen.com",
        "www.maangchi.com",
        "natashaskitchen.com",
        "www.spendwithpennies.com",
        # added 2026-12-20 before the non-WordPress recipe work: held out
        "www.epicurious.com",
        "www.foodnetwork.com",
        "www.delish.com",
        "www.tasteofhome.com",
        "www.eatingwell.com",
        "www.goodhousekeeping.com",
        "www.olivemagazine.com",
        "www.deliciousmagazine.co.uk",
        "www.essen-und-trinken.de",
        "eatsmarter.de",
        "www.750g.com",
        "www.ricardocuisine.com",
        "www.cucchiaio.it",
        "www.recetasgratis.net",
        "www.ah.nl",
        "www.kotikokki.net",
        "www.valdemarsro.dk",
        "www.food.com",
        "www.thekitchn.com",
        "www.bettybossi.ch",
        # added 2026-12-21 before the Food.com / Betty Bossi work: held out
        "www.bbc.co.uk",
        "www.bettycrocker.com",
        "www.pillsbury.com",
        "www.hellofresh.co.uk",
        "www.gousto.co.uk",
        "www.kitchenstories.com",
        "www.ica.se",
        "www.arla.se",
        "www.tudogostoso.com.br",
        "www.marthastewart.com",
        "www.foodandwine.com",
        "www.thepioneerwoman.com",
        "www.bestrecipes.com.au",
        "www.delicious.com.au",
        "www.kochbar.de",
        "www.lekkerensimpel.com",
        "www.mccormick.com",
        "www.myfoodandfamily.com",
        "www.archanaskitchen.com",
        "www.thewoksoflife.com",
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
        "www.bombas.com",
        "www.brooklinen.com",
        "ruggable.com",
        "kotn.com",
        "www.taylorstitch.com",
        "www.peakdesign.com",
        "nomadgoods.com",
        "bluebottlecoffee.com",
        "www.deathwishcoffee.com",
        "ugmonk.com",
        "knix.com",
        "www.adafruit.com",
        "www.sparkfun.com",
        "shop.pimoroni.com",
        "thepihut.com",
        "shop.fairphone.com",
        "www.backmarket.co.uk",
        "www.waterstones.com",
        "www.halfords.com",
        "www.otto.de",
        "www.bol.com",
        "www.johnlewis.com",
        "www.argos.co.uk",
        "www.newegg.com",
        "www.rei.com",
        "www.zalando.co.uk",
        "www.hema.nl",
        "www.coolblue.nl",
        # added 2026-12-21 before the IKEA work: held out
        "www.everlane.com",
        "www.allsaints.com",
        "www.fjallraven.com",
        "www.cotswoldoutdoor.com",
        "www.lush.com",
        "www.away.com",
        "www.ridge.com",
        "huckberry.com",
        "www.sweatybetty.com",
        "www.mountainwarehouse.com",
        "www.currys.co.uk",
        "www.screwfix.com",
        "www.wickes.co.uk",
        "www.toolstation.com",
        "www.lakeland.co.uk",
        "www.superdrug.com",
        "www.boots.com",
        "www.cultbeauty.co.uk",
        "www.bergfreunde.de",
        "www.manomano.fr",
        "www.beardbrand.com",
        "www.chubbiesshorts.com",
        "www.puravidabracelets.com",
        "www.rothys.com",
        "www.skims.com",
        "www.bonprix.de",
        "www.tchibo.de",
        "jysk.dk",
        "www.hornbach.de",
        "www.conrad.de",
        "www.alza.cz",
        "www.fnac.com",
        "www.darty.com",
        "www.elkjop.no",
        "www.power.no",
        "www.mediamarkt.de",
        "www.jbhifi.com.au",
        "www.kmart.com.au",
        "www.canadiantire.ca",
        "www.mec.ca",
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


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _shown(line: str, page: str) -> bool:
    """True if the page shows ``line``: at least LINE_VISIBLE of its 4-word runs appear in
    the page's visible words in that order (the whole line, if shorter). Shared words
    alone are not enough: a page can use a description's words in other sentences."""
    words = _words(line)
    if not words:
        return False
    if len(words) < 4:
        return f" {' '.join(words)} " in page
    grams = [" ".join(words[i : i + 4]) for i in range(len(words) - 3)]
    return sum(f" {g} " in page for g in grams) >= LINE_VISIBLE * len(grams)


def visible_key(kind: str, html: str) -> str:
    """The key lines that a reader sees on the page, joined; empty if too little is left."""
    root = parse_html(html)
    for el in root.xpath("//script|//style|//noscript|//template"):
        el.drop_tree()
    page = " " + " ".join(_words(" ".join(root.itertext()))) + " "
    kept = [line for line in key_lines(kind, html) if _shown(line, page)]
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


def why_not(kind: str, html: str) -> str:
    """Why a page has no usable key (for the build report)."""
    lines = key_lines(kind, html)
    if not lines:
        return f"no schema.org {kind}"
    words = len(" ".join(lines).split())
    if kind == "product" and words < MIN_KEY_WORDS:
        return "description too short"
    return "key not visible on the page"


def _product_url(url: str) -> bool:
    path = urlsplit(url).path.lower()
    return bool(re.search(r"/(products?|p|item|dp|artikel|produit|prodotto)/", path + "/"))


async def build(pick: bool, only: list[str] | None = None) -> list[Entry]:
    """Download pages and build keys. ``pick``: choose pages again for every site;
    ``only``: choose pages for these sites, keeping the other sites' pages as they are."""
    ROOT.mkdir(parents=True, exist_ok=True)
    entries = [] if pick else load_manifest()
    if only:
        entries = [e for e in entries if e.site not in only]
    kept: list[Entry] = []
    reasons: dict[str, Counter[str]] = defaultdict(Counter)
    async with Client(min_delay=1.0, archive="never", browser="never") as client:
        if pick or only or not entries:
            for kind, hosts in SITES.items():
                for host in hosts:
                    if only and host not in only:
                        continue
                    urls = set(await _site_urls(client, kind, host))
                    if kind == "product":
                        urls = {u for u in urls if _product_url(u)} or urls
                    picked = sorted(urls, key=_rank)[:CANDIDATES]
                    entries += [Entry(kind, host, u) for u in picked]
                    print(f"  {host}: {len(picked)} candidates", flush=True)
        per_site: dict[str, int] = defaultdict(int)
        for e in entries:
            if per_site[e.site] >= PER_SITE:
                continue
            html_file, key_file = ROOT / f"{e.id}.html", ROOT / f"{e.id}.key.txt"
            if not html_file.exists():
                if not await client.robots_allows(e.url):
                    reasons[e.site]["robots.txt disallows"] += 1
                    continue
                resp = await client.fetch_raw(e.url)
                if resp is None or "html" not in resp.content_type:
                    reasons[e.site]["fetch failed or refused"] += 1
                    continue
                html_file.write_text(resp.text(), encoding="utf-8")
            html = html_file.read_text(encoding="utf-8")
            key = visible_key(e.kind, html)
            if not key:
                reasons[e.site][why_not(e.kind, html)] += 1
                html_file.unlink()
                key_file.unlink(missing_ok=True)
                continue
            key_file.write_text(key, encoding="utf-8")
            per_site[e.site] += 1
            kept.append(e)
            print(f"  {e.kind:<7} {e.url}", flush=True)
    for site in sorted(reasons):
        print(
            f"  {site}: kept {per_site[site]}; "
            + ", ".join(f"{n} {r}" for r, n in reasons[site].most_common()),
            flush=True,
        )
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


_FURNITURE_TAGS = ("nav", "header", "footer", "aside")
_FURNITURE_ROLES = ("navigation", "banner", "contentinfo", "complementary")


def furniture_pages(html: str) -> tuple[str, str]:
    """The visible words of the page's furniture and of the rest, each padded for
    ``_shown``. Furniture is what the page itself marks as such: HTML5 nav, header, footer
    and aside elements (or the matching ARIA roles) outside main and article."""
    root = parse_html(html)
    for el in root.xpath("//script|//style|//noscript|//template"):
        el.drop_tree()
    found = [
        el
        for el in root.iter()
        if isinstance(el.tag, str)
        and (el.tag in _FURNITURE_TAGS or el.get("role") in _FURNITURE_ROLES)
        and not el.xpath("ancestor::main|ancestor::article|.//main|.//article")
    ]
    outer = [el for el in found if not any(a in found for a in el.iterancestors())]
    parts = [" ".join(el.itertext()) for el in outer]
    for el in outer:
        el.drop_tree()

    def pad(text: str) -> str:
        return " " + " ".join(_words(text)) + " "

    return pad(" ".join(parts)), pad(" ".join(root.itertext()))


def furniture(text: str, pages_: tuple[str, str]) -> float:
    """Share of the output's words on lines shown only in the page's furniture."""
    junk_page, rest_page = pages_
    total = junk = 0
    for line in text.split("\n"):
        n = len(_words(line))
        total += n
        if n and _shown(line, junk_page) and not _shown(line, rest_page):
            junk += n
    return junk / total if total else 0.0


def run(split: Split, wanted: list[str] | None) -> int:
    extractors = {"gleanly+data": gleanly_with_data, **available()}
    extractors.pop("gleanly-comments", None)
    extractors.pop("gleanly-no-refs", None)
    extractors.pop("trafilatura-no-comments", None)
    if wanted:
        extractors = {k: v for k, v in extractors.items() if k in wanted}

    rec: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    junk: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    words: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    sites: dict[str, set[str]] = defaultdict(set)
    n = 0
    for e, html, key in pages(split):
        n += 1
        group = f"{e.kind} ({'tuned on' if e.site in TUNED_ON else 'held out'})"
        sites[group].add(e.site)
        regions = furniture_pages(html)
        for name, fn in extractors.items():
            try:
                text = fn(html, e.url)
            except Exception:
                text = ""
            rec[group][name].append(recall(text, key))
            junk[group][name].append(furniture(text, regions))
            words[group][name].append(len(text.split()))
    if not n:
        print("No pages yet: run `python -m bench.structured build` first.", file=sys.stderr)
        return 1
    names = list(extractors)
    print(f"\nRecipe and shop pages, split={split}: {n} pages")
    print("recall of the publisher's text / share of output that is page furniture / median words")
    print(f"\n{'group':<22}{'pages':>6}{'sites':>6} " + "".join(f"{x:>22}" for x in names))
    for group in sorted(rec):
        cells = "".join(
            f"{statistics.mean(rec[group][x]):>8.3f} /{statistics.mean(junk[group][x]):>5.3f}"
            f" /{statistics.median(words[group][x]):>5.0f}"
            for x in names
        )
        print(f"{group:<22}{len(rec[group][names[0]]):>6}{len(sites[group]):>6} {cells}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench.structured", description="Recipe and shop pages.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="Download the pages and build the keys.")
    b.add_argument("--pick", action="store_true", help="Choose new pages first.")
    b.add_argument("--sites", help="Comma-separated hosts to (re)pick, keeping the rest.")
    r = sub.add_parser("run", help="Score the extractors.")
    r.add_argument("--split", default="test", choices=["all", "dev", "test"])
    r.add_argument("-e", "--extractors", help="Comma-separated subset.")
    args = parser.parse_args(argv)
    if args.cmd == "build":
        kept = asyncio.run(build(args.pick, args.sites.split(",") if args.sites else None))
        save_manifest(kept)
        print(f"{len(kept)} pages with keys in {ROOT}")
        return 0
    return run(args.split, args.extractors.split(",") if args.extractors else None)


if __name__ == "__main__":
    raise SystemExit(main())
