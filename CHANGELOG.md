# Changelog

All notable changes to gleanly are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) as described in [docs/versioning.md](docs/versioning.md).

## [Unreleased]

## [0.1.0a15] - 2026-12-25

### Changed

- Search ranking v1: a page scores by where the question's words come together (best 30-
  and 80-word passage, names and numbers counting double), its title and the fused rank,
  weighted by its trust score. Chosen on SimpleQA dev questions with
  `bench/search_tune.py`, which records every candidate page once and compares rankings
  offline. Held out (100 questions): right page first 0.46 -> 0.55, top 3 0.58 -> 0.63, top
  5 0.61 -> 0.64, which is the ceiling (the answer is in one of the 10 fetched pages for
  64%). `SearchResult.relevance` is now this match (0-1). New helpers in `gleanly.search`:
  `passage`, `title_match`, `text_match`.
- Wikipedia search backend: a question whose names and numbers find too few pages is
  filled up with looser queries (the names without the numbers, then the words joined with
  OR; `query_ladder`). Held out: the answer is in one of the 10 fetched pages for 66% ->
  69% of questions, top 5 0.66 -> 0.67, questions with no page 5 -> 0 (dev: 59% -> 68%).

### Fixed

- Wikipedia search: the API sometimes answers a quick series of requests with an error
  instead of results, and the search then returned no pages. It is now asked again once
  after a pause; a looser follow-up query that fails no longer throws away the pages the
  first query found. On the benchmark recordings this had emptied 20 of 200 dev and 4 of
  100 held-out questions.

## [0.1.0a14] - 2026-12-24

### Added

- `POST /v1/load-file?filename=...` on `gleanly serve`: send a file's bytes (PDF, scan or
  photo, HTML, text; at most 50 MB) and get the same Markdown and report as `/v1/load`, so
  workflow tools can pass on uploads and attachments without a shared folder. The file is
  read on a worker thread and deleted at once; only its base name is kept.
- n8n workflow `examples/n8n/gleanly-scan-to-notion.json`: an upload form → gleanly (OCR for
  scans) → a Notion page with the text, headings and lists, and a note with the quality
  score and AI-use verdict; long documents are added 100 blocks at a time.
- Container image `ghcr.io/jordanmanoj/gleanly` (amd64 and arm64, published on each
  release from this one on): `gleanly serve` with PDF and OCR support, glyphly's base OCR
  models included, runs as an unprivileged user, health check built in. Inside a
  container the server listens on all interfaces, so it needs `GLEANLY_API_KEY` and
  refuses to start without one. `compose.yaml` adds a private SearXNG instance for web
  search without an API key; the API is published on 127.0.0.1 only. CI builds the image
  and checks it on every push.
- n8n example workflow (`examples/n8n/gleanly-search-to-markdown.json`): web search →
  every page loaded → pages with AI use disallowed or a low quality score dropped →
  clean Markdown with the evidence. Checked by running it in n8n against the container.
  Guide: "Use gleanly in n8n" in the docs.
- n8n workflow `examples/n8n/gleanly-website-to-qdrant.json`: crawl a site with gleanly,
  keep usable pages, store chunks with their source URL, quality score and AI-use verdict
  in Qdrant through a local embedding model (Ollama). Checked in n8n on gleanly's own docs:
  20 pages, 48 chunks, questions retrieve the right pages.

### Fixed

- PDFs: a number such as "1.1", "e.g." or "3.14" was split into two words, and often two
  paragraphs, because the character after a full stop looked like a jump to a new line (a
  "." is small and sits low). The line check now measures against the word's tallest
  character. On 8 school textbook PDFs, 27 split numbers -> 0, about 10% fewer broken
  paragraphs, the same text otherwise.

## [0.1.0a13] - 2026-12-23

### Added

- `gleanly serve` (extra `gleanly[server]`: FastAPI + uvicorn): a local HTTP API for
  workflow tools and other languages. `POST /v1/load`, `/v1/map`, `/v1/search`,
  `/v1/crawl` (an async job; `GET /v1/crawl/{id}` for status and pages), `GET /health`,
  OpenAPI docs at `/docs`. Same safety as the MCP server (robots.txt always, local files
  only with `--allow-dir`, size caps, at most 4 crawls at once). Listens on 127.0.0.1;
  any other address needs `GLEANLY_API_KEY` (sent as `Authorization: Bearer`).
