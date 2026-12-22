"""Firecrawl-compatible endpoints, so tools that already speak Firecrawl's public API
(n8n, Dify, Flowise, Langflow, LangChain, the Firecrawl SDKs) work against a local
gleanly: start ``gleanly serve --firecrawl`` and set their API URL to
``http://127.0.0.1:8787``. The paths are at the root of the server because Firecrawl's
clients always call them there (a path in the API URL is dropped).

Written from Firecrawl's public API reference only (request and response formats); no
Firecrawl code is used. Both API versions are served: ``/v1/...`` and ``/v2/...`` for
scrape, crawl (start, status, cancel), map and search.

What is supported: the ``markdown`` and ``links`` formats, ``onlyMainContent``, crawl
scope (``includePaths``/``excludePaths`` as path regexes, ``crawlEntireDomain``,
``allowSubdomains``, ``sitemap``, depth, ``limit``), map ``search`` and
``includeSubdomains``, search ``limit`` and ``scrapeOptions.formats``. Every answer also
carries a ``gleanly`` object (quality score, AI-use verdict and its evidence), which
Firecrawl clients ignore.

What is refused with a clear 400 instead of being silently ignored: formats gleanly does
not produce (html, rawHtml, screenshot, json, ...), page actions, include/exclude tags,
custom headers, webhooks, prompts, external links, and anything that would skip
robots.txt. Options about Firecrawl's hosted fetching (proxy, mobile, waitFor, location,
cache age, ad blocking) are accepted and ignored: gleanly fetches honestly from this
machine and never uses proxies.
"""

# No `from __future__ import annotations`: FastAPI reads these hints at runtime.
import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import Body  # this module is only imported with the server extra installed

from gleanly.config import LoadOptions
from gleanly.errors import AcquisitionError, RobotsDisallowed
from gleanly.models import CrawlResult, Document
from gleanly.serving import (
    MAX_CRAWL_PAGES,
    MAX_MAP_URLS,
    MAX_SEARCH_RESULTS,
    SourceRefused,
    check_source,
)

Version = Literal["v1", "v2"]
JsonBody = Annotated[dict[str, Any], Body()]
SUPPORTED_FORMATS = {"markdown", "links"}
JOB_TTL_S = 3600.0
MAX_RUNNING = 4

# request fields that would change the answer in ways gleanly cannot honour
_REFUSED = {
    "actions": "page actions (click, type, scroll) need Firecrawl's hosted browser",
    "jsonOptions": "LLM extraction (json format) is not part of gleanly",
    "includeTags": "includeTags is not supported; gleanly picks the main content itself",
    "excludeTags": "excludeTags is not supported; gleanly picks the main content itself",
    "headers": "custom request headers are not sent",
    "webhook": "webhooks are not supported; poll the crawl status instead",
    "prompt": "prompt-generated crawl options are not supported",
    "allowExternalLinks": "crawls stay on the start site",
    "regexOnFullURL": "includePaths/excludePaths match the URL path (and query) only",
    "ignoreRobotsTxt": "gleanly always respects robots.txt",
    "changeTrackingOptions": "change tracking is not supported",
}


class FirecrawlError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _refuse(field: str, why: str) -> FirecrawlError:
    return FirecrawlError(400, "UNSUPPORTED_BY_GLEANLY", f"{field}: {why}.")


def _check_refused(body: dict[str, Any], where: str = "") -> None:
    for field, why in _REFUSED.items():
        if body.get(field):
            raise _refuse(where + field, why)


def formats_of(body: dict[str, Any], default: list[str]) -> set[str]:
    """The requested format names; refuses any gleanly does not produce."""
    raw = body.get("formats")
    if raw is None:
        raw = default
    names: set[str] = set()
    for f in raw:
        name = f.get("type") if isinstance(f, dict) else f
        if not isinstance(name, str):
            raise FirecrawlError(400, "BAD_REQUEST", f"formats: cannot read {f!r}.")
        if name not in SUPPORTED_FORMATS:
            raise _refuse(
                "formats",
                f"{name!r} is not produced by gleanly (supported: markdown, links)",
            )
        names.add(name)
    return names


