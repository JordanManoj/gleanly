"""Orchestrates the fetch ladder, extraction, quality and compliance into a Document."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from types import TracebackType
from typing import Any
from urllib.parse import urlsplit

import httpx
from lxml.html import HtmlElement

from gleanly.clean.blocks import rescue, with_tables
from gleanly.clean.comments import with_comments
from gleanly.clean.finish import finish_html
from gleanly.clean.html import Extraction, RawBlock, extract_html, markdown_to_plain, parse_html
from gleanly.clean.links import page_links
from gleanly.clean.metadata import extract_metadata, iter_json_ld
from gleanly.compliance import aitxt, tdmrep
from gleanly.compliance.assess import assess, detect_noai
from gleanly.compliance.license import detect_license
from gleanly.compliance.pii import detect_pii
from gleanly.config import LoadOptions
from gleanly.errors import (
    BrowserUnavailable,
    FetchError,
    RobotsDisallowed,
    UnsupportedSourceError,
)
from gleanly.fetch import router
from gleanly.fetch.archive import ARCHIVE_STATUSES, Snapshot, fetch_snapshot, find_snapshot
from gleanly.fetch.browser import render_page
from gleanly.fetch.embedded import extract_embedded
from gleanly.fetch.http import (
    HttpResponse,
    build_client,
    explain_status,
    http_get,
    origin_of,
)
from gleanly.fetch.ratelimit import DomainRateLimiter
from gleanly.fetch.robots import RobotsCache, RobotsVerdict
from gleanly.models import (
    Block,
    BlockType,
    Document,
    FetchStep,
    FetchTrace,
    Metadata,
    Provenance,
)
from gleanly.quality import compute_quality
from gleanly.quality.crosscheck import cross_check

Source = str | os.PathLike[str]
_HTML_TYPES = {"text/html", "application/xhtml+xml", ""}
_TEXT_TYPES = {"text/plain", "text/markdown", "text/x-markdown"}
_IMAGE_SUFFIXES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
# File types load() reads; a missing "name.<ext>" is reported as a missing file.
_FILE_SUFFIXES = {
    ".html",
    ".htm",
    ".xhtml",
    ".pdf",
    ".txt",
    ".md",
    ".markdown",
    ".text",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".bmp",
    ".gif",
    ".webp",
}
_BARE_DOMAIN = re.compile(r"^[\w-]+(\.[\w-]+)+(/.*)?$")


def assemble(raw_blocks: list[RawBlock], source: str) -> tuple[str, list[Block]]:
    """Join blocks into Markdown and record each block's character span."""
    parts: list[str] = []
    blocks: list[Block] = []
    pos = 0
    for rb in raw_blocks:
        if parts:
            pos += 2  # "\n\n" separator
        start = pos
        parts.append(rb.text)
        pos += len(rb.text)
        kind = rb.kind if rb.kind in ("html", "embedded", "text", "pdf", "image") else "html"
        bbox = tuple(round(v, 1) for v in rb.bbox) if rb.bbox else None
        blocks.append(
            Block(
                text=rb.text,
                type=rb.type,
                level=rb.level,
                support=rb.support,
                role="comment" if rb.role == "comment" else "main",
                provenance=Provenance(
                    source=source,
                    kind=kind,  # type: ignore[arg-type]
                    dom_path=rb.dom_path,
                    page=rb.page,
                    bbox=bbox,  # type: ignore[arg-type]
                    char_start=start,
                    char_end=pos,
                ),
            )
        )
    return "\n\n".join(parts), blocks


def _text_blocks(text: str, markdown: bool) -> list[RawBlock]:
    out: list[RawBlock] = []
    for i, chunk in enumerate(re.split(r"\n\s*\n", text.replace("\r\n", "\n"))):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = re.match(r"^(#{1,6})\s+\S", chunk) if markdown else None
        if m and "\n" not in chunk:
            out.append(RawBlock(BlockType.HEADING, chunk, f"chunk[{i}]", len(m.group(1)), "text"))
        else:
            out.append(RawBlock(BlockType.PARAGRAPH, chunk, f"chunk[{i}]", kind="text"))
    return out