- `gleanly serve --firecrawl`: the server answers in Firecrawl's public API format
  (`/v1` and `/v2` scrape, crawl with status and cancel, map, search), so tools built
  for Firecrawl work with a local gleanly by changing their API URL. Supported:
  markdown and links formats, main content, crawl scope and limits, map search. Options
  gleanly cannot honour (other formats, page actions, tag filters, custom headers,
  webhooks, external links, ignoring robots.txt) get a 400 naming the option. Answers
  carry an extra `gleanly` object (quality score, AI-use verdict). Own code, written
  from Firecrawl's API reference; checked with Firecrawl's Python client.
- Tavily-compatible `POST /tavily/search` and `/tavily/extract` on `gleanly serve`
  (next to gleanly's own API and to `--firecrawl`), so tools built for Tavily work with
  a local gleanly by setting their API base URL to `http://127.0.0.1:8787/tavily`.
  Search uses gleanly's backends (Wikipedia keyless, Brave, SearXNG) and loads every
  result; `content` is the passages of the cleaned page that best match the query.
  Supported: `max_results`, `chunks_per_source`, `include_raw_content` (markdown or
  text), domain filters, extract `query` and `format`. AI-written answers, images, news
  and finance topics, date filters and exact match get a 400 naming the option. Results
  carry an extra `gleanly` object (quality score, AI-use verdict). Own code, written
  from Tavily's API reference; checked with Tavily's Python client.

## [0.1.0a12] - 2026-12-22

### Changed

- Footnote lists (a page's references: lists whose items link back to their mark in the
  text) are now left out by default; `include_references=True` (CLI `--references`)
  keeps them. Held-out modern pages labelled by their publishers: 0.764 -> 0.833
  (trafilatura 0.766); the older eight datasets 0.905 -> 0.904 (CETD's labels keep
  footnotes). `--no-references` is still accepted.

### Fixed

- Recipe pages: the ingredients and method a page declares in its schema.org data now
  lead gleanly to where the page shows them, as a product description already did, so a
  short recipe no longer loses to a long author bio or story (page text alone: Food.com
  0.43 -> 1.00, Betty Bossi 0.50 -> 0.98, Lecker 0.77 -> 0.94). On 18 recipe sites never
  looked at while tuning: 0.910 -> 0.952 of the recipe (trafilatura 0.917). The kept text
  is the page's own, with its real location; the data only points to it.

### Changed

- MCP server: the `load` tool tells the assistant that scans and photos of text are read
  with OCR (glyphly) and which scripts, so assistants pick it for scanned pages.
- Docs: MCP setup for VS Code and Zed, which use their own config key.
- Releases now update the MCP Registry listing themselves (GitHub OIDC, no token stored),
  after checking that `server.json` carries the tag's version and PyPI serves it.

## [0.1.0a11] - 2026-12-21

### Added

- `include_references=False` (CLI `--no-references`) leaves out footnote lists: lists whose
  items link back to their mark earlier in the text (Wikipedia's "↑", WordPress's "↩").
  Held-out modern pages 0.764 -> 0.833 (trafilatura 0.766); older datasets 0.905 -> 0.904,
  whose hand labels count footnotes as content.

### Fixed

- Recipe method steps written as a plain numbered list now count when gleanly picks the
  main content, so a sign-up form or teaser no longer wins over them (Jamie Oliver, page
  text alone: 0.17 -> 1.00 of the recipe).
- Sections whose class names them as a jump target ("navigation_anchor_reference") are no
  longer dropped as navigation (CuisineAZ: 0.28 -> 1.00).
- Ingredient lists written as one paragraph per line are kept beside the method.
- When gleanly falls back to reading the page block by block, it now leaves out the page's
  `<footer>` as the main extractor does (a shop's newsletter box no longer appears in its
  product pages).
- Shop pages: a product description in a closed tab (`role="tabpanel"` marked `hidden`)
  is kept, since it is one click away; other hidden text is still left out. When the
  description's box holds the panel that won the content vote, the whole box is kept; a
  description shown only in a slide-over panel ("Description" button) is taken from there.
  Page text alone, six shops used for tuning: IKEA 0.32 -> 1.00, Gymshark 0.75 -> 0.93.

### Changed

- PyPI summary, keywords and links (website, docs); README badges and a three-line
  quickstart. The website now serves `llms.txt` (a plain summary for AI assistants) and a
  sitemap; `CITATION.cff` added.

## [0.1.0a10] - 2026-12-20

### Added

- Recipes: `Document.metadata.recipe` (name, yield, times, ingredients, method steps) from
  the page's schema.org JSON-LD; when the page text gleanly chose lacks the ingredients or
  the method, they are added as "Ingredients" and "Method" sections with provenance pointing
  at the JSON-LD. Never repeated when already on the page.
- Recipe and shop benchmark `bench/structured.py`: 163 pages (128 recipes from 16 sites, 35
  product pages from six shops), keyed by the publisher's schema.org text that the page
  shows, scored apart for sites used while tuning and ten held-out recipe sites, with a
  furniture (precision) check. Held-out recipes: gleanly with the page's data 0.998 recall;
  from the page text alone 0.822, behind trafilatura's 0.970 (it misses most of the recipe
  on Jamie Oliver, CuisineAZ and Lecker).

