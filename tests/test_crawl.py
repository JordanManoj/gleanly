"""map and crawl over a mocked site (no real network)."""

from __future__ import annotations

import gzip

import httpx
import pytest
import respx

from gleanly import CrawlResult, MapResult, acrawl, amap, crawl, map_site
from gleanly.crawl import Scope, aiter_crawl, parse_sitemap

SITE = "https://docs.example"
HTML = "text/html; charset=utf-8"
ROBOTS = f"User-agent: *\nDisallow: /guide/private\nSitemap: {SITE}/sitemap_index.xml\n"
PROSE = (
    "Tide pools hold water when the sea goes out, and many small animals live in them. "
    "Anemones, snails and crabs share the rocks and wait for the next high tide to come. "
)


def _page(title: str, links: list[str]) -> str:
    anchors = "".join(f'<li><a href="{h}">{h}</a></li>' for h in links)
    return (
        f"<html><head><title>{title}</title></head><body><nav><ul>{anchors}</ul></nav>"
        f"<article><h1>{title}</h1><p>{PROSE * 3}</p><p>{PROSE * 2}</p></article></body></html>"
    )


PAGES = {
    "/guide/": ["/guide/intro", "intro#top", "/guide/private/notes", "/blog/news", "/logo.png"],
    "/guide/intro": ["/guide/", "/guide/advanced", "https://other.example/x"],
    "/guide/advanced": ["/guide/deep/one"],
    "/guide/deep/one": ["/guide/deep/two"],
    "/guide/deep/two": [],
    "/guide/from-sitemap": [],
    "/blog/news": ["/guide/"],
}

INDEX = f"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>{SITE}/sitemap-pages.xml.gz</loc></sitemap>
</sitemapindex>"""
URLSET = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{SITE}/guide/from-sitemap</loc></url>
  <url><loc>{SITE}/guide/private/secret</loc></url>
  <url><loc>{SITE}/blog/news</loc></url>
</urlset>"""


def _site(router: respx.MockRouter, *, gone: str | None = None) -> None:
    router.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(200, text=ROBOTS))
    router.get(f"{SITE}/.well-known/tdmrep.json").mock(return_value=httpx.Response(404))
    router.get(f"{SITE}/ai.txt").mock(return_value=httpx.Response(404))
    router.get(f"{SITE}/sitemap_index.xml").mock(return_value=httpx.Response(200, text=INDEX))
    router.get(f"{SITE}/sitemap-pages.xml.gz").mock(
        return_value=httpx.Response(200, content=gzip.compress(URLSET.encode()))
    )
    for path, links in PAGES.items():
        if path == gone:
            router.get(f"{SITE}{path}").mock(return_value=httpx.Response(404))
            continue
        router.get(f"{SITE}{path}").mock(
            return_value=httpx.Response(
                200, text=_page(path, links), headers={"content-type": HTML}
            )
        )


def test_sitemap_parsing_handles_index_gzip_and_text() -> None:
    assert parse_sitemap(INDEX.encode()) == ([], [f"{SITE}/sitemap-pages.xml.gz"])
    pages, nested = parse_sitemap(gzip.compress(URLSET.encode()))
    assert pages[0] == f"{SITE}/guide/from-sitemap"
    assert nested == []
    assert parse_sitemap(b"https://a.example/1\nnot a url\nhttps://a.example/2\n")[0] == [
        "https://a.example/1",
        "https://a.example/2",
    ]
    assert parse_sitemap(b"\x1f\x8bbroken") == ([], [])


def test_entities_in_a_sitemap_are_not_expanded() -> None:
    evil = (
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
        b"<urlset><url><loc>https://a.example/&e;</loc></url></urlset>"
    )
    pages, _ = parse_sitemap(evil)
    assert all("root:" not in p for p in pages)


def test_scope_keeps_the_section_unless_entire_site() -> None:
    s = Scope(f"{SITE}/guide/intro")
    assert s.contains(f"{SITE}/guide/advanced")
    assert s.contains("https://www.docs.example/guide/x")
    assert not s.contains(f"{SITE}/blog/news")
    assert not s.contains("https://other.example/guide/x")
    assert not s.contains(f"{SITE}/guide/logo.png")
    assert Scope(f"{SITE}/guide/", entire_site=True).contains(f"{SITE}/blog/news")
    assert not Scope(SITE, entire_site=True).contains("https://blog.docs.example/a")
    assert Scope(SITE, include_subdomains=True).contains("https://blog.docs.example/a")


@respx.mock
def test_crawl_follows_links_in_scope_and_respects_robots() -> None:
    _site(respx.mock)
    result = crawl(f"{SITE}/guide/", min_delay=0)
    assert isinstance(result, CrawlResult)
    got = sorted(d.url.removeprefix(SITE) for d in result.documents if d.url)
    assert got == [
        "/guide/",
        "/guide/advanced",
        "/guide/deep/one",  # 3 links deep: the default max_depth, so /deep/two is not loaded
        "/guide/from-sitemap",
        "/guide/intro",
    ]
    # private pages are never requested; other sections and sites are not followed
    assert not any("private" in str(c.request.url) for c in respx.mock.calls)
    assert not any("/blog/" in str(c.request.url) for c in respx.mock.calls)
    assert result.failed == []
    assert result.skipped_by_robots == 2  # private/notes (link), private/secret (sitemap)
    deeper = crawl(f"{SITE}/guide/", min_delay=0, max_depth=4)
    assert f"{SITE}/guide/deep/two" in {d.url for d in deeper.documents}
    assert all(d.quality.word_count > 50 for d in result.documents)
    # links are absolute, without fragments, deduplicated, whole page (nav included)
    first = next(d for d in result.documents if d.url == f"{SITE}/guide/")
    assert first.links[:2] == [f"{SITE}/guide/intro", f"{SITE}/guide/private/notes"]


