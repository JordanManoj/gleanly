"""Whole sites: ``map`` lists a site's pages, ``crawl`` loads them.

Both stay polite: robots.txt is honoured for every URL (sitemaps included), requests to
one host are spaced by the per-host delay (and the site's ``Crawl-delay``), and nothing
is done to get past blocks. A page that fails is reported with its reason; the crawl
goes on.

Scope: by default a crawl stays inside the start URL's section, e.g. a crawl from
``https://docs.example/guide/`` only follows ``/guide/...`` pages. ``entire_site=True``
follows every page of the host; ``include_subdomains=True`` also ``blog.example``-style
hosts of the same site. ``include``/``exclude`` are regular expressions matched against
the URL path (with query).
"""

from __future__ import annotations

import asyncio
import gzip
import re
import zlib
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from lxml import etree  # pyright: ignore[reportAttributeAccessIssue]

from gleanly.clean.html import parse_html
from gleanly.clean.links import page_links
from gleanly.client import Client
from gleanly.config import LoadOptions
from gleanly.errors import AcquisitionError, RobotsDisallowed
from gleanly.fetch.http import origin_of
from gleanly.models import CrawlFailure, CrawlResult, Document, MapResult
from gleanly.search.fusion import normalise_url

SitemapMode = Literal["include", "skip", "only"]

MAX_SITEMAP_FILES = 50  # sitemap index files can nest; stop after this many
MAX_SITEMAP_BYTES = 50_000_000  # the sitemaps.org limit for one uncompressed file
# Files a text crawl has no use for (PDFs and pages are kept; images are skipped
# because a site's images are rarely what a crawl is for: load() reads one on request).
_SKIP_SUFFIX = re.compile(
    r"\.(?:jpe?g|png|gif|webp|svg|ico|bmp|tiff?|avif|css|js|mjs|json|xml|rss|atom|zip|gz|"
    r"tgz|bz2|7z|rar|tar|exe|dmg|msi|apk|iso|bin|woff2?|ttf|otf|eot|mp[34]|m4[av]|mov|avi|"
    r"wmv|webm|ogg|wav|flac|docx?|xlsx?|pptx?)$",
    re.I,
)


