# gleanly: web pages, PDFs and scans to clean Markdown for AI

<!-- mcp-name: io.github.JordanManoj/gleanly -->

[![PyPI](https://img.shields.io/pypi/v/gleanly)](https://pypi.org/project/gleanly/)
[![Python](https://img.shields.io/pypi/pyversions/gleanly)](https://pypi.org/project/gleanly/)
[![CI](https://github.com/JordanManoj/gleanly/actions/workflows/ci.yml/badge.svg)](https://github.com/JordanManoj/gleanly/actions/workflows/ci.yml)
[![Downloads](https://static.pepy.tech/badge/gleanly)](https://pepy.tech/project/gleanly)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[Website](https://jordanmanoj.github.io/gleanly/) ·
[Docs](https://jordanmanoj.github.io/gleanly/docs/) ·
[Benchmarks](bench/README.md) · [Changelog](CHANGELOG.md)

**The accurate, compliant, local way to turn web pages, PDFs and scans into trustworthy
text for AI.** Turn any URL or file into clean
Markdown with a **trust score**, **compliance metadata** ("can I use this for AI
training?") and **provenance** for every block. One `pip install`, one process, no Docker.

- **Pages, whole sites, PDFs, scans:** `load()` one source, `crawl()` a site or docs
  section, `map_site()` to list its pages, `search()` the web.
- **Accurate and fast:** main-content text F1 0.921 against Firecrawl's 0.733 on the same
  human-labelled pages; level with the best open extractor, trafilatura, and about 1.4x
  faster (below).
- **OCR built in:** glyphly, pip only, beats Tesseract in 17 of 34 languages on real scans.
- **For AI agents:** an MCP server (`gleanly mcp`) and an agent skill (`gleanly skill DIR`); runs locally, no API key.

```bash
pip install gleanly              # core
pip install "gleanly[pdf,ocr]"   # + PDFs and OCR (nothing else to install)
```

```python
import gleanly

doc = gleanly.load("https://example.com/article")  # or a PDF, an image, a local file
print(doc.markdown, doc.quality.score, doc.compliance.ai_use)
```

![A news web page with menus, cookie banner and ads next to the clean Markdown gleanly extracts from it, with its quality score and AI-use verdict](https://raw.githubusercontent.com/JordanManoj/gleanly/main/docs/img/gleanly-before-after.png)

## How it compares

| | **gleanly** | Firecrawl | trafilatura | Tesseract |
| --- | --- | --- | --- | --- |
| Web page → clean Markdown (main-content F1, same labelled pages) | **0.921** | 0.733 | 0.935 | – |
| Whole sites: crawl + map | yes | yes | partly (sitemaps, feeds, focused crawler) | – |
| PDFs and scanned pages | yes (OCR by glyphly, no Tesseract needed) | PDFs | – | images only |
| OCR on real scans, 34 languages | glyphly: better in 17, even in 10 | – | – | better in 7 |
| Trust score, AI-use verdict, provenance per block | **yes** | – | – | word confidence |
| JavaScript-heavy pages | optional local browser (Playwright): scrolls, presses "Load more" | **hosted browser** | – | – |
| Sites that block bots | explains the block, falls back to the Internet Archive's copy | proxies | – | – |
| Runs locally, no API key | yes | self-host (Docker) or paid API | yes | yes |
| License | Apache-2.0 | AGPL-3.0 | Apache-2.0 | Apache-2.0 |

Numbers: [Benchmarks](#benchmarks) below. "–" means the tool does not do it.

### When not to use gleanly

Use something else, for now, when you need:

- **Sites that block bots** (Cloudflare and similar protection, CAPTCHAs, logins you do not
  own). gleanly never evades blocks: it explains the refusal and offers the Internet
  Archive's copy when there is one. Services with proxy networks get further, at a legal
  and financial cost.
- **JavaScript-only apps at scale.** The local browser mode scrolls and presses "Load
  more", but it does not log in, fill forms or run a browser farm.
- **Complex document layouts** (forms, nested tables, formulas, multi-column scans).
  gleanly reads text, headings, lists and simple tables well; dedicated layout models do
  better on the rest.
- **Production web search.** The keyless `search()` finds the answer in the top 5 for
  65% of fact questions, but it is not yet benchmarked against paid search APIs: use the
  Brave backend or a dedicated search API.
- **A hosted API with support and an SLA.** gleanly is a library that runs on your machine.

**Slides:** [gleanly in 12 slides (PDF)](docs/slides/gleanly-slides.pdf), or open
[docs/slides/index.html](docs/slides/index.html) in a browser for the animated version.

> **Alpha:** the API may still change between 0.x releases (see the
> [versioning policy](https://github.com/JordanManoj/gleanly/blob/main/docs/versioning.md)).
> Feedback and bug reports are very welcome.

```python
from gleanly import load

doc = load("https://example.com/article")
print(doc.markdown)  # clean Markdown (tables and code preserved)
print(doc.quality.score)  # 0..1, comparable across web, PDF and OCR sources
print(doc.compliance.ai_use)  # "allowed" | "disallowed" | "unclear" + conditions and evidence
print(doc.blocks[0].provenance)  # URL + XPath + character span in the Markdown
print(doc.fetch_trace.steps)  # every fetch-ladder step that was tried, and why
```

Async: `doc = await aload(url)`. Batch with shared rate limits: `async with Client() as c: ...`

CLI (if `gleanly` is "not recognized", pip's Scripts folder is not on your PATH: use
`python -m gleanly ...` instead, it works everywhere):

```bash
gleanly load https://example.com/article -o article.md
gleanly load https://example.com/article -o article.json   # full Document as JSON
gleanly crawl https://docs.example.com/guide/ -n 50 -o guide/   # a whole section
gleanly map https://docs.example.com                         # list a site's pages
gleanly search "tide pool animals" -n 5                      # search + full text
gleanly skill ~/.agents/skills                               # install the agent skill
```

## PDFs, scans and images

```bash
pip install "gleanly[pdf]"   # native PDFs
pip install "gleanly[ocr]"   # + OCR with glyphly: no other program to install
```

**OCR without Tesseract:** the `[ocr]` extra installs [glyphly](https://pypi.org/project/glyphly/),
gleanly's own OCR engine: no other program to install (its models, about 31 MB, download
once on first use; other scripts such as Cyrillic or Arabic fetch theirs when a page needs
them), and on gleanly's
held-out OCR benchmark it makes fewer errors (standard pages: under 0.05% of characters
wrong vs 0.6% with Tesseract). Choose an engine with `ocr_engine="glyphly"` /
`"tesseract"` or `--ocr-engine`; the default `"auto"` prefers glyphly when installed.
Tesseract is still used when you ask for it and have it installed.

The script is detected by itself (Latin, Cyrillic, Greek, Arabic, Devanagari, Tamil, Telugu,
Thai, Chinese, Japanese, Korean, and since glyphly 0.2.0a3 also Malayalam, Bengali, Assamese,
Kannada, Gujarati, Punjabi and Odia, and since 0.2.0a10 Hebrew). Naming the language still helps when you know it:
`load("scan.jpg", ocr_lang="mal")` or `gleanly load scan.jpg --ocr-lang mal` (`eng+ben` for
mixed pages). On real scanned pages in 34 languages (glyphly 0.2.0a11), glyphly beats Tesseract in
17, Tesseract wins 7 and 10 are even; mean of the per-language median character error
14.4% vs 18.6%. Newest: Hebrew 23% vs 61%, German 14% vs 16% (see the [glyphly README](https://github.com/JordanManoj/glyphly#real-scans-glyphly-vs-tesseract)).

```python
doc = load("report.pdf")  # or "scan.jpg", or a URL serving either
doc.blocks[3].provenance  # kind="pdf" (text layer) or "image" (OCR), page, bbox
doc.quality.ocr_confidence  # the OCR engine's word confidence, when OCR was used
doc.quality.extraction_confidence  # PDFs: agreement between the text layer and OCR
```

What gleanly adds on top of plain PDF text extraction and Tesseract:

- Headings, lists and re-joined hyphenation; running headers, footers and page numbers
  learned across pages and removed.
- Scanned pages inside a PDF are OCR'd automatically.
- **Text-layer check:** pages whose hidden text looks broken, plus a small sample, are
  compared with OCR; a layer that does not match the page (a wrong font map, a poor old
  OCR layer) is replaced and the page is named in a warning.
- OCR clean-up tuned on a benchmark: 0.77% characters wrong on held-out pages against
  16.1% for plain Tesseract, mostly by fixing shadows, faint print and phone photos
  ([bench/README.md](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md)).

## Whole sites: crawl and map

```python
from gleanly import crawl, map_site

site = crawl("https://docs.example.com/guide/", limit=50, max_depth=3)
for doc in site.documents:  # every page is a full Document
    print(doc.url, doc.quality.score, doc.compliance.ai_use)
print(site.failed)  # pages that could not be loaded, with the reason

urls = map_site("https://docs.example.com").urls  # list pages without loading them
```

```bash
gleanly crawl https://docs.example.com/guide/ -n 50 -o guide/     # one .md per page + index.jsonl
gleanly crawl https://docs.example.com/ --entire-site -o site.jsonl  # one Document per line
gleanly map https://docs.example.com --search install
gleanly load https://example.com --full-page    # whole page: menus, sidebars, footer too
```

A crawl follows links and the site's sitemaps (`sitemap="include"`, `"skip"` or `"only"`),
stays inside the start URL's section unless `entire_site=True` (`include_subdomains=True`
for `blog.`-style hosts), and takes `include`/`exclude` path regexes. `aiter_crawl()`
yields pages as they arrive. robots.txt is honoured for every URL and requests to a host
are spaced by the per-host delay (and the site's `Crawl-delay`); pages that fail are
listed with their reason. Every `Document` now also has `links` (the page's absolute
links), and `only_main_content=False` (`--full-page`) keeps the whole visible page.

## Use it from AI assistants (MCP server)

gleanly runs as an [MCP](https://modelcontextprotocol.io) server, so desktop assistants,
IDEs and coding agents can call it as a tool on your machine: no API key, no per-page cost.

```bash
pip install "gleanly[mcp,pdf,ocr]"
glyphly download            # optional: fetch the OCR models now, not on the first scan
gleanly mcp                 # stdio server; web only
gleanly mcp --allow-dir ~/papers   # also lets the assistant read files in ~/papers
```

Most MCP clients take a config entry like this (with [uv](https://docs.astral.sh/uv/),
nothing to install first):

```json
{
  "mcpServers": {
    "gleanly": {
      "command": "uvx",
      "args": ["--from", "gleanly[mcp,pdf,ocr]", "gleanly", "mcp"]
    }
  }
}
```

VS Code and Zed use their own key for the same entry; see
[the docs](https://jordanmanoj.github.io/gleanly/docs/guide/ai/#mcp-server). gleanly is
listed in the official [MCP Registry](https://registry.modelcontextprotocol.io) as
`io.github.JordanManoj/gleanly`.

| Tool | What the assistant gets |
| --- | --- |
| `load` | One URL or allowed file as Markdown, with quality score, AI-use verdict + evidence; `include_blocks` adds every block's source location |
| `crawl` | A site section (links + sitemaps), up to 100 pages, each as above |
| `map_site` | A site's page URLs, without content |
| `search` | Web search results, each loaded and scored |

All four are read-only. robots.txt is always respected (the server has no switch to
ignore it), only http(s) URLs are fetched, local files only inside `--allow-dir` folders,
and answers are size-capped so one page cannot flood the assistant's context.

## Run it as a server (HTTP API)

For workflow tools (n8n, Dify, Flowise, Langflow) and other languages:

```bash
pip install "gleanly[server,pdf,ocr]"
gleanly serve        # http://127.0.0.1:8787, API docs at /docs
curl -s localhost:8787/v1/load -H "content-type: application/json" \
  -d '{"source": "https://example.com/article"}'
```

`POST /v1/load`, `/v1/map`, `/v1/search` and `/v1/crawl` (a job; `GET /v1/crawl/{id}`
for its pages) return the same JSON as the MCP tools. Same safety rules; it listens on
127.0.0.1 only unless `GLEANLY_API_KEY` is set.

`gleanly serve --firecrawl` answers in Firecrawl's API format instead (scrape, crawl,
map, search; v1 and v2), so tools with a Firecrawl option built in (n8n, Dify, Flowise,
Langflow, Firecrawl's SDKs) can use gleanly by changing their API URL. Options gleanly
cannot honour are refused by name, not ignored.

With Docker, `docker compose up -d` (from a checkout, after `cp docker/env.example .env`
and setting the two values) runs the server with a private SearXNG for web search without
an API key; the image is `ghcr.io/jordanmanoj/gleanly` from the next release on. For n8n there is a
ready-made workflow:
[Use gleanly in n8n](https://jordanmanoj.github.io/gleanly/docs/guide/n8n/).

Tavily-compatible search and extract are served too, at `/tavily/search` and
`/tavily/extract`: set a Tavily client's API base URL to `http://127.0.0.1:8787/tavily`.
Results come from gleanly's free search backends, each page loaded and scored. See
[the docs](https://jordanmanoj.github.io/gleanly/docs/guide/server/).

## LangChain

```bash
pip install "gleanly[langchain,pdf,ocr]"
```

```python
from gleanly.integrations.langchain import GleanlyCrawlLoader, GleanlyLoader

docs = GleanlyLoader(["https://example.com/article", "report.pdf"]).load()
docs = GleanlyCrawlLoader("https://docs.example.com/guide/", limit=30).load()
docs = GleanlyLoader(url, mode="blocks", min_quality=0.6, skip_disallowed=True).load()
```

Every LangChain `Document` carries flat metadata your vector store can filter on:
`source`, `title`, `language`, `quality_score`, `ai_use`, `license`. `mode="blocks"`
gives one Document per heading, paragraph, table or list, with its source location
(`dom_path`, or `page` + `bbox` for PDFs and scans). `min_quality` and `skip_disallowed`
keep weak or opted-out pages out of your index. Async: `aload()` / `alazy_load()`.

## LlamaIndex

```bash
pip install "gleanly[llamaindex,pdf,ocr]"
```

```python
from gleanly.integrations.llamaindex import GleanlyReader

reader = GleanlyReader(min_quality=0.6, skip_disallowed=True)
docs = reader.load_data(["https://example.com/article", "report.pdf"])
docs = reader.crawl_data("https://docs.example.com/guide/", limit=30)
```

Same metadata as the LangChain loaders; the trust signals and source locations are kept
out of the text that is embedded or sent to the model, so they filter without adding
noise. `mode="blocks"` gives one Document per block. Async: `aload_data()`,
`acrawl_data()`.

## Use it from an AI agent (skill)

gleanly ships an agent skill ([skills/gleanly/SKILL.md](skills/gleanly/SKILL.md)) in the
open Agent Skills format: it tells a coding or research agent when to use gleanly and how
(load, crawl, map, search, OCR), how to read the trust score and AI-use verdict, and what
to do when a site refuses. Install it into your agent's skills folder:

```bash
pip install "gleanly[pdf,ocr]"
gleanly skill ~/.agents/skills      # writes ~/.agents/skills/gleanly/SKILL.md
gleanly skill                       # or print it, to paste wherever your agent reads skills
```

The agent then runs gleanly on your machine: no API key, no per-page cost.

## Search

```python
from gleanly import search

resp = search("tide pool animals")  # Wikipedia by default; Brave/SearXNG when configured
for r in resp.results:
    print(r.score, r.hit.url, r.hit.engines)  # which engines found it, and at what rank
    print(r.document.quality.score, r.document.compliance.ai_use)  # every result is a full Document
```

```bash
gleanly search "tide pool animals" -n 5 --exclude-disallowed
```

Backends use official APIs only: Wikipedia (no key), Brave Search (`BRAVE_API_KEY`) and
your own SearXNG instance (`SEARXNG_URL`). Results from several engines are merged with
reciprocal rank fusion, then every page is fetched through `load()` (robots.txt, rate
limits, trust score, AI-use verdict, provenance). Ranking v1 scores where the question's
words come together on the page (names and numbers count double), the title and the fused
rank, weighted by the page's trust score. Tuned on a search benchmark (SimpleQA): on its
held-out questions the right page comes first for 55% of questions (v0: 46%), and is in
the top 5 whenever any fetched page holds the answer.

**Source agreement (experimental):** `resp.agreement` lists numeric and date facts that
two or more results agree on (`corroborated`) or contradict (`conflicts`), each quoting
every source with its exact location. It is strict on purpose (a conflict needs nearly
the same sentence with a different number) and reports candidates to check, not verdicts.

## Benchmarks

**Web pages, against Firecrawl** on the same saved, human-labelled pages (89 held-out pages
from 8 datasets, main content only): gleanly **0.921** text F1, Firecrawl
0.733 (it keeps menus, ads and footers: precision 0.64 vs 0.95), trafilatura
0.935, readability 0.911. Text extraction only; Firecrawl's
JavaScript rendering and proxies are not part of this test. Against trafilatura on all
eight datasets' held-out pages (about 1,300), with reader comments set the same way for
both: comments off (gleanly's default) gleanly 0.904, trafilatura 0.902; comments on
(trafilatura's default) gleanly 0.909, trafilatura 0.910. gleanly takes 27 ms per page,
trafilatura 36 ms. Details and limits:
[bench/README.md](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md#like-for-like-with-trafilatura-and-broken-html-repaired-2026-12-17).
On 202 of today's pages labelled by their publishers (Wikipedia in 7 languages, MDN,
Kubernetes docs, the Go blog), held-out: gleanly **0.833**, trafilatura 0.766, readability
0.761 (footnote lists are left out by default since 0.1.0a12; with them kept, 0.764)
([details](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md#modern-pages-labelled-by-their-publishers-benchmodernpy-2026-12-17)).

**Search, keyless:** on 100 held-out [SimpleQA](https://github.com/openai/simple-evals)
fact questions, the answer is in gleanly's top 5 results (Wikipedia backend, no key) for
65% of questions, up from 31% before the query rewrite in the next release. Details:
[bench/README.md](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md#search-benchsearchpy-2026-12-16).

**OCR on real scans:** glyphly (no language named) against Tesseract 5.5 with its best
models and the language named, on 366 proofread Wikisource scans in 34 languages: glyphly
better in 17 languages, Tesseract in 7, 10 even (within one point); mean of the median
character error 14.4% vs 18.6%. Details: the [glyphly README](https://github.com/JordanManoj/glyphly#readme).

Every number can be re-run with one command; see
[bench/README.md](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md#reproduce-the-readme-numbers).

## Status

Phases 1 (web pages) and 2 (PDFs and OCR) are done, and so are crawling and the agent
skill; Phase 3 (search) works, with ranking tuned on a search benchmark. A local HTTP server
(`gleanly serve`) answers in gleanly's own, Firecrawl's and Tavily's API formats, and
runs from a Docker image (`ghcr.io/jordanmanoj/gleanly`) with ready-made n8n workflows.
Latest release: 0.1.0a14 on [PyPI](https://pypi.org/project/gleanly/). See
[docs/status.md](https://github.com/JordanManoj/gleanly/blob/main/docs/status.md).

| Capability | Status |
| --- | --- |
| Web page → Markdown + metadata | Done (v0) |
| Fetch ladder: HTTP → embedded data (JSON-LD, `__NEXT_DATA__`) → Playwright | Done (v0) |
| Archive fallback (Wayback Machine) when a page is blocked or down | Done |
| robots.txt (RFC 9309), per-host rate limiting, honest User-Agent | Done |
| Compliance: TDMRep, `ai.txt`, `noai`, AI-crawler opt-outs, license detection, PII flags | Done (v0) |
| Quality report + trust score | Done (v0, uncalibrated) |
| Native PDFs (`gleanly[pdf]`): headings, lists, page + bounding-box provenance, running headers removed | Done (v0) |
| OCR for images and scanned PDF pages (`gleanly[ocr]`, glyphly; Tesseract optional): columns and tables in reading order, 34 languages measured on real scans (Latin, Cyrillic, Greek, Arabic, Persian, Hebrew, Indian scripts, Thai, CJK), OCR confidence in the trust score | Done (v0) |
| `search()`: Wikipedia, Brave, SearXNG; rank fusion; every hit fetched and scored; source agreement (experimental) | Done; ranking v1 tuned on SimpleQA; better retrieval and claim-level agreement next |
| Crawl (links + sitemaps, scope, depth, include/exclude), map, full-page mode, page links | Done (v0) |
| Agent skill (`gleanly skill`), benchmark against Firecrawl | Done |
| MCP server (`gleanly mcp`): load, crawl, map, search as tools | Done (v0) |
| LangChain loaders and LlamaIndex reader with trust metadata | Done (v0) |
| HTTP server (`gleanly serve`), Firecrawl- and Tavily-compatible endpoints | Done (v0) |
| Trust-score calibration | Phase 4 |

## Ethics by design

The library identifies itself honestly (`gleanly/<version> (+project URL)`), respects
robots.txt by default, rate-limits per host and never tries to evade blocks: no fingerprint
spoofing, CAPTCHA solving or proxy rotation. When a site refuses access, you get a clear
explanation in `FetchError.trace`.

## Install (development)

```bash
uv sync                       # core + dev tools
uv run pytest
uv sync --extra browser && uv run playwright install chromium   # optional rung 3
```

## License

Apache-2.0

## Contributing and security

See [CONTRIBUTING.md](https://github.com/JordanManoj/gleanly/blob/main/CONTRIBUTING.md), [docs/architecture.md](https://github.com/JordanManoj/gleanly/blob/main/docs/architecture.md),
[SECURITY.md](https://github.com/JordanManoj/gleanly/blob/main/SECURITY.md) and the [CHANGELOG](https://github.com/JordanManoj/gleanly/blob/main/CHANGELOG.md).

