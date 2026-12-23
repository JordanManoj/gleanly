"""The HTTP server: every endpoint called through the ASGI app in memory, with all outside
HTTP mocked."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

pytest.importorskip("fastapi")

from gleanly.cli import main
from gleanly.config import LoadOptions
from gleanly.server import build_app, is_loopback, run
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


async def test_health_and_openapi() -> None:
    async with _client(build_app([], OPTS)) as c:
        r = await c.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"
        spec = (await c.get("/openapi.json")).json()
    assert {"/v1/load", "/v1/map", "/v1/search", "/v1/crawl", "/v1/crawl/{job_id}"} <= set(
        spec["paths"]
    )


async def test_load_returns_markdown_quality_and_compliance(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/v1/load", json={"source": PAGE, "include_blocks": True})
    assert r.status_code == 200
    doc = r.json()
    assert doc["url"] == PAGE
    assert "tide pool is a rocky pool" in doc["markdown"]
    assert 0 < doc["quality"]["score"] <= 1
    assert doc["compliance"]["ai_use"] in ("allowed", "disallowed", "unclear")
    assert doc["blocks"][0]["provenance"]["source"] == PAGE


async def test_robots_block_is_403_with_the_reason(mock_http: respx.MockRouter) -> None:
    for path in ("/.well-known/tdmrep.json", "/ai.txt"):
        mock_http.get(f"https://news.example{path}").mock(return_value=httpx.Response(404))
    mock_http.get("https://news.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/v1/load", json={"source": PAGE})
    assert r.status_code == 403
    assert r.json()["error"] == "RobotsDisallowed"


async def test_local_files_are_off_unless_allowed(tmp_path: Path) -> None:
    page = tmp_path / "note.html"
    page.write_text(ARTICLE.format(title="Tide pool"), encoding="utf-8")
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/v1/load", json={"source": str(page)})
    assert r.status_code == 400
    assert "--allow-dir" in r.json()["detail"]
    async with _client(build_app([tmp_path], OPTS)) as c:
        r = await c.post("/v1/load", json={"source": str(page)})
    assert r.status_code == 200
    assert "rocky pool" in r.json()["markdown"]
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/v1/load", json={"source": "file:///etc/passwd"})
    assert r.status_code == 400


async def test_api_key_is_required_when_set(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    app = build_app([], OPTS, api_key="s3cret")
    async with _client(app) as c:
        assert (await c.get("/health")).status_code == 200  # health stays open
        assert (await c.post("/v1/load", json={"source": PAGE})).status_code == 401
        bad = {"Authorization": "Bearer wrong"}
        assert (await c.post("/v1/load", json={"source": PAGE}, headers=bad)).status_code == 401
    for headers in ({"Authorization": "Bearer s3cret"}, {"X-API-Key": "s3cret"}):
        async with _client(app, headers) as c:
            assert (await c.post("/v1/load", json={"source": PAGE})).status_code == 200


async def test_map_and_crawl_job(mock_http: respx.MockRouter) -> None:
    crawl_site(mock_http)
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/v1/map", json={"url": f"{SITE}/guide/", "search": "guide"})
        assert r.status_code == 200
        urls = r.json()["urls"]
        assert urls
        assert all("guide" in u for u in urls)
        assert not any("/guide/private" in u for u in urls)  # robots.txt

        r = await c.post(
            "/v1/crawl", json={"url": f"{SITE}/guide/", "limit": 3, "max_chars_per_page": 300}
        )
        assert r.status_code == 202
        job = r.json()
        assert job["status"] == "running"
        for _ in range(200):
            out = (await c.get(f"/v1/crawl/{job['id']}")).json()
            if out["status"] != "running":
                break
            await asyncio.sleep(0.02)
        assert out["status"] == "completed", out
        assert 1 <= len(out["pages"]) <= 3
        assert all(p["url"].startswith(f"{SITE}/guide/") for p in out["pages"])
        assert all(len(p["markdown"]) <= 300 for p in out["pages"])

        assert (await c.get("/v1/crawl/nope")).status_code == 404
        assert (await c.post("/v1/crawl", json={"url": "file:///etc"})).status_code == 400


async def test_too_many_crawls_at_once(
    mock_http: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gleanly
    import gleanly.server as server

    gate = asyncio.Event()

    async def slow_crawl(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()
        raise RuntimeError("stopped")

    monkeypatch.setattr(gleanly, "acrawl", slow_crawl)
    async with _client(build_app([], OPTS)) as c:
        codes = [
            (await c.post("/v1/crawl", json={"url": f"{SITE}/a{i}/"})).status_code
            for i in range(server.MAX_RUNNING_CRAWLS + 1)
        ]
        gate.set()
        await asyncio.sleep(0.05)
    assert codes[:-1] == [202] * server.MAX_RUNNING_CRAWLS
    assert codes[-1] == 429


async def test_search_loads_and_scores_every_hit(
    mock_http: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    _wiki_api(mock_http, ["Tide pool"])
    bare_site(mock_http, WIKI)
    mock_http.get(f"{WIKI}/wiki/Tide_pool").mock(
        return_value=httpx.Response(200, text=ARTICLE.format(title="Tide pool"), headers=HTML)
    )
    async with _client(build_app([], OPTS)) as c:
        r = await c.post(
            "/v1/search", json={"query": "tide pool animals", "backends": ["wikipedia"]}
        )
        assert r.status_code == 200
        top = r.json()["results"][0]
        assert top["hit"]["url"].endswith("/Tide_pool")
        assert top["document"]["quality"]["score"] > 0
        bad = await c.post("/v1/search", json={"query": "x", "backends": ["nope"]})
    assert bad.status_code == 400


def test_never_listens_beyond_this_machine_without_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GLEANLY_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GLEANLY_API_KEY"):
        run("0.0.0.0", 8787, (), OPTS)
    for host in ("127.0.0.1", "::1", "localhost"):
        assert is_loopback(host)
    for host in ("0.0.0.0", "192.168.1.5"):
        assert not is_loopback(host)


def test_server_refuses_to_ignore_robots() -> None:
    with pytest.raises(ValueError, match="robots"):
        build_app([], LoadOptions(respect_robots=False))


def test_cli_serve_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GLEANLY_API_KEY", raising=False)
    assert main(["serve", "--allow-dir", str(tmp_path / "nope")]) == 2
    assert "not a folder" in capsys.readouterr().err
    assert main(["serve", "--host", "0.0.0.0"]) == 2
    assert "GLEANLY_API_KEY" in capsys.readouterr().err


async def test_load_file_from_the_request_body() -> None:
    html = Path("tests/fixtures/article.html").read_bytes()
    async with _client(build_app([], OPTS)) as c:
        r = await c.post("/v1/load-file", params={"filename": "../../etc/guide.html"}, content=html)
        assert r.status_code == 200
        body = r.json()
        assert body["source"] == "guide.html"  # only the base name is kept
        assert body["url"] is None
        assert "Tide Pools" in body["markdown"]
        assert body["quality"]["score"] > 0
        r = await c.post("/v1/load-file", params={"filename": "notes.txt"}, content=b"Plain notes.")
        assert "Plain notes." in r.json()["markdown"]
        r = await c.post("/v1/load-file", params={"filename": "tool.exe"}, content=b"MZ")
        assert r.status_code == 400
        assert r.json()["error"] == "UnsupportedFile"
        r = await c.post("/v1/load-file", params={"filename": "empty.pdf"}, content=b"")
        assert r.status_code == 400
        assert (await c.post("/v1/load-file", content=html)).status_code == 422  # no filename


async def test_load_file_size_cap_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("gleanly.server.MAX_UPLOAD_BYTES", 1000)
    async with _client(build_app([], OPTS, api_key="s3cret")) as c:
        r = await c.post("/v1/load-file", params={"filename": "a.txt"}, content=b"x")
        assert r.status_code == 401
    async with _client(build_app([], OPTS, api_key="s3cret"), {"X-API-Key": "s3cret"}) as c:
        r = await c.post("/v1/load-file", params={"filename": "a.txt"}, content=b"x" * 2000)
        assert r.status_code == 413
