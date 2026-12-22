"""What the MCP server and the HTTP server share: which sources a server may load, size
caps, and the JSON form of a Document an AI tool or a workflow needs."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gleanly.models import Document

MAX_CHARS = 200_000  # hard cap per answer field, whatever the caller asks for
MAX_CRAWL_PAGES = 100
MAX_MAP_URLS = 5_000
MAX_SEARCH_RESULTS = 20


class SourceRefused(ValueError):
    """A source the server will not load (scheme, or a file outside the allowed folders)."""


def check_source(source: str, allow_dirs: Sequence[Path]) -> str:
    """Return ``source`` if the server may load it, else raise :class:`SourceRefused`."""
    s = source.strip()
    if not s:
        raise SourceRefused("Empty source.")
    if s.lower().startswith(("http://", "https://")):
        return s
    if "://" in s or s.lower().startswith("file:"):
        raise SourceRefused("Only http:// and https:// URLs (or allowed local files) are loaded.")
    path = Path(s).expanduser()
    if path.exists() or path.is_absolute() or "\\" in s or s.startswith((".", "~")):
        if not allow_dirs:
            raise SourceRefused(
                "Local files are off. Start the server with --allow-dir FOLDER to allow "
                "reading files inside FOLDER."
            )
        real = path.resolve()
        if not any(real.is_relative_to(d) for d in allow_dirs):
            folders = ", ".join(str(d) for d in allow_dirs)
            raise SourceRefused(f"{s!r} is outside the allowed folders ({folders}).")
        return str(real)
    return s  # a bare domain such as "example.com"; gleanly adds https://


def _cap(n: int, low: int, high: int) -> int:
    return max(low, min(int(n), high))


def _cut(text: str, max_chars: int) -> tuple[str, bool]:
    n = _cap(max_chars, 200, MAX_CHARS)
    return (text, False) if len(text) <= n else (text[:n], True)


def document_json(doc: Document, *, max_chars: int, include_blocks: bool = False) -> dict[str, Any]:
    """The parts of a Document an assistant needs, as plain JSON, size-capped."""
    markdown, truncated = _cut(doc.markdown, max_chars)
    meta = doc.metadata.model_dump(mode="json", exclude_none=True, exclude={"structured_data"})
    out: dict[str, Any] = {
        "url": doc.url,
        "source": doc.source,
        "metadata": meta,
        "markdown": markdown,
        "markdown_chars": len(doc.markdown),
        "truncated": truncated,
        "quality": doc.quality.model_dump(mode="json", exclude_none=True),
        "compliance": doc.compliance.model_dump(mode="json", exclude_none=True),
        "fetched_by": doc.fetch_trace.final_rung,
    }
    if include_blocks:
        out["blocks"] = [
            {
                "type": b.type.value,
                "text": b.text,
                "provenance": b.provenance.model_dump(mode="json", exclude_none=True),
            }
            for b in doc.blocks
            if b.provenance.char_start is None or b.provenance.char_start < len(markdown)
        ]
    return out
