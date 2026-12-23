"""Tavily-compatible endpoints: request and answer shapes from Tavily's public API
reference, served from the ASGI app in memory with all outside HTTP mocked."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx

pytest.importorskip("fastapi")

from gleanly.compat.tavily import best_chunks, chunks
from gleanly.config import LoadOptions
from gleanly.server import build_app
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


def _wiki(router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    _wiki_api(router, ["Tide pool"])
    bare_site(router, WIKI)
    router.get(f"{WIKI}/wiki/Tide_pool").mock(
        return_value=httpx.Response(200, text=ARTICLE.format(title="Tide pool"), headers=HTML)
    )


async def test_search_answers_in_tavily_shape(
    mock_http: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    _wiki(mock_http, monkeypatch)
    async with _client(build_app([], OPTS)) as c:
        r = await c.post(
            "/tavily/search",
            json={
                "query": "tide pool animals",
                "max_results": 3,
                "search_depth": "advanced",  # hosted-service option: accepted, ignored
                "include_raw_content": "markdown",
                "include_usage": True,
            },
        )
    assert r.status_code == 200
    body = r.json()
    assert body["query"] == "tide pool animals"
    assert body["answer"] is None
    assert body["images"] == []
    assert isinstance(body["response_time"], float)
    assert body["request_id"]
    assert body["usage"] == {"credits": 0}
    top = body["results"][0]
    assert set(top) >= {"title", "url", "content", "score", "raw_content"}
    assert top["url"].endswith("/Tide_pool")
    assert top["title"]
    assert "pool" in top["content"]
    assert "rocky pool" in top["raw_content"]
    assert 0 <= top["score"] <= 1
    assert top["gleanly"]["aiUse"] in ("allowed", "disallowed", "unclear")
    assert "wikipedia" in body["gleanly"]["backends"]


async def test_search_domain_filters(
    mock_http: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    _wiki(mock_http, monkeypatch)
    async with _client(build_app([], OPTS)) as c:
        r = await c.post(
            "/tavily/search",
            json={"query": "tide pool", "exclude_domains": ["wikipedia.org"]},
        )
        assert r.status_code == 200
        assert r.json()["results"] == []
        r = await c.post(
            "/tavily/search",
            json={"query": "tide pool", "include_domains": ["en.wikipedia.org"]},
        )
        assert r.json()["results"]
        r = await c.post("/tavily/search", json={"query": "x", "include_domains_mode": "prefer"})
        assert r.status_code == 400


@pytest.mark.parametrize(
    ("extra", "word"),
    [
        ({"include_answer": True}, "include_answer"),
        ({"include_answer": "advanced"}, "include_answer"),
        ({"include_images": True}, "include_images"),
        ({"topic": "news"}, "topic"),
        ({"time_range": "week"}, "time_range"),
        ({"exact_match": True}, "exact_match"),
    ],
)
async def test_search_refuses_what_gleanly_cannot_do(extra: dict[str, Any], word: str) -> None:
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/tavily/search", json={"query": "tide pool", **extra})
    assert r.status_code == 400
    assert word in r.json()["detail"]["error"]


async def test_search_needs_query() -> None:
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/tavily/search", json={})
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "query is required."


async def test_extract_shape_and_failures(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    for path in ("/.well-known/tdmrep.json", "/ai.txt"):
        mock_http.get(f"https://closed.example{path}").mock(return_value=httpx.Response(404))
    mock_http.get("https://closed.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    async with _client(build_app([], OPTS)) as c:
        r = await c.post(
            "/tavily/extract",
            json={"urls": [PAGE, "https://closed.example/page", "file:///etc/passwd"]},
        )
    assert r.status_code == 200
    body = r.json()
    assert [x["url"] for x in body["results"]] == [PAGE]
    assert "rocky pool" in body["results"][0]["raw_content"]
    assert body["results"][0]["gleanly"]["quality"] > 0
    failed = {f["url"]: f["error"] for f in body["failed_results"]}
    assert set(failed) == {"https://closed.example/page", "file:///etc/passwd"}
    assert "Robots" in failed["https://closed.example/page"]
    assert body["request_id"]


async def test_extract_single_url_text_and_query(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    async with _client(build_app([], OPTS)) as c:
        r = await c.post(
            "/tavily/extract",
            json={"urls": PAGE, "format": "text", "query": "rocky pool", "chunks_per_source": 1},
        )
    assert r.status_code == 200
    text = r.json()["results"][0]["raw_content"]
    assert "rocky pool" in text
    assert "#" not in text.split("\n")[0]  # plain text, not Markdown headings


async def test_extract_errors() -> None:
    async with _client(build_app([], OPTS)) as c:
        r = await c.post(
            "/tavily/extract", json={"urls": [f"https://a.example/{i}" for i in range(21)]}
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "Max 20 URLs are allowed."
        r = await c.post("/tavily/extract", json={"urls": ["not-a-url"]})
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "All URLs failed validation."
        assert r.json()["detail"]["failed_results"][0]["url"] == "not-a-url"
        r = await c.post("/tavily/extract", json={"urls": []})
        assert r.status_code == 400
        r = await c.post("/tavily/extract", json={"urls": [PAGE], "include_images": True})
        assert r.status_code == 400


async def test_api_key_in_tavily_error_shape(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    app = build_app([], OPTS, api_key="s3cret")
    async with _client(app) as c:
        r = await c.post("/tavily/extract", json={"urls": PAGE})
        assert r.status_code == 401
        assert "API key" in r.json()["detail"]["error"]
    async with _client(app, {"Authorization": "Bearer s3cret"}) as c:
        assert (await c.post("/tavily/extract", json={"urls": PAGE})).status_code == 200


async def test_served_next_to_both_apis() -> None:
    for firecrawl in (False, True):
        async with _client(build_app([], OPTS, firecrawl=firecrawl)) as c:
            r = await c.post("/tavily/search", json={})
            assert r.status_code == 400  # the route exists (needs a query)


def test_chunks_and_best_chunks() -> None:
    text = "\n\n".join(f"Paragraph {i} " + "word " * 30 for i in range(6))
    text += "\n\nThe octopus hides in the tide pool."
    pieces = chunks(text, 200)
    assert all(len(p) <= 200 for p in pieces)
    assert "".join(pieces).replace("\n", "").replace(" ", "") == text.replace("\n", "").replace(
        " ", ""
    )
    best = best_chunks(text, "where does the octopus hide", 1, 200)
    assert "octopus" in best
    assert best_chunks("short text", "x", 3, 200) == "short text"
    two = best_chunks(text, "octopus", 2, 200)
    assert two.count(" [...] ") == 1