def _error_of(exc: Exception) -> FirecrawlError:
    if isinstance(exc, SourceRefused):
        return FirecrawlError(400, "BAD_REQUEST", str(exc))
    if isinstance(exc, RobotsDisallowed):
        return FirecrawlError(403, "ROBOTS_DISALLOWED", str(exc))
    return FirecrawlError(422, "SCRAPE_FAILED", f"{type(exc).__name__}: {exc}")


def _gleanly_extras(doc: Document) -> dict[str, Any]:
    return {
        "quality": doc.quality.score,
        "warnings": doc.quality.warnings,
        "aiUse": doc.compliance.ai_use,
        "compliance": doc.compliance.model_dump(mode="json", exclude_none=True),
        "fetchedBy": doc.fetch_trace.final_rung,
    }


def page_json(doc: Document, formats: set[str]) -> dict[str, Any]:
    """One page in Firecrawl's document shape (plus a ``gleanly`` object)."""
    m = doc.metadata
    meta: dict[str, Any] = {
        "title": m.title or "",
        "description": m.description or "",
        "language": m.language,
        "sourceURL": doc.source,
        "url": doc.url or doc.source,
        "statusCode": m.status_code or 200,
    }
    if m.content_type:
        meta["contentType"] = m.content_type
    if m.canonical_url:
        meta["canonicalUrl"] = m.canonical_url
    if m.author:
        meta["author"] = m.author
    out: dict[str, Any] = {"metadata": meta}
    if "markdown" in formats:
        out["markdown"] = doc.markdown
    if "links" in formats:
        out["links"] = list(doc.links)
    out["gleanly"] = _gleanly_extras(doc)
    return out


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "Z")


class FirecrawlJob:
    """A crawl in Firecrawl's job shape; lives in the server's shared job table."""

    def __init__(self, url: str, version: Version, formats: set[str], limit: int) -> None:
        self.id = str(uuid.uuid4())
        self.url = url
        self.version = version
        self.formats = formats
        self.limit = limit
        self.status: Literal["scraping", "completed", "failed", "cancelled"] = "scraping"
        self.created = time.time()
        self.finished: float | None = None
        self.result = CrawlResult(url=url)
        self.error: str | None = None
        self.warnings: list[str] = []
        self.task: asyncio.Task[None] | None = None

    def view(self) -> dict[str, Any]:
        done = len(self.result.documents)
        if self.status == "scraping":
            total = max(done, min(self.result.discovered, self.limit))
        else:
            total = done
        out: dict[str, Any] = {
            "success": self.status != "failed",
            "status": self.status,
            "total": total,
            "completed": done,
            "creditsUsed": 0,
            "expiresAt": _iso((self.finished or time.time()) + JOB_TTL_S),
            "next": None,
            "data": [page_json(d, self.formats) for d in self.result.documents],
        }
        if self.version == "v2":
            out["createdAt"] = _iso(self.created)
            if self.finished is not None:
                out["completedAt"] = _iso(self.finished)
                out["duration"] = round(self.finished - self.created, 3)
        warnings = self.warnings + self.result.warnings
        if self.result.failed:
            warnings.append(f"{len(self.result.failed)} pages could not be loaded")
        if self.result.skipped_by_robots:
            warnings.append(f"{self.result.skipped_by_robots} pages skipped: robots.txt")
        if warnings:
            out["warning"] = "; ".join(warnings)
        if self.error:
            out["error"] = self.error
        out["gleanly"] = {
            "failed": [f.model_dump(mode="json") for f in self.result.failed],
            "skippedByRobots": self.result.skipped_by_robots,
            "discovered": self.result.discovered,
        }
        return out


