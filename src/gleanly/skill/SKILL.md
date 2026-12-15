---
name: gleanly
description: Read the web and documents as clean Markdown with gleanly (free, open source, runs locally). Use it whenever a task needs the content of a web page, a whole website or docs section, a PDF, a scanned page or a photo of text, or a web search with the pages' full text. Scrape one URL, crawl a site, map a site's URLs, search the web, or OCR images and scans. Every result carries a trust score, an AI-use verdict (robots.txt, TDM opt-outs, license) and source locations.
---

# gleanly: web pages, sites, PDFs and scans to Markdown

gleanly is a Python library and command line tool. It runs on this machine: no API key,
no account, no per-page cost.

## Setup (once)

```bash
gleanly --version || pip install "gleanly[pdf,ocr]"
```

- `[pdf]` reads PDFs, `[ocr]` reads images and scanned pages (pip only, no other program).
- Optional: `pip install "gleanly[browser]" && playwright install chromium` for pages that
  only show their text after JavaScript runs. gleanly uses it only when plain fetching
  fails.

If your assistant supports MCP, `pip install "gleanly[mcp]"` and add `gleanly mcp` as a
server instead: the same load, crawl, map and search become tools (see the README).

## Pick the command

| Task | Command |
| --- | --- |
| Read one page, PDF, image or local file | `gleanly load SOURCE` |
| Read many pages of a site or docs section | `gleanly crawl URL -n 50 -o OUT_DIR/` |
| List a site's pages (no content) | `gleanly map URL` |
| Find pages about something, with their text | `gleanly search "QUERY" -n 5` |

### load: one page or file

```bash
gleanly load https://example.com/article              # Markdown to stdout
gleanly load https://example.com/article -o page.json # full result: quality, compliance, links
gleanly load report.pdf -o report.md
gleanly load scan.jpg --ocr-lang hin                  # name the language if known
gleanly load https://example.com --full-page          # menus, sidebars, footer too
```

Main content only is the default (article, docs body, product), which is what most tasks
want. Use `--full-page` when navigation or footer text matters (e.g. contact details).

### crawl: a whole site or section

```bash
gleanly crawl https://docs.example.com/guide/ -n 50 -o guide/
gleanly crawl https://docs.example.com/ --entire-site -n 200 -o site.jsonl
gleanly crawl https://blog.example.com/ --include "^/2025/" --exclude "/tag/" -o posts/
```

- Stays inside the start URL's section (`/guide/...`) unless `--entire-site`.
- `-n` caps pages (default 50), `-d` caps link depth (default 3).
- A folder output gets one `.md` per page plus `index.jsonl` (url, file, title, words,
  quality, ai_use): read `index.jsonl` first, then only the files you need.
- Uses the site's sitemaps too (`--sitemap skip` to not, `--sitemap only` for exactly the
  sitemap's pages).
- Progress and failures go to stderr; pages that failed are listed with the reason.

### map: list URLs first

```bash
gleanly map https://docs.example.com                  # every page the site lists
gleanly map https://docs.example.com --search install # URLs containing "install"
```

Use map to choose pages, then `load` them one by one or `crawl --include` a part.

### search

```bash
gleanly search "tide pool animals" -n 5
gleanly search "QUERY" --exclude-disallowed -f json -o results.json
```

Wikipedia works without setup. More engines when configured by the user: Brave Search
(`BRAVE_API_KEY`) or their own SearXNG (`SEARXNG_URL`). Never ask for or invent keys.

## Python

```python
from gleanly import load, crawl, map_site, search

doc = load("https://example.com/article")
doc.markdown, doc.quality.score, doc.compliance.ai_use, doc.links
site = crawl("https://docs.example.com/guide/", limit=30)
urls = map_site("https://docs.example.com").urls
```

Async: `aload`, `acrawl`, `aiter_crawl` (pages as they arrive), `amap`, `asearch`.

## Reading the result

- `quality.score` (0-1): how much to trust the extraction. Below ~0.5, read
  `quality.warnings` and say the text may be incomplete.
- `compliance.ai_use`: `allowed`, `disallowed` or `unclear`, with `evidence`. If the user
  wants data to train or fine-tune a model, keep only `allowed` pages (or ask), and say
  this is evidence, not legal advice.
- `blocks[].provenance`: where each block came from (URL + DOM path, PDF page + box). Use
  it to cite sources precisely.
- OCR results carry `quality.ocr_confidence`; low values mean a hard scan: say so.

## When something fails

gleanly fetches honestly: it names itself, follows robots.txt and spaces requests per
site. It does not get around blocks, logins, paywalls or CAPTCHAs, and you must not try
to either.

- `robots.txt does not allow ...`: the site opted out. Tell the user. Only use
  `--ignore-robots` if the user says they have the site owner's permission.
- `HTTP 403` / `429`: the site refused or rate-limited. Report it; for 429 wait and retry
  later with a larger `--min-delay`. Do not retry in a loop.
- Little or no text from a JavaScript-heavy site: install the `[browser]` extra (see
  Setup) or try `--browser always`.
- Scanned PDF without OCR text: install `[ocr]`.

## Good habits

- Crawl the smallest section that answers the task, with a page limit.
- Prefer `-o` to a folder for more than a few pages, then read only what you need.
- Quote and cite with the page URL; mention low quality scores and `unclear` AI use.
