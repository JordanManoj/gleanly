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
| `doc.metadata.product` | on shop pages: name, brand, price, availability, sizes, codes and rating, from the page's schema.org data (also shown as a facts table at the top) |
| `doc.metadata.recipe` | on recipe pages: name, servings, times, ingredients and method steps, from the page's schema.org data (added to the Markdown when the page text missed them) |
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
   (default), `"never"` or `"always"`. It reads the page as a reader would: it scrolls
   down a screen at a time (lazy-loaded sections) and presses up to three "Load more"
   buttons, within 10 seconds.

4. **The Internet Archive**, only when the live page is blocked (403, 429), down (5xx)
   or unreachable: gleanly loads the Wayback Machine's latest copy, warns that it may be
   out of date, and names the snapshot in `doc.fetch_trace.archived_from`. Turn it off
   with `archive="never"` (`--no-archive`).

gleanly never works round a refusal: when robots.txt says no, it stops before any fetch
(the archive is not asked either), and a page that is gone (404) or withheld for legal
reasons (451) stays an error. Every error explains itself and carries the same trace.

## Options

Every option can be passed to `load()` directly:

```python
load(url, only_main_content=False)  # whole visible page: menus, sidebars, footer
load(url, include_comments=True)  # keep reader comments (off by default)
load(url, include_references=True)  # keep footnote lists (the sources cited; off by default)
load(url, browser="never", timeout=10)
load(url, min_delay=2.0)  # seconds between requests to one site
load(url, archive="never")  # fail instead of using the Internet Archive's copy
```

On the command line: `--full-page`, `--comments`, `--references`, `--browser`,
`--timeout`, `--no-archive`.

## Accuracy

Main-content extraction is measured against human-labelled pages from eight public
datasets: see [Benchmarks](../benchmarks.md).