def add_firecrawl_routes(app: Any, *, options: LoadOptions, auth: list[Any], jobs: Any) -> None:
    """Mount Firecrawl's ``/v1/...`` and ``/v2/...`` endpoints on the gleanly app."""
    from fastapi import APIRouter, Request
    from fastapi.responses import JSONResponse

    from gleanly import aiter_crawl, aload, amap, asearch

    opts = options
    router = APIRouter(tags=["Firecrawl-compatible"], dependencies=auth)

    @app.exception_handler(FirecrawlError)
    async def _fc_error(_: Request, err: FirecrawlError) -> JSONResponse:
        body = {"success": False, "code": err.code, "error": err.message}
        return JSONResponse(body, status_code=err.status)

    async def _scrape(version: Version, body: dict[str, Any]) -> dict[str, Any]:
        url = body.get("url")
        if not isinstance(url, str):
            raise FirecrawlError(400, "BAD_REQUEST", "url is required.")
        _check_refused(body)
        formats = formats_of(body, ["markdown"])
        try:
            check_source(url, ())
            doc = await aload(url, opts, only_main_content=bool(body.get("onlyMainContent", True)))
        except (AcquisitionError, SourceRefused) as exc:
            raise _error_of(exc) from exc
        return {"success": True, "data": page_json(doc, formats)}

    async def _crawl_start(version: Version, body: dict[str, Any], base: str) -> dict[str, Any]:
        url = body.get("url")
        if not isinstance(url, str):
            raise FirecrawlError(400, "BAD_REQUEST", "url is required.")
        _check_refused(body)
        scrape = body.get("scrapeOptions") or {}
        _check_refused(scrape, "scrapeOptions.")
        formats = formats_of(scrape, ["markdown"])
        try:
            check_source(url, ())
        except SourceRefused as exc:
            raise _error_of(exc) from exc
        asked = int(body.get("limit") or 10_000)
        limit = max(1, min(asked, MAX_CRAWL_PAGES))
        if version == "v1":
            depth = body.get("maxDepth", body.get("maxDiscoveryDepth", 10))
            sitemap = "skip" if body.get("ignoreSitemap") else "include"
            entire = bool(body.get("crawlEntireDomain") or body.get("allowBackwardLinks"))
        else:
            depth = body.get("maxDiscoveryDepth", 10)
            sitemap = body.get("sitemap", "include")
            entire = bool(body.get("crawlEntireDomain"))
        if sitemap not in ("include", "skip", "only"):
            raise FirecrawlError(400, "BAD_REQUEST", "sitemap: include, skip or only.")
        if jobs.running() >= MAX_RUNNING:
            raise FirecrawlError(
                429, "TOO_MANY_CRAWLS", f"At most {MAX_RUNNING} crawls run at once."
            )
        job = FirecrawlJob(url, version, formats, limit)
        if asked > limit:
            job.warnings.append(f"limit {asked} lowered to {limit} (gleanly's crawl cap)")
        jobs.add(job)

        async def run() -> None:
            try:
                async for _ in aiter_crawl(
                    url,
                    opts,
                    limit=limit,
                    max_depth=max(0, min(int(depth), 10)),
                    include=body.get("includePaths") or None,
                    exclude=body.get("excludePaths") or None,
                    entire_site=entire,
                    include_subdomains=bool(body.get("allowSubdomains")),
                    sitemap=sitemap,
                    result=job.result,
                    only_main_content=bool(scrape.get("onlyMainContent", True)),
                ):
                    pass
                if job.status == "scraping":
                    job.status = "completed"
            except asyncio.CancelledError:
                job.status = "cancelled"
                raise
            except Exception as exc:  # reported in the status, never lost
                if job.status == "scraping":
                    job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
            finally:
                job.finished = job.finished or time.time()

        job.task = asyncio.create_task(run())
        return {"success": True, "id": job.id, "url": f"{base}{version}/crawl/{job.id}"}

    def _job(job_id: str) -> FirecrawlJob:
        job = jobs.get(job_id)
        if not isinstance(job, FirecrawlJob):
            raise FirecrawlError(404, "NOT_FOUND", "No such crawl job (kept for an hour).")
        return job

    async def _map(version: Version, body: dict[str, Any]) -> dict[str, Any]:
        url = body.get("url")
        if not isinstance(url, str):
            raise FirecrawlError(400, "BAD_REQUEST", "url is required.")
        if version == "v1":
            sitemap = "only" if body.get("sitemapOnly") else "include"
        else:
            sitemap = body.get("sitemap", "include")
        try:
            check_source(url, ())
            res = await amap(
                url,
                opts,
                limit=max(1, min(int(body.get("limit") or 5000), MAX_MAP_URLS)),
                search=body.get("search") or None,
                include_subdomains=bool(body.get("includeSubdomains", True)),
                sitemap=sitemap,
            )
        except (AcquisitionError, SourceRefused) as exc:
            raise _error_of(exc) from exc
        links: list[Any] = list(res.urls) if version == "v1" else [{"url": u} for u in res.urls]
        out: dict[str, Any] = {"success": True, "links": links}
        if res.warnings:
            out["warning"] = "; ".join(res.warnings)
        return out

    async def _search(version: Version, body: dict[str, Any]) -> dict[str, Any]:
        query = body.get("query")
        if not isinstance(query, str) or not query.strip():
            raise FirecrawlError(400, "BAD_REQUEST", "query is required.")
        sources = body.get("sources")
        if sources is not None:
            kinds = {s.get("type") if isinstance(s, dict) else s for s in sources}
            if "web" not in kinds:
                raise _refuse("sources", "only web results are available")
        scrape = body.get("scrapeOptions") or {}
        _check_refused(scrape, "scrapeOptions.")
        formats = formats_of(scrape, [])
        asked = int(body.get("limit") or (5 if version == "v1" else 10))
        try:
            res = await asearch(
                query, max_results=max(1, min(asked, MAX_SEARCH_RESULTS)), options=opts
            )
        except (AcquisitionError, ValueError) as exc:
            raise FirecrawlError(400, "BAD_REQUEST", str(exc)) from exc
        items = []
        for r in res.results:
            item: dict[str, Any] = {
                "url": r.hit.url,
                "title": r.hit.title,
                "description": r.hit.snippet,
            }
            if r.document is not None:
                page = page_json(r.document, formats)
                item.update({k: v for k, v in page.items() if k != "metadata"})
                item["metadata"] = page["metadata"]
            else:
                item["metadata"] = {"sourceURL": r.hit.url, "url": r.hit.url, "error": r.error}
            items.append(item)
        warnings = list(res.warnings)
        if asked > MAX_SEARCH_RESULTS:
            warnings.append(f"limit {asked} lowered to {MAX_SEARCH_RESULTS}")
        out: dict[str, Any] = {
            "success": True,
            "data": items if version == "v1" else {"web": items},
        }
        if warnings:
            out["warning"] = "; ".join(warnings)
        return out

    for version in ("v1", "v2"):

        def routes(v: Version) -> None:
            @router.post(f"/{v}/scrape", name=f"firecrawl_{v}_scrape")
            async def scrape(body: JsonBody) -> dict[str, Any]:
                return await _scrape(v, body)

            @router.post(f"/{v}/crawl", name=f"firecrawl_{v}_crawl")
            async def crawl(request: Request, body: JsonBody) -> dict[str, Any]:
                return await _crawl_start(v, body, str(request.base_url))

            @router.get(f"/{v}/crawl/{{job_id}}", name=f"firecrawl_{v}_crawl_status")
            async def crawl_status(job_id: str) -> dict[str, Any]:
                return _job(job_id).view()

            @router.delete(f"/{v}/crawl/{{job_id}}", name=f"firecrawl_{v}_crawl_cancel")
            async def crawl_cancel(job_id: str) -> dict[str, Any]:
                job = _job(job_id)
                if job.finished is None:
                    job.status = "cancelled"
                    job.finished = time.time()
                    if job.task is not None:
                        job.task.cancel()
                return {"success": True, "status": "cancelled"}

            @router.post(f"/{v}/map", name=f"firecrawl_{v}_map")
            async def map_(body: JsonBody) -> dict[str, Any]:
                return await _map(v, body)

            @router.post(f"/{v}/search", name=f"firecrawl_{v}_search")
            async def search(body: JsonBody) -> dict[str, Any]:
                return await _search(v, body)

        routes(version)  # type: ignore[arg-type]

    app.include_router(router)


__all__ = ["FirecrawlError", "add_firecrawl_routes", "formats_of", "page_json"]
