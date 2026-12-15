"""Shared by the framework adapters: flat metadata, filters, and running async code
from sync methods."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterable, Iterator
from typing import Any, Literal, TypeVar

from gleanly.client import Client
from gleanly.config import LoadOptions
from gleanly.crawl import aiter_crawl
from gleanly.errors import AcquisitionError
from gleanly.models import Block, Document

Mode = Literal["document", "blocks"]
T = TypeVar("T")

# Trust signals: useful for filtering, noise for embeddings and prompts.
TRUST_KEYS = ["quality_score", "ai_use", "license", "fetched_by"]
LOCATION_KEYS = ["block_index", "block_type", "dom_path", "page", "bbox", "char_start", "char_end"]


def doc_metadata(doc: Document) -> dict[str, Any]:
    """Flat, scalar metadata for vector stores."""
    meta: dict[str, Any] = {
        "source": doc.url or doc.source,
        "title": doc.metadata.title,
        "language": doc.quality.language or doc.metadata.language,
        "quality_score": doc.quality.score,
        "ai_use": doc.compliance.ai_use,
        "license": doc.compliance.license,
        "fetched_by": doc.fetch_trace.final_rung,
    }
    return {k: v for k, v in meta.items() if v is not None}


def block_metadata(base: dict[str, Any], index: int, block: Block) -> dict[str, Any]:
    prov = block.provenance
    meta = {**base, "block_index": index, "block_type": block.type.value}
    for key in ("dom_path", "page", "char_start", "char_end"):
        value = getattr(prov, key)
        if value is not None:
            meta[key] = value
    if prov.bbox is not None:
        meta["bbox"] = list(prov.bbox)
    return meta


class Filter:
    def __init__(self, min_quality: float | None, skip_disallowed: bool) -> None:
        self.min_quality = min_quality
        self.skip_disallowed = skip_disallowed

    def keep(self, doc: Document) -> bool:
        if self.skip_disallowed and doc.compliance.ai_use == "disallowed":
            return False
        return self.min_quality is None or doc.quality.score >= self.min_quality


async def iter_sources(
    sources: Iterable[str],
    keep: Filter,
    *,
    continue_on_failure: bool,
    options: LoadOptions | None,
    overrides: dict[str, Any],
) -> AsyncIterator[Document]:
    async with Client(options, **overrides) as client:
        for source in sources:
            try:
                doc = await client.aload(source)
            except AcquisitionError:
                if continue_on_failure:
                    continue
                raise
            if keep.keep(doc):
                yield doc


async def iter_crawl(
    url: str, keep: Filter, *, limit: int, options: LoadOptions | None, kwargs: dict[str, Any]
) -> AsyncIterator[Document]:
    async for doc in aiter_crawl(url, options, limit=limit, **kwargs):
        if keep.keep(doc):
            yield doc


def run_async(agen: AsyncIterator[T]) -> Iterator[T]:
    """Drive an async generator from sync code, one item at a time."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise RuntimeError("Inside a running event loop use the async method instead.")
    loop = asyncio.new_event_loop()
    try:
        while True:
            try:
                yield loop.run_until_complete(agen.__anext__())
            except StopAsyncIteration:
                break
    finally:
        aclose = getattr(agen, "aclose", None)
        if aclose is not None:
            loop.run_until_complete(aclose())
        loop.close()
