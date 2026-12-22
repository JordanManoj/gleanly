"""Firecrawl-compatible endpoints: request and answer shapes from Firecrawl's public API
reference, served from the ASGI app in memory with all outside HTTP mocked."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
import respx

pytest.importorskip("fastapi")

from gleanly.config import LoadOptions
from gleanly.server import build_app
from tests.test_crawl import SITE
from tests.test_crawl import _site as crawl_site
from tests.test_search import ARTICLE, WIKI, _wiki_api
from tests.test_search import _site as bare_site

HTML = {"content-type": "text/html; charset=utf-8"}
PAGE = "https://news.example/flood"
OPTS = LoadOptions(min_delay=0, browser="never", archive="never")


def _client(app: Any, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://gleanly.test", headers=headers
    )


def _article(router: respx.MockRouter) -> None:
    bare_site(router, "https://news.example")
    router.get(PAGE).mock(
        return_value=httpx.Response(200, text=ARTICLE.format(title="Tide pool"), headers=HTML)
    )


@pytest.mark.parametrize("version", ["v1", "v2"])
async def test_scrape_answers_in_firecrawl_shape(mock_http: respx.MockRouter, version: str) -> None:
    _article(mock_http)
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post(
            f"/{version}/scrape",
            json={"url": PAGE, "formats": ["markdown", "links"], "onlyMainContent": True},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    data = body["data"]
    assert "rocky pool" in data["markdown"]
    assert isinstance(data["links"], list)
    meta = data["metadata"]
    assert meta["sourceURL"] == PAGE
    assert meta["url"] == PAGE
    assert meta["statusCode"] == 200
    assert meta["title"]
    assert 0 < data["gleanly"]["quality"] <= 1
    assert data["gleanly"]["aiUse"] in ("allowed", "disallowed", "unclear")


async def test_scrape_v2_format_objects_and_default(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post("/v2/scrape", json={"url": PAGE})
        assert set(r.json()["data"]) == {"markdown", "metadata", "gleanly"}
        r = await c.post("/v2/scrape", json={"url": PAGE, "formats": [{"type": "links"}]})
    assert "links" in r.json()["data"]
    assert "markdown" not in r.json()["data"]


@pytest.mark.parametrize(
    ("extra", "word"),
    [
        ({"formats": ["html"]}, "html"),
        ({"formats": ["screenshot"]}, "screenshot"),
        ({"actions": [{"type": "click", "selector": "a"}]}, "actions"),
        ({"includeTags": ["article"]}, "includeTags"),
        ({"headers": {"Cookie": "x"}}, "headers"),
    ],
)
async def test_unsupported_options_are_refused_not_ignored(
    extra: dict[str, Any], word: str
) -> None:
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post("/v2/scrape", json={"url": PAGE, **extra})
    assert r.status_code == 400
    body = r.json()
    assert body["success"] is False
    assert body["code"] == "UNSUPPORTED_BY_GLEANLY"
    assert word in body["error"]


async def test_hosted_only_options_are_accepted(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post(
            "/v1/scrape",
            json={"url": PAGE, "waitFor": 1000, "mobile": True, "proxy": "basic", "maxAge": 0},
        )
    assert r.status_code == 200


async def test_robots_and_local_files(mock_http: respx.MockRouter) -> None:
    for path in ("/.well-known/tdmrep.json", "/ai.txt"):
        mock_http.get(f"https://news.example{path}").mock(return_value=httpx.Response(404))
    mock_http.get("https://news.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post("/v1/scrape", json={"url": PAGE})
        assert r.status_code == 403
        assert r.json()["code"] == "ROBOTS_DISALLOWED"
        r = await c.post("/v1/scrape", json={"url": "file:///etc/passwd"})
        assert r.status_code == 400
        r = await c.post("/v1/scrape", json={})
        assert r.status_code == 400


async def test_api_key_covers_firecrawl_routes(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    app = build_app([], OPTS, api_key="s3cret", firecrawl=True)
    async with _client(app) as c:
        assert (await c.post("/v1/scrape", json={"url": PAGE})).status_code == 401
    async with _client(app, {"Authorization": "Bearer s3cret"}) as c:
        assert (await c.post("/v1/scrape", json={"url": PAGE})).status_code == 200


@pytest.mark.parametrize("version", ["v1", "v2"])
async def test_map_links_shape(mock_http: respx.MockRouter, version: str) -> None:
    crawl_site(mock_http)
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post(f"/{version}/map", json={"url": f"{SITE}/guide/"})
    assert r.status_code == 200
    links = r.json()["links"]
    assert links
    if version == "v1":
        assert all(isinstance(u, str) for u in links)
        urls = links
    else:
        assert all(isinstance(u, dict) and "url" in u for u in links)
        urls = [u["url"] for u in links]
    assert not any("/guide/private" in u for u in urls)  # robots.txt


async def _wait(c: httpx.AsyncClient, url: str) -> dict[str, Any]:
    for _ in range(300):
        out = (await c.get(url)).json()
        if out["status"] != "scraping":
            return out
        await asyncio.sleep(0.02)
    raise AssertionError("crawl did not finish")


@pytest.mark.parametrize("version", ["v1", "v2"])
async def test_crawl_job_lifecycle(mock_http: respx.MockRouter, version: str) -> None:
    crawl_site(mock_http)
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post(
            f"/{version}/crawl",
            json={"url": f"{SITE}/guide/", "limit": 3, "scrapeOptions": {"formats": ["markdown"]}},
        )
        assert r.status_code == 200
        start = r.json()
        assert start["success"] is True
        assert start["url"].endswith(f"/{version}/crawl/{start['id']}")
        out = await _wait(c, f"/{version}/crawl/{start['id']}")
    assert out["status"] == "completed", out
    assert out["completed"] == out["total"] == len(out["data"])
    assert 1 <= len(out["data"]) <= 3
    assert out["next"] is None
    assert out["creditsUsed"] == 0
    for page in out["data"]:
        assert page["metadata"]["sourceURL"].startswith(f"{SITE}/guide/")
        assert "markdown" in page
    assert ("completedAt" in out) == (version == "v2")


async def test_crawl_paths_are_regexes_on_the_path(mock_http: respx.MockRouter) -> None:
    crawl_site(mock_http)
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post(
            "/v2/crawl",
            json={"url": f"{SITE}/guide/", "excludePaths": ["^/guide/b"], "limit": 10},
        )
        out = await _wait(c, f"/v2/crawl/{r.json()['id']}")
    urls = [p["metadata"]["sourceURL"] for p in out["data"]]
    assert urls
    assert not any(u.startswith(f"{SITE}/guide/b") for u in urls)


async def test_crawl_refusals_limits_and_cancel(
    mock_http: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gleanly
    import gleanly.compat.firecrawl as fc

    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post("/v1/crawl", json={"url": SITE, "webhook": {"url": "x"}})
        assert r.status_code == 400
        assert "webhook" in r.json()["error"]
        r = await c.post("/v1/crawl", json={"url": SITE, "allowExternalLinks": True})
        assert r.status_code == 400
        r = await c.get("/v1/crawl/not-a-job")
        assert r.status_code == 404

    gate = asyncio.Event()

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()
        yield None  # pragma: no cover

    monkeypatch.setattr(gleanly, "aiter_crawl", slow)
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        ids = []
        for i in range(fc.MAX_RUNNING):
            r = await c.post("/v2/crawl", json={"url": f"{SITE}/a{i}/", "limit": 500})
            assert r.status_code == 200
            ids.append(r.json()["id"])
        r = await c.post("/v2/crawl", json={"url": f"{SITE}/z/"})
        assert r.status_code == 429
        view = (await c.get(f"/v2/crawl/{ids[0]}")).json()
        assert view["status"] == "scraping"
        assert "lowered to 100" in view["warning"]
        r = await c.delete(f"/v2/crawl/{ids[0]}")
        assert r.json() == {"success": True, "status": "cancelled"}
        await asyncio.sleep(0.05)
        assert (await c.get(f"/v2/crawl/{ids[0]}")).json()["status"] == "cancelled"
        gate.set()


@pytest.mark.parametrize("version", ["v1", "v2"])
async def test_search_shape(
    mock_http: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    _wiki_api(mock_http, ["Tide pool"])
    bare_site(mock_http, WIKI)
    mock_http.get(f"{WIKI}/wiki/Tide_pool").mock(
        return_value=httpx.Response(200, text=ARTICLE.format(title="Tide pool"), headers=HTML)
    )
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        r = await c.post(
            f"/{version}/search",
            json={
                "query": "tide pool animals",
                "limit": 3,
                "scrapeOptions": {"formats": ["markdown"]},
            },
        )
        assert r.status_code == 200
        data = r.json()["data"]
        items = data if version == "v1" else data["web"]
        top = items[0]
        assert top["url"].endswith("/Tide_pool")
        assert top["title"]
        assert "rocky pool" in top["markdown"]
        assert top["metadata"]["sourceURL"]
        assert top["gleanly"]["quality"] > 0
        r = await c.post(f"/{version}/search", json={"query": "x", "sources": ["news"]})
        assert r.status_code == 400


async def test_one_api_per_server() -> None:
    async with _client(build_app([], OPTS, firecrawl=True)) as c:
        assert (await c.post("/v1/load", json={"source": PAGE})).status_code == 404
        assert (await c.get("/health")).status_code == 200
    async with _client(build_app([], OPTS)) as c:
        assert (await c.post("/v2/scrape", json={"url": PAGE})).status_code == 404
