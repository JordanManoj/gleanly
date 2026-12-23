"""gleanly as a small local HTTP API, for workflow tools and other languages.

    pip install "gleanly[server]"
    gleanly serve                          # http://127.0.0.1:8787, docs at /docs
    gleanly serve --allow-dir ~/papers     # also lets callers read files in ~/papers

Endpoints (JSON in, JSON out): ``POST /v1/load``, ``POST /v1/load-file`` (a file's bytes
in the body: PDFs, scans, HTML), ``POST /v1/map``, ``POST /v1/search``, ``POST /v1/crawl``
(starts a job; ``GET /v1/crawl/{id}`` for its status and pages), and
``GET /health``. Tavily-compatible search and extract are served at ``/tavily/search``
and ``/tavily/extract`` (see :mod:`gleanly.compat.tavily`). The interactive API
description is at ``/docs`` (OpenAPI at ``/openapi.json``).

Safety is the same as the MCP server's: robots.txt is always respected, only http(s) URLs
are fetched, local files only inside ``--allow-dir`` folders, answers are size-capped and
crawls are capped in pages and in how many run at once. The server listens on 127.0.0.1
by default. To serve other machines, set ``GLEANLY_API_KEY``: every request must then
send it as ``Authorization: Bearer <key>`` (or ``X-API-Key``); the server refuses to
listen beyond this machine without one.
"""

# No `from __future__ import annotations`: FastAPI reads these hints at runtime.
import asyncio
import hmac
import ipaddress
import os
import re
import tempfile
import time
import uuid
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from gleanly.__about__ import __version__
from gleanly.config import LoadOptions
from gleanly.errors import AcquisitionError, RobotsDisallowed
from gleanly.serving import (
    MAX_CRAWL_PAGES,
    MAX_MAP_URLS,
    MAX_SEARCH_RESULTS,
    SourceRefused,
    _cap,
    check_source,
    document_json,
)

API_KEY_ENV = "GLEANLY_API_KEY"
DEFAULT_PORT = 8787
MAX_RUNNING_CRAWLS = 4
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # POST /v1/load-file
MAX_KEPT_JOBS = 100  # finished crawl jobs kept for GET, oldest dropped first
JOB_TTL_S = 3600.0  # finished jobs are forgotten after an hour


# ---------------------------------------------------------------- request bodies


class LoadRequest(BaseModel):
    source: str = Field(description="An http(s) URL, or a file inside an allowed folder.")
    full_page: bool = Field(False, description="Keep menus, sidebars and footers too.")
    include_blocks: bool = Field(False, description="Add every block with its source location.")
    include_comments: bool = Field(False, description="Append reader comments.")
    include_references: bool = Field(False, description="Keep footnote lists.")
    max_chars: int = Field(40_000, description="Cap on the Markdown returned (200-200,000).")


class MapRequest(BaseModel):
    url: str
    search: str | None = Field(None, description="Keep only URLs containing this text.")
    limit: int = Field(200, description="At most this many URLs (1-5,000).")


class SearchRequest(BaseModel):
    query: str
    max_results: int = Field(5, description="1-20 results, each loaded and scored.")
    backends: list[str] | None = Field(
        None, description="wikipedia, brave, searxng (default: every backend configured)."
    )
    exclude_disallowed: bool = Field(
        False, description="Drop results whose AI-use verdict is 'disallowed'."
    )
    max_chars_per_result: int = 4_000


class CrawlRequest(BaseModel):
    url: str
    limit: int = Field(10, description="At most this many pages (1-100).")
    max_depth: int = Field(2, description="Link depth from the start URL (0-10).")
    include: list[str] | None = Field(None, description="Path regexes to keep.")
    exclude: list[str] | None = Field(None, description="Path regexes to skip.")
    entire_site: bool = Field(False, description="Leave the start URL's path.")
    max_chars_per_page: int = 6_000


# ---------------------------------------------------------------- crawl jobs


@dataclass
class _Job:
    id: str
    url: str
    status: Literal["running", "completed", "failed"] = "running"
    created: float = field(default_factory=time.time)
    finished: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    task: asyncio.Task[None] | None = None

    def view(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "url": self.url, "status": self.status}
        if self.result is not None:
            out.update(self.result)
        if self.error is not None:
            out["error"] = self.error
        return out


