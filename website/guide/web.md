# Web pages

```python
from gleanly import load

doc = load("https://example.com/article")
```

## What you get

| Field | What it holds |
| --- | --- |
| `doc.markdown` | the main content as Markdown: headings, lists, tables and code kept |
| `doc.blocks` | the same content as blocks (heading, paragraph, table, code, list), each with its `provenance` |
| `doc.metadata` | title, author, published and modified dates, language, description, site name, canonical URL and structured data |
| `doc.quality` | quality signals and a `score` from 0 to 1, with human-readable `warnings` |
| `doc.compliance` | robots.txt, AI-crawler opt-outs, TDMRep, ai.txt, licence, personal data and the `ai_use` verdict |
| `doc.fetch_trace` | every step of the fetch ladder that was tried, how long it took, and why it stopped |
| `doc.links` | the page's absolute links, in page order |

## The fetch ladder

gleanly tries legitimate routes, cheapest first:

1. **Plain HTTP**, with an honest User-Agent.
2. **Embedded data**: many pages carry their content as JSON-LD or `__NEXT_DATA__`, so
   JavaScript-built pages can often be read without a browser.
3. **A local browser** (`pip install "gleanly[browser]"`, then
   `playwright install chromium`), only when the page needs it: `browser="auto"`
   (default), `"never"` or `"always"`.

When a site refuses, gleanly stops and explains: the error carries the same trace.

## Options

Every option can be passed to `load()` directly:

```python
load(url, only_main_content=False)  # whole visible page: menus, sidebars, footer
load(url, include_comments=True)  # keep reader comments (off by default)
load(url, browser="never", timeout=10)
load(url, min_delay=2.0)  # seconds between requests to one site
```

On the command line: `--full-page`, `--comments`, `--browser`, `--timeout`.

## Accuracy

Main-content extraction is measured against human-labelled pages from eight public
datasets: see [Benchmarks](../benchmarks.md).
