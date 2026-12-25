---
title: gleanly
hide:
  - navigation
  - toc
---

<div class="hero" markdown>

# Clean text for AI, from any page, site, PDF or scan

<p class="lead">gleanly turns web pages, whole sites, PDFs and scanned images into clean
Markdown, and tells you how far to trust it: a quality score, an AI-use verdict ("can I
use this for training?") and the source location of every block. Open source, one
<code>pip install</code>, runs on your machine with no API key.</p>

[Get started](start.md){ .md-button .md-button--primary }
[Benchmarks](benchmarks.md){ .md-button }
[GitHub](https://github.com/JordanManoj/gleanly){ .md-button }

</div>

```bash
pip install "gleanly[pdf,ocr]"
```

<div class="stats" markdown>
<div class="stat"><b>0.921</b><span>main-content text F1 on human-labelled pages; Firecrawl 0.733 on the same pages</span></div>
<div class="stat"><b>17 of 34</b><span>languages where glyphly, gleanly's OCR, beats Tesseract on real scans (Tesseract: 7)</span></div>
<div class="stat"><b>65%</b><span>fact questions answered in the top 5 search results, keyless (was 31%)</span></div>
<div class="stat"><b>0</b><span>API keys, servers or Docker needed</span></div>
</div>

![A news web page with menus, cookie banner and ads next to the clean Markdown gleanly extracts from it, with its quality score and AI-use verdict](assets/gleanly-before-after.png){ .shot }

## What it does

```python
from gleanly import load

doc = load("https://example.com/article")  # or "report.pdf", "scan.jpg"
doc.markdown  # clean Markdown, tables and code kept
doc.quality.score  # 0..1, comparable across web, PDF and OCR
doc.compliance.ai_use  # "allowed" | "disallowed" | "unclear", with evidence
doc.blocks[0].provenance  # where each block came from (DOM path, or page + box)
```

<div class="grid cards" markdown>

-   **Pages and whole sites**

    `load()` one page, `crawl()` a site or docs section through its links and sitemaps,
    `map_site()` to list its pages. [Guide](guide/web.md)

-   **PDFs and scans**

    Native PDFs with headings and lists; scanned pages and images read by glyphly, our own
    OCR, with nothing else to install. [Guide](guide/pdf-ocr.md)

-   **Search**

    Search the web through official APIs, load every hit and rank by relevance and trust.
    [Guide](guide/search.md)

-   **For AI agents**

    An MCP server for AI assistants, an agent skill, and LangChain and LlamaIndex loaders
    that carry the trust signals. [Guide](guide/ai.md)

</div>

## Why trust signals

Every extractor returns text. Few tell you whether the text is the page's real content,
whether the site allows AI use of it, or where each sentence came from. gleanly checks
its own work: an independent classifier cross-checks the extraction, the PDF text layer
is compared with OCR, and robots.txt, TDMRep and ai.txt opt-outs are read for every
page. [How it works](guide/trust.md)

## Ethical by design

gleanly identifies itself honestly, respects robots.txt, spaces its requests per site and
never evades blocks: no fake browsers, no CAPTCHA solving, no proxy rotation. When a site
says no, you get a clear explanation instead.

## Latest updates

- [gleanly 0.1.0a15: search finds the right page more often](updates/posts/2026-12-25-gleanly-0-1-0a15.md) (25 Dec 2026)
- [gleanly 0.1.0a14: a Docker image and ready-made n8n workflows](updates/posts/2026-12-24-gleanly-0-1-0a14.md) (24 Dec 2026)
- [gleanly 0.1.0a13: a local server that speaks Firecrawl and Tavily](updates/posts/2026-12-23-gleanly-0-1-0a13.md) (23 Dec 2026)
- [gleanly 0.1.0a12: footnotes off by default, recipes from the page](updates/posts/2026-12-22-gleanly-0-1-0a12.md) (22 Dec 2026)
- [gleanly 0.1.0a11: recipe sites, shop tabs and footnotes](updates/posts/2026-12-21-gleanly-0-1-0a11.md) (21 Dec 2026)
- [gleanly 0.1.0a10: whole recipes and product descriptions](updates/posts/2026-12-20-gleanly-0-1-0a10.md) (20 Dec 2026)
- [Keyless search finds the answer twice as often](updates/posts/2026-12-16-search-benchmark.md) (16 Dec 2026)
- [glyphly 0.2.0a12: Python 3.10 fix and per-script tests](updates/posts/2026-12-16-glyphly-0-2-0a12.md) (16 Dec 2026)
- [gleanly 0.1.0a9: fewer dead ends, more of the page](updates/posts/2026-12-18-gleanly-0-1-0a9.md) (18 Dec 2026)
- [gleanly 0.1.0a8: LangChain and LlamaIndex](updates/posts/2026-12-15-gleanly-0-1-0a8.md) (15 Dec 2026)
- [All updates](updates/index.md)