class _Jobs:
    def __init__(self) -> None:
        self._jobs: OrderedDict[str, _Job] = OrderedDict()

    def running(self) -> int:
        return sum(1 for j in self._jobs.values() if j.finished is None)

    def add(self, job: Any) -> None:
        self._prune()
        self._jobs[job.id] = job

    def get(self, job_id: str) -> Any:
        self._prune()
        return self._jobs.get(job_id)

    def _prune(self) -> None:
        # holds gleanly's own jobs and Firecrawl-style ones (gleanly.compat.firecrawl):
        # anything with ``id`` and ``finished`` (None while running)
        now = time.time()
        for jid in [
            j.id
            for j in self._jobs.values()
            if j.finished is not None and now - j.finished > JOB_TTL_S
        ]:
            del self._jobs[jid]
        done = [j.id for j in self._jobs.values() if j.finished is not None]
        for jid in done[: max(0, len(done) - MAX_KEPT_JOBS)]:
            del self._jobs[jid]


# ---------------------------------------------------------------- helpers


def is_loopback(host: str) -> bool:
    """True when ``host`` only accepts connections from this machine."""
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


class ApiError(Exception):
    """An error answer: HTTP status + ``{"error": name, "detail": text}``."""

    def __init__(self, status: int, error: str, detail: str) -> None:
        super().__init__(detail)
        self.status, self.error, self.detail = status, error, detail

    @classmethod
    def of(cls, exc: Exception) -> "ApiError":
        if isinstance(exc, (SourceRefused, ValueError)):
            status = 400
        elif isinstance(exc, RobotsDisallowed):
            status = 403
        else:
            status = 422  # the source could not be turned into a document; detail says why
        return cls(status, type(exc).__name__, str(exc))


_UNSAFE_NAME = re.compile(r"[^\w.\- ]+")


def _upload_name(filename: str) -> str:
    """A safe file name for an upload; refuses types gleanly does not read."""
    from gleanly.client import _FILE_SUFFIXES

    name = _UNSAFE_NAME.sub("_", Path(filename.replace("\\", "/")).name).strip(" .")
    suffix = Path(name).suffix.lower()
    if not name or suffix not in _FILE_SUFFIXES:
        kinds = ", ".join(sorted(_FILE_SUFFIXES))
        raise ApiError(400, "UnsupportedFile", f"filename must end in one of: {kinds}.")
    return name[-120:]