### Fixed

- Recipe pages keep their ingredient list: a list beside the main content whose items are
  mostly short and start with a quantity ("375g pastry", "½ lemon") is kept, from the page
  alone (BBC Good Food 0.617 -> 0.857 recall). With schema.org data, ingredients or steps
  are added whole unless 80% of them are already in the text.
- Shop pages whose description sits in a tab apart from the main box keep it: when the
  page declares a product description in schema.org data and shows it outside the chosen
  container, that box is kept too (the page's own text and location). Such pages are no
  longer taken for JavaScript apps because they are short.

## [0.1.0a9] - 2026-12-18

### Changed

- Keyless search (Wikipedia backend) sends a question as its names and numbers
  ("Nepal Tourism Board" for "Which year was the Nepal Tourism Board established?"),
  since Wikipedia's search needs almost every word to match. On 100 held-out SimpleQA
  questions the answer is in the top 5 results for 65% of questions (was 31%).

### Fixed

- Login, sign-up and paywall overlays no longer win over a short article (class names with
  login, signin, signup, registration, paywall or overlay count as boilerplate).
- List pages (rulers, works, timelines) are kept when their items say something beside
  their links; before, they were taken for menus and dropped (one Wikipedia list page
  scored 0.01, now 0.96). Short nested list items are no longer lost with them.
- Articles that wrap every section in its own `<section>` (modern Wikipedia) keep every
  section, not only the biggest.
- Live blogs and other pages split into a series of posts (each update in its own copy of
  the same container, deep in the page) keep every post, not just one. Held-out: Zyte
  articles 0.940 -> 0.945, Google Trends 0.838 -> 0.841, CleanEval 0.891 -> 0.889.
- Broken pages that browsers display fine no longer lose their content: an unknown tag in
  `<head>` (which kept the whole page inside `<head>`) or a page that ends and starts again
  (several `<body>`s side by side) is repaired at parse time, as a browser would.

### Added

- Archive fallback: when the live page is blocked (403, 429), down (5xx) or unreachable,
  `load()` uses the Internet Archive's latest copy (Wayback Machine availability API, no
  key), with a warning and the snapshot in `fetch_trace.archived_from`. Never used after a
  robots.txt refusal, a 404 or a 451. `archive="never"` / `--no-archive` turns it off.
- The browser rung reads a page as a reader would: it scrolls down a screen at a time
  (lazy-loaded sections) and presses up to three "Load more" buttons, bounded to 8 screens
  and 10 seconds.
- Modern-pages benchmark `bench/modern.py`: 202 of today's pages (Wikipedia in 7
  languages, MDN, Kubernetes docs, Go blog), with answer keys from the publishers (their
  plain-text extracts and Markdown sources). Held-out: gleanly 0.764, trafilatura 0.766,
  readability 0.761; gleanly about twice as fast.
- `python -m bench all` re-runs every published benchmark in turn (`python -m bench list`
  shows what each needs); benchmarks without their key or program are skipped, not faked.
  The extraction benchmark also runs trafilatura without comments, for a like-for-like
  comparison with gleanly's default.
- Search benchmark `bench/search.py` (SimpleQA, MIT): answer found in the top k results,
  per engine (gleanly with Wikipedia, Brave or SearXNG; Tavily with your own key), cached.

## [0.1.0a8] - 2026-12-15

### Added

- LlamaIndex reader: `pip install "gleanly[llamaindex]"`, then
  `gleanly.integrations.llamaindex.GleanlyReader` (`load_data`, `crawl_data`, async
  versions). Trust metadata is kept out of embeddings and prompts.
- LangChain loaders: `pip install "gleanly[langchain]"`, then
  `gleanly.integrations.langchain.GleanlyLoader` (URLs and files) and `GleanlyCrawlLoader`
  (a site section). Flat trust metadata on every Document (`quality_score`, `ai_use`,
  ...), `mode="blocks"` with source locations, `min_quality` and `skip_disallowed`.
