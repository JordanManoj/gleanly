"""LangChain document loaders backed by gleanly.

    pip install "gleanly[langchain]"

    from gleanly.integrations.langchain import GleanlyLoader, GleanlyCrawlLoader

    docs = GleanlyLoader(["https://example.com/a", "report.pdf"]).load()
    docs = GleanlyCrawlLoader("https://docs.example.com/guide/", limit=30).load()

Every LangChain ``Document`` carries gleanly's trust signals as flat metadata (so vector
stores can filter on them): ``quality_score``, ``ai_use``, ``language``, ``title`` and the
source. ``mode="blocks"`` gives one Document per heading, paragraph, table or list, with
its source location (URL + DOM path, or PDF page + box). ``min_quality`` and
``skip_disallowed`` drop pages before they reach your index.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Iterator
from typing import Any, Literal

try:
    from langchain_core.document_loaders import BaseLoader
    from langchain_core.documents import Document as LCDocument
except ImportError as exc:  # pragma: no cover - exercised by hand
    raise ImportError(
        'The LangChain loaders need the langchain extra: pip install "gleanly[langchain]"'
    ) from exc

from gleanly.client import Client
from gleanly.config import LoadOptions
from gleanly.crawl import aiter_crawl
from gleanly.errors import AcquisitionError
from gleanly.models import Document

Mode = Literal["document", "blocks"]


def _metadata(doc: Document) -> dict[str, Any]:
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


def to_langchain(doc: Document, mode: Mode = "document") -> list[LCDocument]:
    """Turn one gleanly Document into LangChain Documents."""
    base = _metadata(doc)
    if mode == "document":
        return [LCDocument(page_content=doc.markdown, metadata=base)]
    out = []
    for i, block in enumerate(doc.blocks):
        prov = block.provenance
        meta = {**base, "block_index": i, "block_type": block.type.value}
        for key in ("dom_path", "page", "char_start", "char_end"):
            value = getattr(prov, key)
            if value is not None:
                meta[key] = value
        if prov.bbox is not None:
            meta["bbox"] = list(prov.bbox)
        out.append(LCDocument(page_content=block.text, metadata=meta))
    return out


class _Filter:
    def __init__(self, min_quality: float | None, skip_disallowed: bool) -> None:
        self.min_quality = min_quality
        self.skip_disallowed = skip_disallowed

    def keep(self, doc: Document) -> bool:
        if self.skip_disallowed and doc.compliance.ai_use == "disallowed":
            return False
        return self.min_quality is None or doc.quality.score >= self.min_quality


class GleanlyLoader(BaseLoader):
    """Load URLs and local files (HTML, PDF, images, text) with gleanly.

    ``continue_on_failure=True`` skips sources that cannot be loaded (blocked by
    robots.txt, HTTP errors) instead of raising."""

    def __init__(
        self,
        sources: str | Iterable[str],
        *,
        mode: Mode = "document",
        min_quality: float | None = None,
        skip_disallowed: bool = False,
        continue_on_failure: bool = False,
        options: LoadOptions | None = None,
        **overrides: Any,
    ) -> None:
        self.sources = [sources] if isinstance(sources, str) else list(sources)
        self.mode: Mode = mode
        self.filter = _Filter(min_quality, skip_disallowed)
        self.continue_on_failure = continue_on_failure
        self.options = options
        self.overrides = overrides

    async def alazy_load(self) -> AsyncIterator[LCDocument]:
        async with Client(self.options, **self.overrides) as client:
            for source in self.sources:
                try:
                    doc = await client.aload(source)
                except AcquisitionError:
                    if self.continue_on_failure:
                        continue
                    raise
                if self.filter.keep(doc):
                    for item in to_langchain(doc, self.mode):
                        yield item

    def lazy_load(self) -> Iterator[LCDocument]:
        return _run_async(self.alazy_load())


class GleanlyCrawlLoader(BaseLoader):
    """Crawl a site or docs section with gleanly (links + sitemaps, robots.txt honoured).
    Extra keyword arguments go to :func:`gleanly.crawl` (``max_depth``, ``include``,
    ``exclude``, ``entire_site``, ...)."""

    def __init__(
        self,
        url: str,
        *,
        limit: int = 50,
        mode: Mode = "document",
        min_quality: float | None = None,
        skip_disallowed: bool = False,
        options: LoadOptions | None = None,
        **crawl_kwargs: Any,
    ) -> None:
        self.url = url
        self.limit = limit
        self.mode: Mode = mode
        self.filter = _Filter(min_quality, skip_disallowed)
        self.options = options
        self.crawl_kwargs = crawl_kwargs

    async def alazy_load(self) -> AsyncIterator[LCDocument]:
        async for doc in aiter_crawl(self.url, self.options, limit=self.limit, **self.crawl_kwargs):
            if self.filter.keep(doc):
                for item in to_langchain(doc, self.mode):
                    yield item

    def lazy_load(self) -> Iterator[LCDocument]:
        return _run_async(self.alazy_load())


def _run_async(agen: AsyncIterator[LCDocument]) -> Iterator[LCDocument]:
    """Drive an async generator from sync code, one item at a time."""
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise RuntimeError("Inside a running event loop use `alazy_load()` / `aload()`.")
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
