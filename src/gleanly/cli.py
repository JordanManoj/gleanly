"""Command line: ``gleanly load URL -o out.md``, ``gleanly crawl URL -o site/``,
``gleanly map URL`` and ``gleanly search "query"``."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from gleanly.__about__ import __version__
from gleanly.errors import AcquisitionError, FetchError
from gleanly.loader import load
from gleanly.models import SearchResponse


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gleanly", description="Turn URLs and files into clean, AI-ready Markdown."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("load", help="Load a URL or local file.")
    p.add_argument(
        "source", help="URL or local file: .html, .pdf, images (.png/.jpg/.tiff...), .txt, .md"
    )
    p.add_argument("-o", "--output", help="Write to this file instead of stdout.")
    p.add_argument(
        "-f",
        "--format",
        choices=["md", "json"],
        help="md: Markdown only; json: full Document (default: from -o extension, else md).",
    )
    p.add_argument("--browser", choices=["auto", "never", "always"], default="auto")
    p.add_argument("--timeout", type=float, default=20.0, help="Seconds per request.")
    p.add_argument("--min-delay", type=float, default=1.0, help="Seconds between requests/host.")
    p.add_argument(
        "--comments",
        action="store_true",
        help="Also extract reader comments (appended after the main content).",
    )
    p.add_argument(
        "--references",
        action="store_true",
        help="Keep footnote lists (the sources a page's text cites); left out by default.",
    )
    p.add_argument(
        "--no-references",
        action="store_true",
        help=argparse.SUPPRESS,  # the default since 0.1.0a12; still accepted
    )
    p.add_argument(
        "--full-page",
        action="store_true",
        help="Whole page (menus, sidebars, footer), not only the main content.",
    )
    p.add_argument(
        "--no-ocr",
        action="store_true",
        help="Do not OCR images or scanned PDF pages (they are reported instead).",
    )
    p.add_argument(
        "--no-archive",
        action="store_true",
        help="When the live page is blocked or down, fail instead of using the Internet "
        "Archive's copy.",
    )
    p.add_argument(
        "--ocr-engine",
        choices=["auto", "glyphly", "tesseract"],
        default="auto",
        help="auto: glyphly if installed, else Tesseract (default: auto).",
    )
    p.add_argument(
        "--ocr-lang",
        default="eng",
        help="OCR language(s), e.g. eng, mal or eng+ben (default: eng). glyphly detects "
        "the script by itself; naming the language helps when you know it.",
    )
    p.add_argument(
        "--ignore-robots",
        action="store_true",
        help="Fetch even if robots.txt disallows it. Only use with the site owner's permission.",
    )

    def polite(q: argparse.ArgumentParser) -> None:
        q.add_argument("--timeout", type=float, default=20.0, help="Seconds per request.")
        q.add_argument(
            "--min-delay", type=float, default=1.0, help="Seconds between requests/host."
        )
        q.add_argument(
            "--ignore-robots",
            action="store_true",
            help="Fetch even if robots.txt disallows it. Only with the site owner's permission.",
        )

    m = sub.add_parser("map", help="List a site's pages (sitemaps + links), without content.")
    m.add_argument("url")
    m.add_argument("-n", "--limit", type=int, default=5000, help="Most URLs to list.")
    m.add_argument("--search", help="Keep URLs containing every word of this.")
    m.add_argument("--section", action="store_true", help="Only URLs under the given URL's path.")
    m.add_argument("--subdomains", action="store_true", help="Include subdomains of the site.")
    m.add_argument("--sitemap", choices=["include", "skip", "only"], default="include")
    m.add_argument("-f", "--format", choices=["txt", "json"], default="txt")
    m.add_argument("-o", "--output", help="Write to this file instead of stdout.")
    polite(m)

    c = sub.add_parser(
        "crawl", help="Load many pages of a site, following links (and its sitemap)."
    )
    c.add_argument("url")
    c.add_argument("-n", "--limit", type=int, default=50, help="Most pages to load.")
    c.add_argument("-d", "--depth", type=int, default=3, help="Most link hops from the URL.")
    c.add_argument(
        "--include", action="append", help="Only paths matching this regex (repeatable)."
    )
    c.add_argument("--exclude", action="append", help="Skip paths matching this regex.")
    c.add_argument(
        "--entire-site",
        action="store_true",
        help="Follow the whole host, not only the URL's section (path).",
    )
    c.add_argument("--subdomains", action="store_true", help="Also follow subdomains.")
    c.add_argument("--sitemap", choices=["include", "skip", "only"], default="include")
    c.add_argument("--full-page", action="store_true", help="Whole page, not only main content.")
    c.add_argument("--browser", choices=["auto", "never", "always"], default="auto")
    c.add_argument("--no-ocr", action="store_true", help="Do not OCR images or scanned PDFs.")
    c.add_argument(
        "-o",
        "--output",
        help="A folder (one .md per page + index.jsonl), or a .jsonl file (one Document "
        "per line). Default: Markdown of every page to stdout.",
    )
    polite(c)

    k = sub.add_parser(
        "skill", help="Install the gleanly agent skill (SKILL.md) for AI coding agents."
    )
    k.add_argument(
        "dir",
        nargs="?",
        help="Your agent's skills folder; the skill goes to DIR/gleanly/SKILL.md. "
        "Without it, SKILL.md is printed.",
    )

    mc = sub.add_parser(
        "mcp",
        help='Serve gleanly to AI assistants over MCP (stdio); needs "gleanly[mcp]".',
    )
    mc.add_argument(
        "--allow-dir",
        action="append",
        default=[],
        metavar="FOLDER",
        help="Let the assistant read local files inside FOLDER (repeatable). Default: web only.",
    )
    mc.add_argument("--browser", choices=["auto", "never", "always"], default="auto")
    mc.add_argument("--timeout", type=float, default=20.0, help="Seconds per request.")
    mc.add_argument("--min-delay", type=float, default=1.0, help="Seconds between requests/host.")
    mc.add_argument("--no-ocr", action="store_true", help="Never run OCR.")

    sv = sub.add_parser(
        "serve",
        help='Serve gleanly as a local HTTP API (docs at /docs); needs "gleanly[server]".',
    )
    sv.add_argument(
        "--host",
        default="127.0.0.1",
        help="Address to listen on (default 127.0.0.1, this machine only). Any other "
        "address needs GLEANLY_API_KEY set.",
    )
    sv.add_argument("--port", type=int, default=8787)
    sv.add_argument(
        "--allow-dir",
        action="append",
        default=[],
        metavar="FOLDER",
        help="Let callers read local files inside FOLDER (repeatable). Default: web only.",
    )
    sv.add_argument("--browser", choices=["auto", "never", "always"], default="auto")
    sv.add_argument("--timeout", type=float, default=20.0, help="Seconds per request.")
    sv.add_argument("--min-delay", type=float, default=1.0, help="Seconds between requests/host.")
    sv.add_argument("--no-ocr", action="store_true", help="Never run OCR.")
    sv.add_argument(
        "--firecrawl",
        action="store_true",
        help="Answer in Firecrawl's API format (/v1 and /v2 scrape, crawl, map, search) so "
        "tools built for Firecrawl can use gleanly: set their API URL to this server.",
    )

    s = sub.add_parser("search", help="Search the web; every result is fetched and scored.")
    s.add_argument("query")
    s.add_argument("-n", "--max-results", type=int, default=5)
    s.add_argument(
        "-b",
        "--backend",
        action="append",
        choices=["wikipedia", "brave", "searxng"],
        help="Repeat to use several (default: every backend configured here).",
    )
    s.add_argument(
        "--exclude-disallowed", action="store_true", help="Drop pages whose AI use is disallowed."
    )
    s.add_argument("--no-fetch", action="store_true", help="Only list hits; do not fetch pages.")
    s.add_argument("-f", "--format", choices=["md", "json"], default="md")
    s.add_argument("-o", "--output", help="Write to this file instead of stdout.")
    return parser


def _search_markdown(resp: SearchResponse) -> str:
    lines = [f"# Search: {resp.query}", ""]
    for i, r in enumerate(resp.results, 1):
        title = (r.document.metadata.title if r.document else None) or r.hit.title or r.hit.url
        lines.append(f"## {i}. {title}")
        lines.append(f"<{r.hit.url}>")
        found_by = ", ".join(f"{e} #{r.hit.ranks[e]}" for e in r.hit.engines)
        facts = [f"score {r.score:.2f}", f"found by {found_by}"]
        if r.document is not None:
            q, c = r.document.quality, r.document.compliance
            facts += [f"trust {q.score:.2f}", f"AI use: {c.ai_use}"]
        elif r.error:
            facts.append(f"not fetched: {r.error}")
        lines.append(" | ".join(facts))
        if r.hit.snippet:
            lines.append(f"> {r.hit.snippet}")
        lines.append("")
    return "\n".join(lines)


def _run_search(args: argparse.Namespace) -> int:
    from gleanly.search import search

    resp = search(
        args.query,
        backends=args.backend,
        max_results=args.max_results,
        fetch=not args.no_fetch,
        exclude_disallowed=args.exclude_disallowed,
    )
    out = resp.model_dump_json(indent=2) if args.format == "json" else _search_markdown(resp)
    if args.output:
        Path(args.output).write_text(out + "\n", encoding="utf-8")
    else:
        sys.stdout.write(out + "\n")
    print(
        f"{len(resp.results)} results from {', '.join(resp.backends) or 'no backend'}",
        file=sys.stderr,
    )
    for warning in resp.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return 0 if resp.backends else 1


def _run_map(args: argparse.Namespace) -> int:
    from gleanly.crawl import map_site

    result = map_site(
        args.url,
        limit=args.limit,
        search=args.search,
        entire_site=not args.section,
        include_subdomains=args.subdomains,
        sitemap=args.sitemap,
        timeout=args.timeout,
        min_delay=args.min_delay,
        respect_robots=not args.ignore_robots,
    )
    out = result.model_dump_json(indent=2) if args.format == "json" else "\n".join(result.urls)
    if args.output:
        Path(args.output).write_text(out + "\n", encoding="utf-8")
    else:
        sys.stdout.write(out + "\n")
    found = ", ".join(f"{n} from {k}" for k, n in result.sources.items()) or "none"
    print(
        f"{len(result.urls)} URLs ({found}); {result.skipped_by_robots} left out by robots.txt",
        file=sys.stderr,
    )
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return 0 if result.urls else 1


def _slug(url: str, taken: set[str]) -> str:
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    raw = (parts.path.strip("/") or "index") + (f"-{parts.query}" if parts.query else "")
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._")[:100] or "page"
    name, i = base, 2
    while name.lower() in taken:
        name, i = f"{base}-{i}", i + 1
    taken.add(name.lower())
    return name + ".md"


def _run_crawl(args: argparse.Namespace) -> int:
    import asyncio

    from gleanly.crawl import aiter_crawl
    from gleanly.models import CrawlResult

    out = Path(args.output) if args.output else None
    as_jsonl = out is not None and out.suffix.lower() == ".jsonl"
    folder = out if out is not None and not as_jsonl else None
    if folder is not None:
        folder.mkdir(parents=True, exist_ok=True)
    result = CrawlResult(url=args.url)
    taken: set[str] = set()

    async def run() -> None:
        sink = out.open("w", encoding="utf-8") if as_jsonl and out else None
        index = (folder / "index.jsonl").open("w", encoding="utf-8") if folder else None
        try:
            async for doc in aiter_crawl(
                args.url,
                result=result,
                limit=args.limit,
                max_depth=args.depth,
                include=args.include,
                exclude=args.exclude,
                entire_site=args.entire_site,
                include_subdomains=args.subdomains,
                sitemap=args.sitemap,
                only_main_content=not args.full_page,
                browser=args.browser,
                ocr="never" if args.no_ocr else "auto",
                timeout=args.timeout,
                min_delay=args.min_delay,
                respect_robots=not args.ignore_robots,
            ):
                q, c = doc.quality, doc.compliance
                if sink is not None:
                    sink.write(doc.model_dump_json() + "\n")
                elif folder is not None and index is not None:
                    name = _slug(doc.url or doc.source, taken)
                    (folder / name).write_text(doc.markdown + "\n", encoding="utf-8")
                    row = {
                        "url": doc.url,
                        "file": name,
                        "title": doc.metadata.title,
                        "words": q.word_count,
                        "quality": q.score,
                        "ai_use": c.ai_use,
                    }
                    index.write(json.dumps(row, ensure_ascii=False) + "\n")
                else:
                    title = doc.metadata.title or doc.url
                    sys.stdout.write(f"<!-- {doc.url} -->\n# {title}\n\n{doc.markdown}\n\n---\n\n")
                print(
                    f"[{len(result.documents)}] {doc.url}: {q.word_count} words, "
                    f"quality {q.score:.2f}, ai_use={c.ai_use}",
                    file=sys.stderr,
                )
        finally:
            for f in (sink, index):
                if f is not None:
                    f.close()

    asyncio.run(run())
    print(
        f"{len(result.documents)} pages loaded, {len(result.failed)} failed, "
        f"{result.skipped_by_robots} left out by robots.txt" + (f" -> {out}" if out else ""),
        file=sys.stderr,
    )
    for failure in result.failed:
        print(f"failed: {failure.url}: {failure.reason}", file=sys.stderr)
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print("note: ai_use verdicts are evidence, not legal advice.", file=sys.stderr)
    return 0 if result.documents else 1


def _run_mcp(args: argparse.Namespace) -> int:
    try:
        from gleanly.config import LoadOptions
        from gleanly.mcp_server import run

        options = LoadOptions(
            browser=args.browser,
            timeout=args.timeout,
            min_delay=args.min_delay,
            ocr="never" if args.no_ocr else "auto",
        )
        run(args.allow_dir, options)
    except (ImportError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _run_serve(args: argparse.Namespace) -> int:
    try:
        from gleanly.config import LoadOptions
        from gleanly.server import run

        options = LoadOptions(
            browser=args.browser,
            timeout=args.timeout,
            min_delay=args.min_delay,
            ocr="never" if args.no_ocr else "auto",
        )
        run(args.host, args.port, args.allow_dir, options, firecrawl=args.firecrawl)
    except (ImportError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")

    if args.command == "mcp":
        return _run_mcp(args)
    if args.command == "serve":
        return _run_serve(args)
    if args.command == "search":
        return _run_search(args)
    if args.command == "skill":
        from importlib.resources import files

        text = files("gleanly").joinpath("skill/SKILL.md").read_text(encoding="utf-8")
        if not args.dir:
            sys.stdout.write(text)
            return 0
        target = Path(args.dir).expanduser() / "gleanly" / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        print(f"gleanly skill installed: {target}", file=sys.stderr)
        return 0
    if args.command == "map":
        return _run_map(args)
    if args.command == "crawl":
        return _run_crawl(args)

    fmt = args.format or ("json" if (args.output or "").endswith(".json") else "md")
    try:
        doc = load(
            args.source,
            browser=args.browser,
            timeout=args.timeout,
            min_delay=args.min_delay,
            respect_robots=not args.ignore_robots,
            include_comments=args.comments,
            include_references=args.references and not args.no_references,
            only_main_content=not args.full_page,
            ocr="never" if args.no_ocr else "auto",
            archive="never" if args.no_archive else "auto",
            ocr_lang=args.ocr_lang,
            ocr_engine=args.ocr_engine,
        )
    except AcquisitionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if isinstance(exc, FetchError) and exc.trace is not None:
            for step in exc.trace.steps:
                mark = "ok " if step.ok else "ERR"
                print(
                    f"  [{mark}] {step.rung:<8} {step.url or ''} {step.detail or ''}",
                    file=sys.stderr,
                )
        return 1

    out = doc.model_dump_json(indent=2) if fmt == "json" else doc.markdown + "\n"
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    q, c = doc.quality, doc.compliance
    print(
        f"{doc.url}: {q.word_count} words via {q.extraction_method}, quality {q.score:.2f}, "
        f"ai_use={c.ai_use}" + (f" -> {args.output}" if args.output else ""),
        file=sys.stderr,
    )
    for condition in c.conditions:
        print(f"condition: {condition}", file=sys.stderr)
    print("note: the ai_use verdict is evidence, not legal advice.", file=sys.stderr)
    for warning in q.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
