"""The MCP server: every tool called through a real MCP client session (in memory), with
all HTTP mocked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

pytest.importorskip("mcp")

from mcp.shared.memory import create_connected_server_and_client_session

from gleanly.cli import main
from gleanly.config import LoadOptions
from gleanly.mcp_server import SourceRefused, build_server, check_source
from tests.test_crawl import SITE
from tests.test_crawl import _site as crawl_site
from tests.test_search import ARTICLE, WIKI, _wiki_api
from tests.test_search import _site as bare_site

HTML = {"content-type": "text/html; charset=utf-8"}
PAGE = "https://news.example/flood"
OPTS = LoadOptions(min_delay=0, browser="never")


async def _call(tool: str, args: dict[str, Any], allow_dirs: list[Path] | None = None):
    server = build_server(allow_dirs or [], OPTS)
    async with create_connected_server_and_client_session(server._mcp_server) as session:
        return await session.call_tool(tool, args)


def _article(router: respx.MockRouter) -> None:
    bare_site(router, "https://news.example")
    router.get(PAGE).mock(
        return_value=httpx.Response(200, text=ARTICLE.format(title="Tide pool"), headers=HTML)
    )


async def test_lists_four_read_only_tools() -> None:
    server = build_server([], OPTS)
    async with create_connected_server_and_client_session(server._mcp_server) as session:
        init_tools = (await session.list_tools()).tools
    assert sorted(t.name for t in init_tools) == ["crawl", "load", "map_site", "search"]
    for t in init_tools:
        assert t.annotations is not None
        assert t.annotations.readOnlyHint
        assert t.description


async def test_load_returns_markdown_quality_and_compliance(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    res = await _call("load", {"source": PAGE, "include_blocks": True})
    assert not res.isError
    doc = res.structuredContent
    assert doc is not None
    assert doc["url"] == PAGE
    assert "tide pool is a rocky pool" in doc["markdown"]
    assert 0 < doc["quality"]["score"] <= 1
    assert doc["compliance"]["ai_use"] in ("allowed", "disallowed", "unclear")
    assert doc["truncated"] is False
    assert doc["blocks"]
    assert doc["blocks"][0]["provenance"]["source"] == PAGE
    assert doc["blocks"][0]["type"] == "heading"


async def test_load_caps_the_markdown(mock_http: respx.MockRouter) -> None:
    _article(mock_http)
    doc = (await _call("load", {"source": PAGE, "max_chars": 10})).structuredContent
    assert doc is not None
    assert doc["truncated"] is True
    assert len(doc["markdown"]) == 200  # the floor: a useful minimum
    assert doc["markdown_chars"] > 200


async def test_robots_block_is_an_explained_error(mock_http: respx.MockRouter) -> None:
    for path in ("/.well-known/tdmrep.json", "/ai.txt"):
        mock_http.get(f"https://news.example{path}").mock(return_value=httpx.Response(404))
    mock_http.get("https://news.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    res = await _call("load", {"source": PAGE})
    assert res.isError
    text = res.content[0].text  # type: ignore[union-attr]
    assert "RobotsDisallowed" in text


async def test_local_files_are_off_unless_allowed(tmp_path: Path) -> None:
    page = tmp_path / "note.html"
    page.write_text(ARTICLE.format(title="Tide pool"), encoding="utf-8")
    res = await _call("load", {"source": str(page)})
    assert res.isError
    assert "--allow-dir" in res.content[0].text

    res = await _call("load", {"source": str(page)}, allow_dirs=[tmp_path])
    assert not res.isError
    assert "rocky pool" in res.structuredContent["markdown"]  # type: ignore[index]


def test_check_source_rules(tmp_path: Path) -> None:
    inside = tmp_path / "in"
    inside.mkdir()
    (inside / "a.html").write_text("x", encoding="utf-8")
    outside = tmp_path / "secret.txt"
    outside.write_text("x", encoding="utf-8")
    allowed = [inside.resolve()]
    assert check_source("https://a.example/x", []) == "https://a.example/x"
    assert check_source("example.com", []) == "example.com"
    assert check_source(str(inside / "a.html"), allowed).endswith("a.html")
    for bad in ("file:///etc/passwd", "ftp://a.example/x", "", str(outside)):
        with pytest.raises(SourceRefused):
            check_source(bad, allowed)
    with pytest.raises(SourceRefused):  # ".." cannot climb out of the allowed folder
        check_source(str(inside / ".." / "secret.txt"), allowed)


async def test_crawl_and_map(mock_http: respx.MockRouter) -> None:
    crawl_site(mock_http)
    res = await _call("crawl", {"url": f"{SITE}/guide/", "limit": 3, "max_chars_per_page": 300})
    assert not res.isError
    out = res.structuredContent
    assert out is not None
    assert 1 <= len(out["pages"]) <= 3
    assert all(p["url"].startswith(f"{SITE}/guide/") for p in out["pages"])
    assert all(len(p["markdown"]) <= 300 for p in out["pages"])

    res = await _call("map_site", {"url": f"{SITE}/guide/", "search": "guide"})
    assert not res.isError
    urls = res.structuredContent["urls"]  # type: ignore[index]
    assert urls
    assert all("guide" in u for u in urls)
    assert not any("/guide/private" in u for u in urls)  # robots.txt


async def test_crawl_refuses_non_http(mock_http: respx.MockRouter) -> None:
    res = await _call("crawl", {"url": "file:///etc"})
    assert res.isError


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
    res = await _call("search", {"query": "tide pool animals", "backends": ["wikipedia"]})
    assert not res.isError
    out = res.structuredContent
    assert out is not None
    top = out["results"][0]
    assert top["hit"]["url"].endswith("/Tide_pool")
    assert top["document"]["quality"]["score"] > 0
    assert "document" in top
    assert "markdown" in top["document"]


def test_server_refuses_to_ignore_robots() -> None:
    with pytest.raises(ValueError, match="robots"):
        build_server([], LoadOptions(respect_robots=False))


def test_cli_rejects_a_missing_allow_dir(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert main(["mcp", "--allow-dir", str(tmp_path / "nope")]) == 2
    assert "not a folder" in capsys.readouterr().err