@respx.mock
def test_crawl_depth_limit_and_failures() -> None:
    _site(respx.mock, gone="/guide/advanced")
    result = crawl(f"{SITE}/guide/", min_delay=0, max_depth=1, sitemap="skip")
    got = sorted(d.url.removeprefix(SITE) for d in result.documents if d.url)
    assert got == ["/guide/", "/guide/intro"]
    result = crawl(f"{SITE}/guide/", min_delay=0, max_depth=2, sitemap="skip")
    assert [f.url for f in result.failed] == [f"{SITE}/guide/advanced"]
    assert "404" in result.failed[0].reason


@respx.mock
def test_crawl_page_limit_include_exclude_and_entire_site() -> None:
    _site(respx.mock)
    result = crawl(f"{SITE}/guide/", min_delay=0, limit=2, concurrency=1)
    assert len(result.documents) == 2
    assert any("limit of 2 pages" in w for w in result.warnings)
    result = crawl(f"{SITE}/guide/", min_delay=0, exclude=[r"^/guide/deep/"])
    assert not any("/deep/" in (d.url or "") for d in result.documents)
    result = crawl(SITE + "/guide/", min_delay=0, entire_site=True, include=[r"^/blog/"])
    urls = {d.url for d in result.documents}
    assert f"{SITE}/blog/news" in urls  # found through the sitemap and links
    assert f"{SITE}/guide/intro" not in urls


@respx.mock
async def test_aiter_crawl_streams_documents() -> None:
    _site(respx.mock)
    seen = [doc.url async for doc in aiter_crawl(f"{SITE}/guide/", min_delay=0, limit=3)]
    assert len(seen) == 3
    assert seen[0] == f"{SITE}/guide/"
    assert (await acrawl(f"{SITE}/guide/", min_delay=0, limit=1)).documents[0].markdown


@respx.mock
def test_map_lists_sitemap_and_links_allowed_by_robots() -> None:
    _site(respx.mock)
    result = map_site(f"{SITE}/guide/", min_delay=0)
    assert isinstance(result, MapResult)
    paths = [u.removeprefix(SITE) for u in result.urls]
    assert paths[0] == "/guide/"
    assert set(paths) == {"/guide/", "/guide/from-sitemap", "/blog/news", "/guide/intro"}
    assert result.skipped_by_robots == 2  # /guide/private/secret and /guide/private/notes
    assert result.sources == {"links": 2, "sitemap": 2}
    assert map_site(f"{SITE}/guide/", min_delay=0, search="sitemap").urls == [
        f"{SITE}/guide/from-sitemap"
    ]


@respx.mock
async def test_map_without_sitemap_uses_links() -> None:
    _site(respx.mock)
    result = await amap(f"{SITE}/guide/", min_delay=0, sitemap="skip", entire_site=False)
    assert {u.removeprefix(SITE) for u in result.urls} == {"/guide/", "/guide/intro"}


def test_sync_wrappers_refuse_a_running_loop() -> None:
    import asyncio

    async def inner() -> None:
        with pytest.raises(RuntimeError, match="acrawl"):
            crawl(SITE)

    asyncio.run(inner())


@respx.mock
def test_full_page_keeps_menus_and_footer() -> None:
    from gleanly import load

    _site(respx.mock)
    page = f"{SITE}/guide/intro"
    main = load(page, min_delay=0)
    whole = load(page, min_delay=0, only_main_content=False)
    assert "/guide/advanced" not in main.markdown  # the menu is boilerplate
    assert "/guide/advanced" in whole.markdown
    assert "Anemones" in whole.markdown
    assert whole.quality.word_count > main.quality.word_count
    assert main.links == whole.links  # links are always the whole page's


def test_cli_map_and_crawl(tmp_path, capsys) -> None:
    import json

    from gleanly.cli import main

    with respx.mock as router:
        _site(router)
        assert main(["map", f"{SITE}/guide/", "--min-delay", "0"]) == 0
        assert f"{SITE}/guide/from-sitemap" in capsys.readouterr().out
        out = tmp_path / "site"
        assert main(["crawl", f"{SITE}/guide/", "--min-delay", "0", "-n", "3", "-o", str(out)]) == 0
        rows = [json.loads(x) for x in (out / "index.jsonl").read_text("utf-8").splitlines()]
        assert len(rows) == 3
        assert rows[0]["file"] == "guide.md"
        assert (out / "guide.md").read_text("utf-8").startswith("# /guide/")
        jl = tmp_path / "pages.jsonl"
        assert main(["crawl", f"{SITE}/guide/", "--min-delay", "0", "-n", "2", "-o", str(jl)]) == 0
        assert len(jl.read_text("utf-8").splitlines()) == 2
