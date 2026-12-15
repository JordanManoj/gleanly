"""LlamaIndex reader: gleanly Documents become LlamaIndex Documents; trust metadata is
kept out of embeddings and prompts (all HTTP mocked)."""

from __future__ import annotations

import pytest
import respx

pytest.importorskip("llama_index.core")

from llama_index.core.schema import MetadataMode

from gleanly.errors import RobotsDisallowed
from gleanly.integrations.llamaindex import GleanlyReader
from tests.test_crawl import SITE
from tests.test_crawl import _site as crawl_site
from tests.test_langchain import BLOCKED, FAST, GOOD
from tests.test_langchain import _mock as mock_pages


def test_load_data_with_hidden_trust_metadata(mock_http: respx.MockRouter) -> None:
    mock_pages(mock_http)
    docs = GleanlyReader(**FAST).load_data(GOOD)
    assert len(docs) == 1
    doc = docs[0]
    assert doc.id_ == GOOD
    assert "rocky pool" in doc.text
    assert doc.metadata["ai_use"] in ("allowed", "disallowed", "unclear")
    assert 0 < doc.metadata["quality_score"] <= 1
    embedded = doc.get_content(metadata_mode=MetadataMode.EMBED)
    assert "quality_score" not in embedded
    assert "ai_use" not in embedded
    assert "Tide pool" in embedded  # the title stays: it helps retrieval


def test_blocks_and_filters(mock_http: respx.MockRouter) -> None:
    mock_pages(mock_http)
    blocks = GleanlyReader(mode="blocks", **FAST).load_data([GOOD])
    assert len(blocks) > 1
    assert blocks[0].metadata["block_type"] == "heading"
    assert blocks[1].id_ == f"{GOOD}#block-1"
    assert "dom_path" not in blocks[0].get_content(metadata_mode=MetadataMode.LLM)
    assert GleanlyReader(min_quality=1.01, **FAST).load_data(GOOD) == []


def test_failures_raise_or_are_skipped(mock_http: respx.MockRouter) -> None:
    mock_pages(mock_http)
    with pytest.raises(RobotsDisallowed):
        GleanlyReader(**FAST).load_data([BLOCKED, GOOD])
    docs = GleanlyReader(continue_on_failure=True, **FAST).load_data([BLOCKED, GOOD])
    assert [d.metadata["source"] for d in docs] == [GOOD]


async def test_async_and_crawl(mock_http: respx.MockRouter) -> None:
    mock_pages(mock_http)
    assert len(await GleanlyReader(**FAST).aload_data(GOOD)) == 1
    crawl_site(mock_http)
    pages = await GleanlyReader(**FAST).acrawl_data(f"{SITE}/guide/", limit=3)
    assert 1 <= len(pages) <= 3
    assert all(p.metadata["source"].startswith(f"{SITE}/guide/") for p in pages)


def test_sync_crawl(mock_http: respx.MockRouter) -> None:
    crawl_site(mock_http)
    pages = GleanlyReader(**FAST).crawl_data(f"{SITE}/guide/", limit=2)
    assert 1 <= len(pages) <= 2
