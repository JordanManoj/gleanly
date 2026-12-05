"""All-in-one text acquisition for AI: URL/file -> clean Markdown with quality,
compliance and provenance metadata; web search with the same on every result.

    >>> from gleanly import load, search
    >>> doc = load("https://example.com")
    >>> doc.markdown, doc.quality.score, doc.compliance.ai_use
    >>> results = search("tide pools", backends=["wikipedia"])
    >>> site = crawl("https://docs.example/guide/", limit=20)  # whole sections
    >>> urls = map_site("https://docs.example").urls
"""

from gleanly.__about__ import __version__
from gleanly.client import Client
from gleanly.config import LoadOptions
from gleanly.crawl import acrawl, aiter_crawl, amap, crawl, map_site
from gleanly.errors import (
    AcquisitionError,
    BrowserUnavailable,
    FetchError,
    RobotsDisallowed,
    UnsupportedSourceError,
)
from gleanly.loader import aload, load
from gleanly.models import (
    Block,
    BlockType,
    ComplianceInfo,
    CrawlFailure,
    CrawlResult,
    Document,
    FetchStep,
    FetchTrace,
    MapResult,
    Metadata,
    Provenance,
    QualityReport,
    SearchHit,
    SearchResponse,
    SearchResult,
)
from gleanly.search import asearch, search

__all__ = [
    "AcquisitionError",
    "Block",
    "BlockType",
    "BrowserUnavailable",
    "Client",
    "ComplianceInfo",
    "CrawlFailure",
    "CrawlResult",
    "Document",
    "FetchError",
    "FetchStep",
    "FetchTrace",
    "LoadOptions",
    "MapResult",
    "Metadata",
    "Provenance",
    "QualityReport",
    "RobotsDisallowed",
    "SearchHit",
    "SearchResponse",
    "SearchResult",
    "UnsupportedSourceError",
    "__version__",
    "acrawl",
    "aiter_crawl",
    "aload",
    "amap",
    "asearch",
    "crawl",
    "load",
    "map_site",
    "search",
]