async def _none() -> None:
    return None


class Client:
    """Reusable loader. Shares connections, robots.txt cache and per-host rate limits.

    >>> async with Client() as client:
    ...     doc = await client.aload("https://example.com")
    """

    def __init__(
        self,
        options: LoadOptions | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        **overrides: Any,
    ) -> None:
        opts = options or LoadOptions()
        if overrides:
            opts = LoadOptions(**{**opts.model_dump(), **overrides})
        self.options = opts
        self._owns_http = http_client is None
        self._http = http_client or build_client(opts)
        self._robots = RobotsCache(self._http, token=opts.robots_token)
        self._tdm = tdmrep.TdmRepCache(self._http)
        self._aitxt = aitxt.AiTxtCache(self._http)
        self._limiter = DomainRateLimiter(opts.min_delay)

    @property
    def http(self) -> httpx.AsyncClient:
        """The shared HTTP client (honest User-Agent, timeouts), e.g. for search backends."""
        return self._http

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> Client:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    # ------------------------------------------------------- site files (crawl)
    async def robots_allows(self, url: str) -> bool:
        """May this client fetch ``url``? Always True when robots.txt is not respected."""
        if not self.options.respect_robots:
            return True
        return (await self._robots.check(url)).allowed is not False

    async def sitemaps(self, url: str) -> list[str]:
        """Sitemaps listed in robots.txt of ``url``'s site."""
        return await self._robots.sitemaps(url)

    async def fetch_raw(self, url: str, *, max_bytes: int | None = None) -> HttpResponse | None:
        """GET ``url`` politely (robots.txt and the per-host delay honoured), without
        extraction: for sitemaps and link discovery. None when not allowed or failed."""
        if not await self.robots_allows(url):
            return None
        verdict = await self._robots.check(url)
        await self._limiter.wait(urlsplit(url).netloc.lower(), verdict.crawl_delay)
        try:
            resp = await http_get(self._http, url, max_bytes=max_bytes or self.options.max_bytes)
        except httpx.HTTPError:
            return None
        return resp if 200 <= resp.status_code < 300 else None

    # ----------------------------------------------------------------- entry
    async def aload(self, source: Source) -> Document:
        if isinstance(source, os.PathLike):
            return self._load_file(Path(source), str(source))
        src = source.strip()
        if src.lower().startswith(("http://", "https://")):
            return await self._load_url(src, src)
        path = Path(src).expanduser()
        if path.exists():
            return self._load_file(path, src)
        if path.suffix.lower() in _FILE_SUFFIXES and "/" not in src.split("?")[0].rstrip("/"):
            # "report.pdf" or "scan.png" that does not exist: a missing file, not a domain.
            raise UnsupportedSourceError(f"File not found: {src!r}")
        if _BARE_DOMAIN.match(src):
            return await self._load_url("https://" + src, src)
        raise UnsupportedSourceError(f"Not a URL or an existing file: {source!r}")

    # ------------------------------------------------------------------ file
    def _load_file(self, path: Path, source: str) -> Document:
        if not path.is_file():
            raise UnsupportedSourceError(f"Not a file: {path}")
        uri = path.resolve().as_uri()
        suffix = path.suffix.lower()
        data = path.read_bytes()
        trace = FetchTrace(
            steps=[FetchStep(rung="file", url=uri, ok=True, detail=f"{len(data)} bytes")],
            final_url=uri,
            final_rung="file",
        )
        if suffix in (".html", ".htm", ".xhtml"):
            from gleanly.fetch.http import decode_bytes

            root = parse_html(decode_bytes(data))
            extraction, _ = self._html_extraction(root, uri, None, "file", trace)
            extraction, product, recipe = finish_html(extraction, root)
            json_ld = iter_json_ld(root)
            metadata = extract_metadata(root, url=None, content_type="text/html", json_ld=json_ld)
            metadata.product = product
            metadata.recipe = recipe
            license_info = detect_license(root, json_ld, None)
            noai = detect_noai({}, root)
            tdm_signals = [s for s in (tdmrep.from_html(root),) if s]
        elif suffix == ".pdf":
            return self._pdf_document(
                data, source=source, url=uri, trace=trace, robots=None, local=True
            )
        elif suffix in _IMAGE_SUFFIXES:
            return self._image_document(
                data,
                source=source,
                url=uri,
                trace=trace,
                robots=None,
                ctype=_IMAGE_SUFFIXES[suffix],
                local=True,
            )
        elif suffix in (".txt", ".md", ".markdown", ".text"):
            text = data.decode("utf-8", errors="replace").lstrip("﻿")
            extraction = Extraction(_text_blocks(text, suffix != ".txt"), "file")
            metadata = Metadata(content_type="text/markdown" if suffix != ".txt" else "text/plain")
            license_info, noai, tdm_signals = None, [], []
            root = None
        else:
            raise UnsupportedSourceError(
                f"Unsupported file type {suffix or '(none)'}: supported are .html, .pdf, "
                "images (.png, .jpg, .tiff, ...), .txt and .md."
            )
        return self._build(
            source=source,
            url=uri,
            extraction=extraction,
            metadata=metadata,
            trace=trace,
            raw_size=len(data),
            robots=None,
            tdm_signals=tdm_signals,
            noai=noai,
            license_info=license_info,
            check_root=root,
            local=True,
            links=page_links(root, None) if root is not None else None,
        )

    # ------------------------------------------------------------------- web
    async def _check_origin(
        self, url: str, trace: FetchTrace
    ) -> tuple[RobotsVerdict, tdmrep.TdmSignal | None, aitxt.AiTxt | None]:
        o = self.options
        robots, tdm_wk, ai_file = await asyncio.gather(
            self._robots.check(url),
            self._tdm.lookup(url) if o.check_tdmrep else _none(),
            self._aitxt.get(url) if o.check_ai_txt else _none(),
        )
        trace.steps.append(
            FetchStep(
                rung="robots",
                url=f"{origin_of(url)}/robots.txt",
                ok=robots.allowed is not False,
                detail=robots.detail,
            )
        )
        if o.check_tdmrep:
            trace.steps.append(
                FetchStep(
                    rung="tdmrep",
                    url=f"{origin_of(url)}/.well-known/tdmrep.json",
                    ok=True,
                    detail=tdm_wk.describe() if tdm_wk else "no matching TDMRep rule",
                )
            )
        if o.check_ai_txt:
            trace.steps.append(
                FetchStep(
                    rung="ai.txt",
                    url=f"{origin_of(url)}/ai.txt",
                    ok=True,
                    detail="found" if ai_file else "no ai.txt",
                )
            )
        if robots.allowed is False and o.respect_robots:
            reason = (
                f"robots.txt does not allow '{o.robots_token}' to fetch {url} "
                f"({robots.detail}). Pass respect_robots=False only if you have permission."
            )
            trace.failure_reason = reason
            raise RobotsDisallowed(reason, url=url, trace=trace)
        return robots, tdm_wk, ai_file

    async def _load_url(self, url: str, source: str) -> Document:
        trace = FetchTrace()
        robots, tdm_wk, ai_file = await self._check_origin(url, trace)
        resp, snapshot, live_failure = await self._fetch(url, robots, trace)
        doc = await self._load_response(
            url, source, resp, trace, robots, tdm_wk, ai_file, archived=snapshot is not None
        )
        if snapshot is not None:
            doc.fetch_trace.final_rung = "archive"
            doc.fetch_trace.archived_from = snapshot.url
            doc.quality.warnings.append(
                f"The live page was unavailable ({live_failure}); this is the Internet "
                f"Archive's copy from {snapshot.date}, which may be out of date."
            )
        return doc

    async def _fetch(
        self, url: str, robots: RobotsVerdict, trace: FetchTrace
    ) -> tuple[HttpResponse, Snapshot | None, str]:
        """Rung 1 (plain HTTP), then the archive rung when the live page failed."""
        o = self.options
        await self._limiter.wait(urlsplit(url).netloc.lower(), robots.crawl_delay)
        status: int | None = None
        try:
            resp = await http_get(self._http, url, max_bytes=o.max_bytes)
        except httpx.TimeoutException:
            failure = f"Timed out after {o.timeout}s."
        except httpx.TooManyRedirects:
            failure = "Too many redirects."
        except httpx.HTTPError as exc:
            failure = f"Network error: {type(exc).__name__}: {exc}"
        else:
            ok = 200 <= resp.status_code < 300
            trace.steps.append(
                FetchStep(
                    rung="http",
                    url=resp.url,
                    ok=ok,
                    status_code=resp.status_code,
                    duration_ms=resp.elapsed_ms,
                    detail=f"{resp.content_type or 'unknown type'}, {len(resp.content)} bytes",
                )
            )
            if ok:
                return resp, None, ""
            status = resp.status_code
            failure = explain_status(resp.status_code, resp.headers)
        if status is None:
            trace.steps.append(FetchStep(rung="http", url=url, ok=False, detail=failure))
        if o.archive == "auto" and (status is None or status in ARCHIVE_STATUSES):
            archived = await self._from_archive(url, trace)
            if archived is not None:
                return archived[0], archived[1], failure
        trace.failure_reason = failure
        raise FetchError(failure, url=url, trace=trace)

    async def _from_archive(
        self, url: str, trace: FetchTrace
    ) -> tuple[HttpResponse, Snapshot] | None:
        snapshot = await find_snapshot(self._http, url)
        if snapshot is None:
            trace.steps.append(
                FetchStep(rung="archive", url=url, ok=False, detail="no Wayback Machine snapshot")
            )
            return None
        verdict = await self._robots.check(snapshot.url)
        if verdict.allowed is False and self.options.respect_robots:
            trace.steps.append(
                FetchStep(rung="archive", url=snapshot.url, ok=False, detail="archive's robots.txt")
            )
            return None
        await self._limiter.wait(urlsplit(snapshot.url).netloc.lower(), verdict.crawl_delay)
        resp = await fetch_snapshot(self._http, snapshot, url, max_bytes=self.options.max_bytes)
        trace.steps.append(
            FetchStep(
                rung="archive",
                url=snapshot.url,
                ok=resp is not None,
                status_code=resp.status_code if resp else None,
                duration_ms=resp.elapsed_ms if resp else None,
                detail=f"Wayback Machine snapshot of {snapshot.date}"
                if resp
                else "the archive did not serve its snapshot",
            )
        )
        return (resp, snapshot) if resp is not None else None

    async def _load_response(
        self,
        url: str,
        source: str,
        resp: HttpResponse,
        trace: FetchTrace,
        robots: RobotsVerdict,
        tdm_wk: tdmrep.TdmSignal | None,
        ai_file: aitxt.AiTxt | None,
        *,
        archived: bool,
    ) -> Document:
        o = self.options
        host = urlsplit(url).netloc.lower()
        if origin_of(resp.url) != origin_of(url):  # redirected to another site
            robots, tdm_wk, ai_file = await self._check_origin(resp.url, trace)

        ctype = resp.content_type
        is_pdf = ctype == "application/pdf" or (
            ctype in ("application/octet-stream", "") and resp.content[:5] == b"%PDF-"
        )
        if is_pdf:
            ctype = "application/pdf"
        tdm_signals = [s for s in (tdm_wk, tdmrep.from_headers(resp.headers)) if s]
        ai_txt = ai_file.verdict(resp.url, ctype, o.robots_token) if ai_file else None
        if is_pdf:
            return self._pdf_document(
                resp.content,
                source=source,
                url=resp.url,
                trace=trace,
                robots=robots,
                tdm_signals=tdm_signals,
                ai_txt=ai_txt,
                noai=detect_noai(resp.headers, None),
                status_code=resp.status_code,
                truncated=resp.truncated,
            )
        if ctype.startswith("image/"):
            return self._image_document(
                resp.content,
                source=source,
                url=resp.url,
                trace=trace,
                robots=robots,
                ctype=ctype,
                tdm_signals=tdm_signals,
                ai_txt=ai_txt,
                noai=detect_noai(resp.headers, None),
                status_code=resp.status_code,
            )
        text = resp.text()

        if ctype in _TEXT_TYPES or (ctype not in _HTML_TYPES and ctype.startswith("text/")):
            extraction = Extraction(_text_blocks(text, "markdown" in ctype), "http")
            trace.final_url, trace.final_rung = resp.url, "http"
            return self._build(
                source=source,
                url=resp.url,
                extraction=extraction,
                metadata=Metadata(content_type=ctype, status_code=resp.status_code),
                trace=trace,
                raw_size=len(resp.content),
                robots=robots,
                tdm_signals=tdm_signals,
                ai_txt=ai_txt,
                noai=detect_noai(resp.headers, None),
                license_info=None,
                truncated=resp.truncated,
            )
        if ctype not in _HTML_TYPES:
            raise UnsupportedSourceError(f"Unsupported content type {ctype!r} at {resp.url}.")

        root = parse_html(text)
        # Rung 1 (visible HTML) and rung 2 (embedded data)
        extraction, js_suspect = self._html_extraction(root, resp.url, resp.url, "http", trace)

        # Rung 3: browser
        final_root = root
        want_browser = not archived and (
            o.browser == "always"
            or (o.browser == "auto" and router.is_poor(extraction) and js_suspect)
        )
        if want_browser:
            await self._limiter.wait(host, robots.crawl_delay)
            try:
                page = await render_page(resp.url, user_agent=o.user_agent, timeout=o.timeout)
            except BrowserUnavailable as exc:
                trace.steps.append(
                    FetchStep(rung="browser", url=resp.url, ok=False, detail=str(exc))
                )
            except Exception as exc:  # Playwright navigation errors, timeouts, ...
                trace.steps.append(
                    FetchStep(
                        rung="browser",
                        url=resp.url,
                        ok=False,
                        detail=f"render failed: {type(exc).__name__}: {exc}",
                    )
                )
            else:
                r_root = parse_html(page.html)
                rendered = extract_html(
                    r_root,
                    page.url,
                    method="browser",
                    include_comments=o.include_comments,
                    include_references=o.include_references,
                    full_page=not o.only_main_content,
                )
                use = o.browser == "always" or router.better(rendered, extraction)
                trace.steps.append(
                    FetchStep(
                        rung="browser",
                        url=page.url,
                        ok=use,
                        status_code=page.status_code,
                        detail=f"{rendered.word_count} words after rendering",
                    )
                )
                if use:
                    extraction, final_root = rendered, r_root
                    js_suspect = False

        trace.final_url, trace.final_rung = resp.url, extraction.method
        extraction, product, recipe = finish_html(extraction, final_root)
        json_ld = iter_json_ld(final_root)
        metadata = extract_metadata(
            final_root,
            url=resp.url,
            status_code=resp.status_code,
            content_type=ctype or None,
            json_ld=json_ld,
        )
        metadata.product = product
        metadata.recipe = recipe
        html_tdm = tdmrep.from_html(final_root)
        if html_tdm:
            tdm_signals.append(html_tdm)
        return self._build(
            source=source,
            url=resp.url,
            extraction=extraction,
            metadata=metadata,
            trace=trace,
            raw_size=len(resp.content),
            robots=robots,
            tdm_signals=tdm_signals,
            ai_txt=ai_txt,
            noai=detect_noai(resp.headers, final_root),
            license_info=detect_license(final_root, json_ld, resp.url),
            truncated=resp.truncated,
            js_suspect=js_suspect,
            check_root=final_root,
            links=page_links(final_root, resp.url),
        )

    def _pdf_document(
        self,
        data: bytes,
        *,
        source: str,
        url: str,
        trace: FetchTrace,
        robots: RobotsVerdict | None,
        tdm_signals: list[tdmrep.TdmSignal] | None = None,
        ai_txt: aitxt.AiTxtVerdict | None = None,
        noai: list[str] | None = None,
        status_code: int | None = None,
        truncated: bool = False,
        local: bool = False,
    ) -> Document:
        from gleanly.pdf.native import pdf_date, read_pdf

        if truncated:
            raise UnsupportedSourceError(
                f"The PDF at {url} is larger than max_bytes ({self.options.max_bytes}); "
                "raise max_bytes to read it."
            )
        ocr, ocr_problem = self._ocr_function()
        pdf = read_pdf(data, ocr=ocr, check_pages=self.options.pdf_check_pages)
        with_text = pdf.page_count - len(pdf.empty_pages)
        trace.steps.append(
            FetchStep(
                rung="pdf",
                url=url,
                ok=with_text > 0 or bool(pdf.ocr_pages),
                detail=f"{pdf.page_count} pages, {with_text} with a text layer",
            )
        )
        if pdf.empty_pages:
            trace.steps.append(
                FetchStep(
                    rung="ocr",
                    url=url,
                    ok=bool(pdf.ocr_pages),
                    detail=(
                        f"OCR'd {len(pdf.ocr_pages)} scanned page(s)"
                        + (f"; {'; '.join(pdf.ocr_steps[:6])}" if pdf.ocr_steps else "")
                        if pdf.ocr_pages
                        else ocr_problem or "OCR found no text"
                    ),
                )
            )
        if pdf.checks:
            trace.steps.append(
                FetchStep(
                    rung="text-check",
                    url=url,
                    ok=not any(c.used_ocr for c in pdf.checks),
                    detail="; ".join(
                        f"page {c.page} ({c.reason}): agreement with OCR {c.agreement:.2f}"
                        + (", used OCR" if c.used_ocr else "")
                        for c in pdf.checks
                    ),
                )
            )
        trace.final_url, trace.final_rung = url, "pdf"
        info = pdf.info
        first_heading = next(
            (b.text.lstrip("#").strip() for b in pdf.extraction.blocks if b.type == "heading"),
            None,
        )
        metadata = Metadata(
            title=info.get("Title") or first_heading,
            author=info.get("Author"),
            description=info.get("Subject"),
            published_at=pdf_date(info.get("CreationDate")),
            modified_at=pdf_date(info.get("ModDate")),
            content_type="application/pdf",
            status_code=status_code,
        )
        notes: list[str] = []
        unread = [p for p in pdf.empty_pages if p not in pdf.ocr_pages]
        if unread:
            pages = ", ".join(str(p) for p in unread[:10])
            more = "..." if len(unread) > 10 else ""
            why = f" OCR was not available: {ocr_problem}" if ocr_problem else ""
            notes.append(
                f"{len(unread)} of {pdf.page_count} pages have no readable text "
                f"(pages {pages}{more}); they are probably scanned.{why}"
            )
        if pdf.ocr_pages:
            notes.append(
                f"{len(pdf.ocr_pages)} scanned page(s) were read with OCR; their blocks have "
                "provenance kind 'image'."
            )
        for c in pdf.checks:
            if c.used_ocr:
                notes.append(
                    f"Page {c.page}: the PDF's text layer does not match what the page shows "
                    f"(agreement with OCR {c.agreement:.2f}); the OCR text was used instead."
                )
        readable = pdf.page_count - len(unread)
        agreement, support, coverage = pdf.layer_check()
        return self._build(
            source=source,
            url=url,
            extraction=pdf.extraction,
            metadata=metadata,
            trace=trace,
            raw_size=len(data),
            robots=robots,
            tdm_signals=tdm_signals or [],
            ai_txt=ai_txt,
            noai=noai or [],
            license_info=None,
            local=local,
            extra_warnings=notes,
            score_factor=readable / pdf.page_count if pdf.page_count else 0.0,
            ocr_confidence=pdf.ocr_confidence,
            confidence_override=(agreement, support, coverage) if agreement is not None else None,
        )

    def _ocr_function(self) -> tuple[Any, str | None]:
        """(page OCR callable, None) or (None, why OCR cannot run)."""
        o = self.options
        if o.ocr == "never":
            return None, "ocr='never'"
        from gleanly.ocr import glyph

        if o.ocr_engine == "glyphly" or (o.ocr_engine == "auto" and glyph.available()):
            if not glyph.available():
                return (
                    None,
                    "ocr_engine='glyphly' but glyphly is not installed: pip install glyphly",
                )

            def run_glyphly(image: Any, scale: float) -> Any:
                return glyph.ocr_image(image, scale=scale, lang=o.ocr_lang)

            return run_glyphly, None
        try:
            import PIL  # noqa: F401

            from gleanly.ocr.engine import ocr_image
            from gleanly.ocr.tesseract import find_tesseract

            find_tesseract(o.tesseract_cmd)
        except ImportError:
            return None, "install the [ocr] extra: pip install 'gleanly[ocr]'"
        except UnsupportedSourceError as exc:
            return None, str(exc)

        def run(image: Any, scale: float) -> Any:
            return ocr_image(image, lang=o.ocr_lang, cmd=o.tesseract_cmd, scale=scale)

        return run, None

    def _image_document(
        self,
        data: bytes,
        *,
        source: str,
        url: str,
        trace: FetchTrace,
        robots: RobotsVerdict | None,
        ctype: str,
        tdm_signals: list[tdmrep.TdmSignal] | None = None,
        ai_txt: aitxt.AiTxtVerdict | None = None,
        noai: list[str] | None = None,
        status_code: int | None = None,
        local: bool = False,
    ) -> Document:
        ocr, problem = self._ocr_function()
        if ocr is None:
            raise UnsupportedSourceError(f"Reading text from images needs OCR: {problem}")
        import io

        from PIL import Image, ImageSequence, UnidentifiedImageError

        from gleanly.pdf.layout import PageText, layout
        from gleanly.pdf.native import OcrConfidence

        try:
            img = Image.open(io.BytesIO(data))
            frames = [f.copy() for f in ImageSequence.Iterator(img)]  # multi-page TIFF
        except (UnidentifiedImageError, OSError) as exc:
            raise UnsupportedSourceError(f"Could not open the image: {exc}") from exc
        pages: list[PageText] = []
        steps: list[str] = []
        for n, frame in enumerate(frames, start=1):
            result = ocr(frame, 1.0)
            pages.append(PageText(n, result.width, result.height, result.words, kind="image"))
            steps += result.steps
        words = [w for p in pages for w in p.words]
        trace.steps.append(
            FetchStep(
                rung="ocr",
                url=url,
                ok=bool(words),
                detail=f"{len(frames)} image page(s), {len(words)} words; " + "; ".join(steps[:4]),
            )
        )
        trace.final_url, trace.final_rung = url, "ocr"
        extraction = Extraction(layout(pages, kind="image"), "ocr")
        first_heading = next(
            (b.text.lstrip("#").strip() for b in extraction.blocks if b.type == "heading"), None
        )
        metadata = Metadata(title=first_heading, content_type=ctype, status_code=status_code)
        return self._build(
            source=source,
            url=url,
            extraction=extraction,
            metadata=metadata,
            trace=trace,
            raw_size=len(data),
            robots=robots,
            tdm_signals=tdm_signals or [],
            ai_txt=ai_txt,
            noai=noai or [],
            license_info=None,
            local=local,
            ocr_confidence=OcrConfidence.of(words),
        )

    def _html_extraction(
        self, root: HtmlElement, url: str, base: str | None, method: str, trace: FetchTrace
    ) -> tuple[Extraction, bool]:
        """Visible HTML, then embedded data; returns (extraction, looks JS-rendered).

        Text the publisher declares as the article (JSON-LD ``articleBody``) is trusted.
        Strings found in framework state are a fallback: when the visible page, read by
        the block classifier, gives at least as much text, the visible page wins.
        """
        o = self.options
        if not o.only_main_content:
            whole = extract_html(root, base, method=method, full_page=True)
            return whole, router.looks_js_rendered(root, whole)
        first = extract_html(
            root,
            base,
            method=method,
            include_comments=o.include_comments,
            include_references=o.include_references,
        )
        js_suspect = router.looks_js_rendered(root, first)
        extraction = self._try_embedded(root, url, first, trace, js_suspect)
        rescued = rescue(first, root)
        if rescued is not None and (
            extraction is first
            or (extraction.extractor == "state" and rescued.word_count >= extraction.word_count)
        ):
            if extraction is not first:
                trace.steps.append(
                    FetchStep(
                        rung="embedded",
                        url=url,
                        ok=False,
                        detail=(
                            f"visible page preferred ({rescued.word_count} words) over "
                            f"framework data ({extraction.word_count} words)"
                        ),
                    )
                )
                trace.final_rung = method
            extraction = rescued
        if o.include_comments and extraction.method == "embedded":
            extraction = with_comments(extraction, root)
        return with_tables(extraction, root, base), js_suspect

    @staticmethod
    def _try_embedded(
        root: HtmlElement,
        url: str,
        extraction: Extraction,
        trace: FetchTrace,
        js_suspect: bool,
    ) -> Extraction:
        """Rung 2: prefer data embedded in the page when the visible text is poor."""
        if not (router.is_poor(extraction) or js_suspect):
            return extraction
        base = url if url.startswith(("http://", "https://")) else None
        embedded = extract_embedded(root, base)
        use = router.better(embedded, extraction)
        trace.steps.append(
            FetchStep(
                rung="embedded",
                url=url,
                ok=use,
                detail=(
                    f"{embedded.word_count} words from embedded data"
                    if embedded
                    else "no JSON-LD article body or framework state found"
                ),
            )
        )
        if use and embedded is not None:
            trace.final_rung = "embedded"
            return embedded
        return extraction

    @staticmethod
    def _fail(trace: FetchTrace, url: str, reason: str) -> FetchError:
        trace.steps.append(FetchStep(rung="http", url=url, ok=False, detail=reason))
        trace.failure_reason = reason
        return FetchError(reason, url=url, trace=trace)

    def _build(
        self,
        *,
        source: str,
        url: str,
        extraction: Extraction,
        metadata: Metadata,
        trace: FetchTrace,
        raw_size: int,
        robots: RobotsVerdict | None,
        tdm_signals: list[tdmrep.TdmSignal],
        noai: list[str],
        ai_txt: aitxt.AiTxtVerdict | None = None,
        license_info: Any,
        check_root: HtmlElement | None = None,
        local: bool = False,
        truncated: bool = False,
        js_suspect: bool = False,
        extra_warnings: list[str] | None = None,
        score_factor: float = 1.0,
        ocr_confidence: float | None = None,
        confidence_override: tuple[float, float | None, float | None] | None = None,
        links: list[str] | None = None,
    ) -> Document:
        check = cross_check(extraction, check_root)
        if confidence_override is not None:  # e.g. PDF text layer checked against OCR
            check.confidence, check.support, check.coverage = confidence_override
        for raw, support in zip(extraction.blocks, check.block_support, strict=True):
            raw.support = support
        markdown, blocks = assemble(extraction.blocks, url)
        plain = " ".join(markdown_to_plain(b.text) for b in extraction.blocks)
        compliance = assess(
            robots=robots,
            respect_robots=self.options.respect_robots,
            tdm_signals=tdm_signals,
            ai_txt=ai_txt,
            noai_evidence=noai,
            license_info=license_info,
            pii_types=detect_pii(plain),
            local=local,
        )
        quality = compute_quality(
            extraction,
            raw_size=raw_size,
            status_code=metadata.status_code,
            language=metadata.language,
            truncated=truncated,
            js_suspect=js_suspect,
            extraction_confidence=check.confidence,
            extraction_support=check.support,
            extraction_coverage=check.coverage,
            extra_warnings=extra_warnings,
            score_factor=score_factor,
            ocr_confidence=ocr_confidence,
        )
        return Document(
            source=source,
            url=url,
            markdown=markdown,
            blocks=blocks,
            metadata=metadata,
            quality=quality,
            compliance=compliance,
            fetch_trace=trace,
            links=links or [],
        )
