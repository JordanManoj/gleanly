"""Links of a page: absolute http(s) URLs in page order, for crawling and for callers."""

from __future__ import annotations

from urllib.parse import urldefrag, urljoin, urlsplit

from lxml.html import HtmlElement


def page_links(root: HtmlElement, base: str | None) -> list[str]:
    """Every ``<a href>`` of the page as an absolute http(s) URL without its #fragment,
    deduplicated, in page order. ``<base href>`` is honoured."""
    for el in root.iter("base"):
        href = (el.get("href") or "").strip()
        if href:
            base = urljoin(base or "", href)
            break
    seen: set[str] = set()
    out: list[str] = []
    for el in root.iter("a"):
        href = (el.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue
        url = urldefrag(urljoin(base or "", href)).url
        if urlsplit(url).scheme not in ("http", "https") or url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


__all__ = ["page_links"]