- MCP Registry listing (`server.json`).

### Fixed

- MCP server: block types are plain names (`heading`), not `BlockType.HEADING`.

## [0.1.0a7] - 2026-12-15

### Added

- MCP server for AI assistants: `pip install "gleanly[mcp]"`, then `gleanly mcp` (stdio).
  Tools `load`, `crawl`, `map_site` and `search` return structured JSON (Markdown, quality,
  AI-use verdict and evidence, optional block provenance). Read-only; robots.txt always
  respected; local files only inside `--allow-dir` folders; answers size-capped.

### Fixed

- An FAQ or step list is extracted whole, not only its longest item.
- Cookie and privacy notices are never taken as the page's content.
- Pages made of data tables (scores, prices, timetables) with nearly no prose keep their
  tables instead of coming out empty.
- Drop-down menu options no longer count as text when choosing the content container.
  Held-out macro F1 0.903 -> 0.904 (trafilatura 0.910; without Dragnet, whose labels
  include comments, 0.915 vs 0.912).

## [0.1.0a6] - 2026-12-05

### Added

- `crawl()` / `acrawl()` / `aiter_crawl()` and `gleanly crawl`: load many pages of a site,
  following links and its sitemaps (index files and gzip included), within the start URL's
  section by default (`entire_site`, `include_subdomains`, `include`/`exclude` regexes,
  `limit`, `max_depth`). Output as Documents, a folder of Markdown files with
  `index.jsonl`, or JSON lines. robots.txt is checked for every URL before it counts toward
  the limit; failed pages are listed with their reason.
- `map_site()` / `amap()` and `gleanly map`: list a site's pages from its sitemaps and the
  start page's links, robots.txt-allowed only, with an optional word filter.
- Agent skill (`skills/gleanly/SKILL.md`, also inside the package): `gleanly skill DIR`
  installs it into an agent's skills folder. A test checks that every command it shows
  parses with the real command line.
- `Document.links`: the page's absolute http(s) links, deduplicated, in page order.
- `only_main_content=False` (`--full-page`): the whole visible page, navigation, sidebars and
  footer included.

### Changed

- OCR needs glyphly 0.2.0a11 or later: Hebrew (own line model), Kannada and Bengali line
  models, and two-column scans read in order when a page number or glued lines cross the
  gutter. On real scans in 34 languages glyphly beats Tesseract in 17, Tesseract wins 7,
  10 are even.
- Text extraction compared with Firecrawl on the same labelled pages (89 held-out pages,
  8 datasets): gleanly 0.921 text F1, Firecrawl 0.733 (`bench/firecrawl.py`).

## [0.1.0a5] - 2026-11-30

### Changed

- OCR uses glyphly 0.2.0a4, which reads Arabic and Persian with glyphly's own print-trained
  model: median character error on real scans Arabic 39% -> 22%, Persian 49% -> 24%.

## [0.1.0a4] - 2026-11-29

### Changed

