"""LlamaIndex readers backed by gleanly.

    pip install "gleanly[llamaindex]"

    from gleanly.integrations.llamaindex import GleanlyReader

    reader = GleanlyReader(min_quality=0.6, skip_disallowed=True)
    docs = reader.load_data(["https://example.com/a", "report.pdf"])
    docs = reader.crawl_data("https://docs.example.com/guide/", limit=30)

Every LlamaIndex ``Document`` carries gleanly's trust signals as metadata
(``quality_score``, ``ai_use``, ``license``, ...); they are kept out of the text that is
embedded or sent to the model, so they filter without adding noise. ``mode="blocks"``
gives one Document per heading, paragraph, table or list, with its source location.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Iterator
from typing import Any

try:
    from llama_index.core.readers.base import BaseReader
    from llama_index.core.schema import Document as LIDocument
except ImportError as exc:  # pragma: no cover - exercised by hand
    raise ImportError(
        'The LlamaIndex reader needs the llamaindex extra: pip install "gleanly[llamaindex]"'
    ) from exc

from gleanly.config import LoadOptions
from gleanly.integrations._common import (
    LOCATION_KEYS,
    TRUST_KEYS,
    Filter,
    Mode,
    block_metadata,
    doc_metadata,
    iter_crawl,
    iter_sources,
    run_async,
)
from gleanly.models import Document

_HIDDEN = TRUST_KEYS + LOCATION_KEYS


def to_llamaindex(doc: Document, mode: Mode = "document") -> list[LIDocument]:
    """Turn one gleanly Document into LlamaIndex Documents."""
    base = doc_metadata(doc)
    source = base["source"]

    def make(text: str, meta: dict[str, Any], id_: str) -> LIDocument:
        return LIDocument(
            text=text,
            metadata=meta,
            id_=id_,
            excluded_embed_metadata_keys=list(_HIDDEN),
            excluded_llm_metadata_keys=list(_HIDDEN),
        )

    if mode == "document":
        return [make(doc.markdown, base, source)]
    return [
        make(b.text, block_metadata(base, i, b), f"{source}#block-{i}")
        for i, b in enumerate(doc.blocks)
    ]


class GleanlyReader(BaseReader):
    """Read URLs and local files, or crawl a site section, with gleanly.

    ``continue_on_failure=True`` skips sources that cannot be loaded (blocked by
    robots.txt, HTTP errors) instead of raising."""

    def __init__(
        self,
        *,
        mode: Mode = "document",
        min_quality: float | None = None,
        skip_disallowed: bool = False,
        continue_on_failure: bool = False,
        options: LoadOptions | None = None,
        **overrides: Any,
    ) -> None:
        self.mode: Mode = mode
        self.filter = Filter(min_quality, skip_disallowed)
        self.continue_on_failure = continue_on_failure
        self.options = options
        self.overrides = overrides

    async def _aiter(self, sources: str | Iterable[str]) -> AsyncIterator[LIDocument]:
        items = [sources] if isinstance(sources, str) else list(sources)
        async for doc in iter_sources(
            items,
            self.filter,
            continue_on_failure=self.continue_on_failure,
            options=self.options,
            overrides=self.overrides,
        ):
            for item in to_llamaindex(doc, self.mode):
                yield item

    async def _acrawl(
        self, url: str, limit: int, kwargs: dict[str, Any]
    ) -> AsyncIterator[LIDocument]:
        opts = self.options
        async for doc in iter_crawl(url, self.filter, limit=limit, options=opts, kwargs=kwargs):
            for item in to_llamaindex(doc, self.mode):
                yield item

    def lazy_load_data(self, sources: str | Iterable[str]) -> Iterator[LIDocument]:  # type: ignore[override]
        return run_async(self._aiter(sources))

    def load_data(self, sources: str | Iterable[str]) -> list[LIDocument]:  # type: ignore[override]
        return list(self.lazy_load_data(sources))

    async def aload_data(self, sources: str | Iterable[str]) -> list[LIDocument]:  # type: ignore[override]
        return [d async for d in self._aiter(sources)]

    def crawl_data(self, url: str, *, limit: int = 50, **crawl_kwargs: Any) -> list[LIDocument]:
        """Crawl a site or docs section (links + sitemaps). Extra keyword arguments go to
        :func:`gleanly.crawl` (``max_depth``, ``include``, ``exclude``, ``entire_site``)."""
        return list(run_async(self._acrawl(url, limit, crawl_kwargs)))

    async def acrawl_data(
        self, url: str, *, limit: int = 50, **crawl_kwargs: Any
    ) -> list[LIDocument]:
        return [d async for d in self._acrawl(url, limit, crawl_kwargs)]
