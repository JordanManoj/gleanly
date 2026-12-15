"""LangChain loaders: gleanly Documents become LangChain Documents with flat trust
metadata (all HTTP mocked)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

pytest.importorskip("langchain_core")

from gleanly.errors import RobotsDisallowed
from gleanly.integrations.langchain import GleanlyCrawlLoader, GleanlyLoader
from tests.test_crawl import SITE
from tests.test_crawl import _site as crawl_site
from tests.test_search import ARTICLE
from tests.test_search import _site as bare_site

HTML = {"content-type": "text/html; charset=utf-8"}
GOOD = "https://news.example/tide"
BLOCKED = "https://closed.example/page"
FAST = {"min_delay": 0, "browser": "never"}


def _mock(router: respx.MockRouter) -> None:
    bare_site(router, "https://news.example")
    router.get(GOOD).mock(
        return_value=httpx.Response(200, text=ARTICLE.format(title="Tide pool"), headers=HTML)
    )
    for path in ("/.well-known/tdmrep.json", "/ai.txt"):
        router.get(f"https://closed.example{path}").mock(return_value=httpx.Response(404))
    router.get("https://closed.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )


def test_document_mode_carries_trust_metadata(mock_http: respx.MockRouter) -> None:
    _mock(mock_http)
    docs = GleanlyLoader(GOOD, **FAST).load()
    assert len(docs) == 1
    doc = docs[0]
    assert "rocky pool" in doc.page_content
    meta = doc.metadata
    assert meta["source"] == GOOD
    assert meta["title"] == "Tide pool"
    assert 0 < meta["quality_score"] <= 1
    assert meta["ai_use"] in ("allowed", "disallowed", "unclear")
    assert all(isinstance(v, (str, int, float, bool)) for v in meta.values())


def test_blocks_mode_keeps_source_locations(mock_http: respx.MockRouter) -> None:
    _mock(mock_http)
    docs = GleanlyLoader([GOOD], mode="blocks", **FAST).load()
    assert len(docs) > 1
    assert docs[0].metadata["block_type"] == "heading"
    assert all("dom_path" in d.metadata for d in docs)
    assert [d.metadata["block_index"] for d in docs] == list(range(len(docs)))


def test_filters_drop_low_quality_pages(mock_http: respx.MockRouter) -> None:
    _mock(mock_http)
    assert GleanlyLoader(GOOD, min_quality=1.01, **FAST).load() == []


def test_failures_raise_or_are_skipped(mock_http: respx.MockRouter) -> None:
    _mock(mock_http)
    with pytest.raises(RobotsDisallowed):
        GleanlyLoader([BLOCKED, GOOD], **FAST).load()
    docs = GleanlyLoader([BLOCKED, GOOD], continue_on_failure=True, **FAST).load()
    assert [d.metadata["source"] for d in docs] == [GOOD]


def test_local_files(tmp_path: Path) -> None:
    page = tmp_path / "note.html"
    page.write_text(ARTICLE.format(title="Tide pool"), encoding="utf-8")
    docs = GleanlyLoader(str(page)).load()
    assert "rocky pool" in docs[0].page_content


async def test_async_and_crawl(mock_http: respx.MockRouter) -> None:
    _mock(mock_http)
    docs = await GleanlyLoader(GOOD, **FAST).aload()
    assert len(docs) == 1
    crawl_site(mock_http)
    pages = await GleanlyCrawlLoader(f"{SITE}/guide/", limit=3, **FAST).aload()
    assert 1 <= len(pages) <= 3
    assert all(p.metadata["source"].startswith(f"{SITE}/guide/") for p in pages)


def test_sync_crawl(mock_http: respx.MockRouter) -> None:
    crawl_site(mock_http)
    pages = GleanlyCrawlLoader(f"{SITE}/guide/", limit=2, **FAST).load()
    assert 1 <= len(pages) <= 2