# ------------------------------------------------------------------------------ scope
@dataclass
class Scope:
    """Which URLs belong to a crawl or map."""

    start: str
    entire_site: bool = False
    include_subdomains: bool = False
    include: list[re.Pattern[str]] = field(default_factory=list)
    exclude: list[re.Pattern[str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        parts = urlsplit(self.start)
        self.host = parts.netloc.lower().removeprefix("www.")
        path = parts.path or "/"
        # "/guide/intro" is a page: its section is "/guide/"
        self.prefix = path if path.endswith("/") else path.rsplit("/", 1)[0] + "/"

    def contains(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            return False
        host = parts.netloc.lower().removeprefix("www.")
        if host != self.host and not (self.include_subdomains and host.endswith("." + self.host)):
            return False
        path = parts.path or "/"
        if not self.entire_site and host == self.host and not (path + "/").startswith(self.prefix):
            return False
        if _SKIP_SUFFIX.search(path):
            return False
        target = path + (f"?{parts.query}" if parts.query else "")
        if self.include and not any(p.search(target) for p in self.include):
            return False
        return not any(p.search(target) for p in self.exclude)


def _compile(patterns: Iterable[str] | None) -> list[re.Pattern[str]]:
    return [re.compile(p) for p in patterns or ()]


# --------------------------------------------------------------------------- sitemaps
_XML = etree.XMLParser(
    resolve_entities=False, no_network=True, recover=True, huge_tree=False, load_dtd=False
)


def _ungzip(data: bytes) -> bytes:
    if data[:2] != b"\x1f\x8b":
        return data
    out = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(data, MAX_SITEMAP_BYTES)
    return out


def parse_sitemap(data: bytes) -> tuple[list[str], list[str]]:
    """``(page URLs, nested sitemap URLs)`` of a sitemap or sitemap index (gzip or not).
    Plain-text sitemaps (one URL per line) are read too."""
    try:
        data = _ungzip(data)
    except (OSError, zlib.error, gzip.BadGzipFile):
        return [], []
    head = data.lstrip()[:200].lower()
    if not head.startswith(b"<"):
        lines = data.decode("utf-8", "replace").splitlines()
        return [ln.strip() for ln in lines if ln.strip().startswith(("http://", "https://"))], []
    try:
        root = etree.fromstring(data, _XML)
    except etree.XMLSyntaxError:
        return [], []
    if root is None:
        return [], []
    locs = [
        (el.text or "").strip()
        for el in root.iter()
        if isinstance(el.tag, str) and etree.QName(el).localname == "loc"
    ]
    locs = [u for u in locs if u.startswith(("http://", "https://"))]
    if etree.QName(root).localname == "sitemapindex":
        return [], locs
    return locs, []


async def _sitemap_urls(client: Client, start: str, warnings: list[str]) -> list[str]:
    queue = await client.sitemaps(start)
    if not queue:
        queue = [f"{origin_of(start)}/sitemap.xml"]
    seen: set[str] = set()
    pages: list[str] = []
    while queue and len(seen) < MAX_SITEMAP_FILES:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        resp = await client.fetch_raw(url, max_bytes=MAX_SITEMAP_BYTES)
        if resp is None:
            continue
        found, nested = parse_sitemap(resp.content)
        pages += found
        queue += nested
    if queue:
        warnings.append(f"stopped after {MAX_SITEMAP_FILES} sitemap files")
    return pages


# -------------------------------------------------------------------------------- map
async def amap(
    url: str,
    options: LoadOptions | None = None,
    *,
    limit: int = 5000,
    search: str | None = None,
    entire_site: bool = True,
    include_subdomains: bool = False,
    sitemap: SitemapMode = "include",
    client: Client | None = None,
    **overrides: Any,
) -> MapResult:
    """List a site's pages from its sitemaps and the start page's links (async).

    Only URLs robots.txt allows are listed. ``search`` keeps URLs containing every word
    of it (case ignored)."""
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    own = client is None
    client = client or Client(options, **overrides)
    try:
        scope = Scope(url, entire_site=entire_site, include_subdomains=include_subdomains)
        result = MapResult(url=url)
        found: list[tuple[str, str]] = []
        if sitemap != "skip":
            found += [(u, "sitemap") for u in await _sitemap_urls(client, url, result.warnings)]
        if sitemap != "only":
            resp = await client.fetch_raw(url)
            if resp is None:
                result.warnings.append(f"could not read the start page {url}")
            elif "html" in resp.content_type:
                found += [(u, "links") for u in page_links(parse_html(resp.text()), resp.url)]
            found.insert(0, (url, "links"))
        words = (search or "").lower().split()
        seen: set[str] = set()
        for u, source in found:
            key = normalise_url(u)
            if key in seen or not scope.contains(u):
                continue
            if words and not all(w in u.lower() for w in words):
                continue
            seen.add(key)
            if not await client.robots_allows(u):
                result.skipped_by_robots += 1
                continue
            result.urls.append(u)
            result.sources[source] = result.sources.get(source, 0) + 1
            if len(result.urls) >= limit:
                result.warnings.append(f"stopped at the limit of {limit} URLs")
                break
        return result
    finally:
        if own:
            await client.aclose()


# ------------------------------------------------------------------------------ crawl
async def aiter_crawl(
    url: str,
    options: LoadOptions | None = None,
    *,
    limit: int = 50,
    max_depth: int = 3,
    include: Iterable[str] | None = None,
    exclude: Iterable[str] | None = None,
    entire_site: bool = False,
    include_subdomains: bool = False,
    sitemap: SitemapMode = "include",
    concurrency: int = 4,
    client: Client | None = None,
    result: CrawlResult | None = None,
    **overrides: Any,
) -> AsyncIterator[Document]:
    """Load the pages of a site one by one, yielding each :class:`Document` as soon as it
    is ready. Pass a :class:`CrawlResult` as ``result`` to also collect failures and
    counts. See the module notes for scope."""
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    scope = Scope(
        url,
        entire_site=entire_site,
        include_subdomains=include_subdomains,
        include=_compile(include),
        exclude=_compile(exclude),
    )
    stats = result if result is not None else CrawlResult(url=url)
    own = client is None
    client = client or Client(options, **overrides)
    seen: set[str] = set()
    queue: asyncio.Queue[tuple[str, int]] = asyncio.Queue()

    def offer(u: str, depth: int) -> None:
        key = normalise_url(u)
        if key in seen or not scope.contains(u):
            return
        seen.add(key)
        stats.discovered += 1
        queue.put_nowait((u, depth))

    # the start page is loaded even when include/exclude would leave it out: its links
    # lead to the pages that are wanted
    seen.add(normalise_url(url))
    stats.discovered += 1
    queue.put_nowait((url, 0))
    try:
        if sitemap != "skip":
            for u in await _sitemap_urls(client, url, stats.warnings):
                offer(u, 1)
            if sitemap == "only":
                max_depth = min(max_depth, 1)
        started = 0
        done: asyncio.Queue[Document | None] = asyncio.Queue()

        async def worker() -> None:
            nonlocal started
            while True:
                try:
                    u, depth = queue.get_nowait()
                except asyncio.QueueEmpty:
                    await done.put(None)
                    return
                if not await client.robots_allows(u):  # does not count toward the limit
                    stats.skipped_by_robots += 1
                    continue
                if started >= limit:
                    queue.put_nowait((u, depth))  # still waiting: counted in the warning
                    await done.put(None)
                    return
                started += 1
                try:
                    doc = await client.aload(u)
                except RobotsDisallowed:
                    stats.skipped_by_robots += 1
                    continue
                except AcquisitionError as exc:
                    stats.failed.append(CrawlFailure(url=u, reason=str(exc)))
                    continue
                if doc.url:
                    seen.add(normalise_url(doc.url))
                if depth < max_depth and sitemap != "only":
                    for link in doc.links:
                        offer(link, depth + 1)
                await done.put(doc)

        # Workers end when the queue is empty; pages they load can add more work, so
        # restart workers while there is any.
        while not queue.empty() and started < limit:
            workers = [asyncio.create_task(worker()) for _ in range(max(1, concurrency))]
            finished = 0
            while finished < len(workers):
                item = await done.get()
                if item is None:
                    finished += 1
                    continue
                stats.documents.append(item)
                yield item
            await asyncio.gather(*workers)
        if started >= limit and not queue.empty():
            stats.warnings.append(
                f"stopped at the limit of {limit} pages; {queue.qsize()} more were found"
            )
    finally:
        if own:
            await client.aclose()


async def acrawl(url: str, options: LoadOptions | None = None, **kwargs: Any) -> CrawlResult:
    """Crawl a site and return every page (async). Arguments as :func:`aiter_crawl`."""
    result = CrawlResult(url=url if "://" in url else "https://" + url)
    async for _ in aiter_crawl(url, options, result=result, **kwargs):
        pass
    return result


def _run(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    coro.close()
    raise RuntimeError(
        "called from a running event loop (e.g. Jupyter or async code); use the a- version "
        "(`await acrawl(...)` / `await amap(...)`) instead."
    )


def crawl(url: str, options: LoadOptions | None = None, **kwargs: Any) -> CrawlResult:
    """Crawl a site: load its pages (default: up to 50, 3 links deep, the start URL's
    section only) into Documents. Keyword arguments as :func:`aiter_crawl`, plus any
    :class:`LoadOptions` field."""
    return _run(acrawl(url, options, **kwargs))


def map_site(url: str, options: LoadOptions | None = None, **kwargs: Any) -> MapResult:
    """List a site's pages without loading them. Keyword arguments as :func:`amap`."""
    return _run(amap(url, options, **kwargs))


__all__ = [
    "Scope",
    "acrawl",
    "aiter_crawl",
    "amap",
    "crawl",
    "map_site",
    "parse_sitemap",
]