def build_app(
    allow_dirs: Sequence[str | Path] = (),
    options: LoadOptions | None = None,
    api_key: str | None = None,
    firecrawl: bool = False,
):
    """Create the FastAPI app. Needs the ``server`` extra.

    With ``firecrawl=True`` the app answers in Firecrawl's API format at ``/v1/...`` and
    ``/v2/...`` (see :mod:`gleanly.compat.firecrawl`) in place of gleanly's own API: the
    paths overlap, and Firecrawl clients always call them at the root of the server.
    The Tavily-compatible ``/tavily/...`` endpoints are served in both cases."""
    try:
        from fastapi import APIRouter, Depends, FastAPI, Request
        from fastapi.responses import JSONResponse
    except ImportError as exc:  # pragma: no cover - exercised by hand
        raise ImportError(
            'The HTTP server needs the server extra: pip install "gleanly[server]"'
        ) from exc

    from gleanly import acrawl, aload, amap, asearch
    from gleanly import load as load_sync

    dirs = [Path(d).expanduser().resolve() for d in allow_dirs]
    for d in dirs:
        if not d.is_dir():
            raise ValueError(f"--allow-dir {d}: not a folder")
    opts = options or LoadOptions()
    if not opts.respect_robots:
        raise ValueError("The HTTP server always respects robots.txt.")
    key = api_key or None
    jobs = _Jobs()

    app = FastAPI(
        title="gleanly",
        version=__version__,
        description=(
            "Web pages, PDFs and scans to clean Markdown for AI, with a quality score, an "
            "AI-use verdict with its evidence, and provenance. robots.txt is always respected."
        ),
    )

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, err: ApiError) -> JSONResponse:
        return JSONResponse({"error": err.error, "detail": err.detail}, status_code=err.status)

    def key_matches(request: Request) -> bool:
        if key is None:
            return True
        auth = request.headers.get("authorization", "")
        given = (
            auth[7:] if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
        )
        return hmac.compare_digest(given.encode(), key.encode())

    async def check_key(request: Request) -> None:
        if not key_matches(request):
            raise ApiError(
                401, "Unauthorized", "Missing or wrong API key (Authorization: Bearer <key>)."
            )

    auth = [Depends(check_key)]
    own = APIRouter()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @own.post("/v1/load", dependencies=auth)
    async def load(body: LoadRequest) -> dict[str, Any]:
        """One web page, PDF or image as clean Markdown with its quality score, AI-use
        verdict and evidence."""
        try:
            src = check_source(body.source, dirs)
            doc = await aload(
                src,
                opts,
                only_main_content=not body.full_page,
                include_comments=body.include_comments,
                include_references=body.include_references,
            )
        except (AcquisitionError, SourceRefused) as exc:
            raise ApiError.of(exc) from exc
        return document_json(doc, max_chars=body.max_chars, include_blocks=body.include_blocks)

    @own.post("/v1/load-file", dependencies=auth)
    async def load_file(
        request: Request,
        filename: str,
        full_page: bool = False,
        include_blocks: bool = False,
        include_comments: bool = False,
        include_references: bool = False,
        max_chars: int = 40_000,
    ) -> dict[str, Any]:
        """A file sent in the request body (a PDF, a scan or photo, HTML, text) as clean
        Markdown with its quality score and AI-use verdict. ``filename`` (e.g. ``scan.pdf``)
        tells gleanly the type. At most 50 MB; the file is deleted once read."""
        name = _upload_name(filename)
        size = int(request.headers.get("content-length") or 0)
        if size > MAX_UPLOAD_BYTES:
            raise ApiError(413, "TooLarge", f"Files up to {MAX_UPLOAD_BYTES // 2**20} MB.")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_UPLOAD_BYTES:
                raise ApiError(413, "TooLarge", f"Files up to {MAX_UPLOAD_BYTES // 2**20} MB.")
        if not data:
            raise ApiError(400, "EmptyFile", "Send the file's bytes as the request body.")
        with tempfile.TemporaryDirectory(prefix="gleanly-upload-") as tmp:
            path = Path(tmp) / name
            path.write_bytes(bytes(data))
            try:
                # files are read and OCR'd on a worker thread, so the server keeps answering
                doc = await asyncio.to_thread(
                    load_sync,
                    str(path),
                    opts,
                    only_main_content=not full_page,
                    include_comments=include_comments,
                    include_references=include_references,
                )
            except AcquisitionError as exc:
                raise ApiError.of(exc) from exc
        doc = doc.model_copy(update={"source": name, "url": None})
        return document_json(doc, max_chars=max_chars, include_blocks=include_blocks)

    @own.post("/v1/map", dependencies=auth)
    async def map_site(body: MapRequest) -> dict[str, Any]:
        """A site's page URLs (sitemaps + links), without loading their content."""
        try:
            check_source(body.url, ())
            res = await amap(
                body.url, opts, limit=_cap(body.limit, 1, MAX_MAP_URLS), search=body.search
            )
        except (AcquisitionError, SourceRefused) as exc:
            raise ApiError.of(exc) from exc
        return res.model_dump(mode="json", exclude_none=True)

    @own.post("/v1/search", dependencies=auth)
    async def search(body: SearchRequest) -> dict[str, Any]:
        """Web search; every result is loaded and scored."""
        try:
            res = await asearch(
                body.query,
                backends=body.backends,
                max_results=_cap(body.max_results, 1, MAX_SEARCH_RESULTS),
                exclude_disallowed=body.exclude_disallowed,
                options=opts,
            )
        except (AcquisitionError, ValueError) as exc:
            raise ApiError.of(exc) from exc
        results = []
        for r in res.results:
            item: dict[str, Any] = {
                "hit": r.hit.model_dump(mode="json", exclude_none=True),
                "score": r.score,
                "relevance": r.relevance,
            }
            if r.document is not None:
                item["document"] = document_json(r.document, max_chars=body.max_chars_per_result)
            if r.error:
                item["error"] = r.error
            results.append(item)
        return {
            "query": res.query,
            "backends": res.backends,
            "results": results,
            "agreement": None if res.agreement is None else res.agreement.model_dump(mode="json"),
            "warnings": res.warnings,
        }

    async def _run_crawl(job: _Job, body: CrawlRequest) -> None:
        try:
            res = await acrawl(
                body.url,
                opts,
                limit=_cap(body.limit, 1, MAX_CRAWL_PAGES),
                max_depth=_cap(body.max_depth, 0, 10),
                include=body.include,
                exclude=body.exclude,
                entire_site=body.entire_site,
            )
            job.result = {
                "pages": [
                    document_json(d, max_chars=body.max_chars_per_page) for d in res.documents
                ],
                "failed": [f.model_dump(mode="json", exclude_none=True) for f in res.failed],
                "skipped_by_robots": res.skipped_by_robots,
                "discovered": res.discovered,
                "warnings": res.warnings,
            }
            job.status = "completed"
        except Exception as exc:  # reported through GET, never lost
            job.error = f"{type(exc).__name__}: {exc}"
            job.status = "failed"
        finally:
            job.finished = time.time()

    @own.post("/v1/crawl", dependencies=auth, status_code=202)
    async def crawl(body: CrawlRequest) -> dict[str, Any]:
        """Start crawling a site section (links + sitemaps, at most 100 pages). Returns a
        job id; GET /v1/crawl/{id} gives its status and, when done, the pages."""
        try:
            check_source(body.url, ())
        except SourceRefused as exc:
            raise ApiError.of(exc) from exc
        if jobs.running() >= MAX_RUNNING_CRAWLS:
            raise ApiError(
                429,
                "TooManyCrawls",
                f"At most {MAX_RUNNING_CRAWLS} crawls run at once; try again later.",
            )
        job = _Job(id=uuid.uuid4().hex, url=body.url)
        jobs.add(job)
        job.task = asyncio.create_task(_run_crawl(job, body))
        return {"id": job.id, "url": job.url, "status": job.status}

    @own.get("/v1/crawl/{job_id}", dependencies=auth)
    async def crawl_status(job_id: str) -> dict[str, Any]:
        """A crawl job's status; when completed, its pages."""
        job = jobs.get(job_id)
        if not isinstance(job, _Job):
            raise ApiError(
                404, "NotFound", "No such crawl job (finished jobs are kept for an hour)."
            )
        return job.view()

    from gleanly.compat.tavily import add_tavily_routes

    add_tavily_routes(app, options=opts, key_matches=key_matches)
    if firecrawl:
        from gleanly.compat.firecrawl import add_firecrawl_routes

        app.title = "gleanly (Firecrawl-compatible API)"
        add_firecrawl_routes(app, options=opts, auth=auth, jobs=jobs)
    else:
        app.include_router(own)
    return app


def run(
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    allow_dirs: Sequence[str | Path] = (),
    options: LoadOptions | None = None,
    firecrawl: bool = False,
) -> None:
    """Serve until stopped. Beyond this machine only with ``GLEANLY_API_KEY`` set."""
    key = os.environ.get(API_KEY_ENV) or None
    if not is_loopback(host) and key is None:
        raise ValueError(
            f"Refusing to listen on {host} without an API key: set {API_KEY_ENV} (callers "
            "then send 'Authorization: Bearer <key>'), or keep the default 127.0.0.1."
        )
    app = build_app(allow_dirs, options, api_key=key, firecrawl=firecrawl)
    import sys

    import uvicorn

    where = f"http://{host}:{port}"
    kind = " the Firecrawl-compatible API" if firecrawl else ""
    print(
        f"gleanly {__version__} serving{kind} on {where} (API docs: {where}/docs)",
        file=sys.stderr,
    )

    uvicorn.run(app, host=host, port=port, log_level="warning")