- OCR uses glyphly 0.2.0a3: Malayalam, Bengali, Assamese, Kannada, Gujarati, Punjabi and
  Odia scans are recognised without `ocr_lang` (glyphly's own script identifier), scripts
  glyphly cannot read yet are reported, Kannada pages are no longer misread with the Telugu
  model, long Arabic lines are read in full, and two-column book scans keep their column
  order. On real scans in 34 languages glyphly beats Tesseract in 13 and is even in 10.

## [0.1.0a3] - 2026-11-27

### Added

- `ocr_lang` / `--ocr-lang` reaches glyphly too: `ocr_lang="mal"` (or `"ml"`, `"eng+ben"`)
  reads Malayalam, Bengali, Assamese, Kannada, Gujarati, Punjabi and Odia with glyphly's
  word models; other scripts are still detected automatically.

### Fixed

- Low OCR confidence now caps the trust score (at most 2 x confidence - 0.8 below 0.8): a
  Malayalam newspaper photo read without a Malayalam model scored 0.82, now 0.29. The
  warning names an unsupported script as a possible cause.

### Changed

- `gleanly[ocr]` now installs glyphly 0.2, gleanly's own OCR engine: OCR works with
  `pip install` alone, no Tesseract. Tesseract stays available (`ocr_engine="tesseract"`).

### Added

- `python -m gleanly`: runs the CLI even when pip's Scripts folder is not on PATH
  (common on Windows, where `gleanly` is then "not recognized").
- Shop pages: product facts from schema.org JSON-LD (`Product`, `ProductGroup` with
  variants, `Offer`, `AggregateOffer`) as a table under the title (name, brand, price,
  availability, colour, sizes, SKU/MPN/GTIN, rating) and as `Document.metadata.product`.
  The shop's own description is added when the chosen text lacks it.
- `bench/shop.py`: checks that product facts are found on real shop pages (saved locally,
  never committed).
- OCR engine choice: `ocr_engine="auto" | "glyphly" | "tesseract"` and `--ocr-engine`.
  `auto` uses glyphly (no Tesseract needed) when it is installed, else Tesseract; images,
  scanned PDF pages and the PDF text-layer check all work with either engine.

### Changed

- Any language: words are counted by characters in scripts without spaces (Chinese,
  Japanese; Thai, Lao, Khmer and Burmese at about four characters per word), the extraction
  cross-check compares those scripts character by character, Indic vowel signs stay part of
  their word, and sentence ends include the Devanagari danda, Arabic, Armenian, Ethiopic,
  Burmese and Khmer stops and full-width CJK stops (Thai and Lao need none). Real Wikipedia
  articles: a Chinese page that came back as CSS with 11 "words" is now extracted cleanly;
  extraction confidence Japanese 0.07 -> 0.93, Hindi 0.19 -> 0.90, Thai 0.48 -> 0.84;
  English benchmark unchanged (0.900 -> 0.901).

### Fixed

- The block classifier took the text of `<style>` and `<script>` nested inside inline
  elements (Wikipedia reference lists), so CSS could appear in the Markdown.

### Changed (continued)

- Repeated paragraphs and lists (same text, case and spacing ignored) are kept once.
- Text from framework data (`__NEXT_DATA__` and similar) is kept only if the page also
  shows it, unless the page is rendered by JavaScript; when the visible page gives at
  least as much text, it is preferred over framework data. Text declared as the article
  (JSON-LD `articleBody`) is still trusted.
- The trust score can no longer contradict its warnings: with extraction confidence
  below 0.7 it is at most confidence + 0.3, and "check the result" warnings lower it.

## [0.1.0a2] - 2026-11-22

### Fixed

- `pip install --pre gleanly` installed unfinished dependency releases (httpx 1.0.dev,
  lxml 7 beta) and `load()` failed with `httpx has no attribute AsyncClient`. Dependencies
  now have upper bounds on their major versions, the README uses a plain
  `pip install gleanly`, and CI installs the built wheel (also with pre-releases allowed)
  and converts a page before anything is published.
- License detection matched a license address anywhere inside a link, so
  `https://other.example/?x=creativecommons.org/licenses/by/4.0` counted as CC-BY. It
  now requires the link's real host and path (found by CodeQL).

## [0.1.0a1] - 2026-11-22

First public alpha.

### Added

- `load()` / `aload()` / `Client`: URLs and local files to clean Markdown with metadata,
  a trust score (`QualityReport`), AI-use compliance evidence (`ComplianceInfo`) and
  block-level provenance.
- Ethical fetch ladder: plain HTTP with an honest User-Agent, embedded data (JSON-LD,
  `__NEXT_DATA__`), optional Playwright rendering (`[browser]`); robots.txt, Crawl-delay and
  per-host rate limits.
- Main-content extraction with an independent cross-check: `extraction_confidence`,
  `extraction_support`, `extraction_coverage`, per-block `support`; optional reader
  comments (`include_comments`).
- Compliance evidence: robots.txt and AI-crawler opt-outs, TDMRep, ai.txt, `noai`,
  license detection, PII flags; verdict `ai_use` with `conditions` and a disclaimer.
- PDFs (`[pdf]`): headings, lists, de-hyphenation, running headers removed, page and
  bounding-box provenance; text layer checked against OCR.
- OCR (`[ocr]` + Tesseract): images, image URLs and scanned PDF pages, with background
  flattening and text-size normalisation; `ocr_confidence` in the trust score.
- `search()` / `asearch()`: Wikipedia, Brave and SearXNG backends (official APIs only),
  reciprocal rank fusion, every result fetched and scored.
- Search agreement (experimental): `SearchResponse.agreement` with corroborated and
  conflicting numeric/date facts, each source quoted with its location.
- CLI: `gleanly load` and `gleanly search`.
- Benchmarks (`bench/`): web extraction on 8 datasets, OCR standard and hard suites,
  confidence calibration.
