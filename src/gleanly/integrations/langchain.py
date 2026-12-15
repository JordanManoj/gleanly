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
from typing import Any

try:
    from langchain_core.document_loaders import BaseLoader
    from langchain_core.documents import Document as LCDocument
except ImportError as exc:  # pragma: no cover - exercised by hand
    raise ImportError(
        'The LangChain loaders need the langchain extra: pip install "gleanly[langchain]"'
    ) from exc

from gleanly.config import LoadOptions
from gleanly.integrations._common import (
    Filter,
    Mode,
    block_metadata,
    doc_metadata,
    iter_crawl,
    iter_sources,
    run_async,
)
from gleanly.models import Document


def to_langchain(doc: Document, mode: Mode = "document") -> list[LCDocument]:
    """Turn one gleanly Document into LangChain Documents."""
    base = doc_metadata(doc)
    if mode == "document":
        return [LCDocument(page_content=doc.markdown, metadata=base)]
    return [
        LCDocument(page_content=b.text, metadata=block_metadata(base, i, b))
        for i, b in enumerate(doc.blocks)
    ]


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
        self.filter = Filter(min_quality, skip_disallowed)
        self.continue_on_failure = continue_on_failure
        self.options = options
        self.overrides = overrides

    async def alazy_load(self) -> AsyncIterator[LCDocument]:
        async for doc in iter_sources(
            self.sources,
            self.filter,
            continue_on_failure=self.continue_on_failure,
            options=self.options,
            overrides=self.overrides,
        ):
            for item in to_langchain(doc, self.mode):
                yield item

    def lazy_load(self) -> Iterator[LCDocument]:
        return run_async(self.alazy_load())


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
        self.filter = Filter(min_quality, skip_disallowed)
        self.options = options
        self.crawl_kwargs = crawl_kwargs

    async def alazy_load(self) -> AsyncIterator[LCDocument]:
        async for doc in iter_crawl(
            self.url, self.filter, limit=self.limit, options=self.options, kwargs=self.crawl_kwargs
        ):
            for item in to_langchain(doc, self.mode):
                yield item

    def lazy_load(self) -> Iterator[LCDocument]:
        return run_async(self.alazy_load())
