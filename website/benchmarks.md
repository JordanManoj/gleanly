# Benchmarks

Every number here is measured on public, labelled data, with the choices made on one part
of it and the score reported on a held-out part that was not used while building. Every
number can be re-run with one command
([how](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md#reproduce-the-readme-numbers)).

## Web pages: main content

Text F1 between the extracted text and human labels of each page's main content (higher
is better).

**Against Firecrawl**, on the same saved pages (89 held-out pages from 8 datasets):

| | Text F1 | Precision |
| --- | --- | --- |
| **gleanly** | **0.921** | 0.95 |
| trafilatura | 0.935 | |
| readability | 0.911 | |
| Firecrawl | 0.733 | 0.64 |

Firecrawl's lower score comes mostly from keeping menus, ads and footers. This compares
text extraction only: Firecrawl's hosted browser and proxies are not part of the test.

**Against trafilatura**, the strongest open extractor, on all eight datasets' held-out
pages (about 1,300), with reader comments set the same way for both:

| | gleanly | trafilatura |
| --- | --- | --- |
| comments off (gleanly's default) | **0.904** | 0.902 |
| comments on (trafilatura's default) | 0.909 | **0.910** |
| time per page | **27 ms** | 36 ms |

Level on accuracy and about 1.4x faster. Closing the remaining gap is the current work.

**Today's pages**, labelled by their publishers: 202 current pages (Wikipedia in 7
languages, MDN, Kubernetes docs, the Go blog), each scored against the publisher's own
plain text or Markdown source. Held-out pages (69):

| | gleanly | trafilatura | readability |
| --- | --- | --- | --- |
| F1 | **0.833** | 0.766 | 0.761 |
| F1, footnote lists kept | 0.764 | | |

Most of the lead comes from footnote and reference lists, which the publishers' own text
leaves out and gleanly leaves out by default since 0.1.0a12 (`include_references=True`
keeps them). Speed is about the same as trafilatura on these pages.

**Recipe and shop pages**, keyed by the recipe or product text the publisher declares in
schema.org data and the page visibly shows: 291 pages. Share of that text captured
(recall):

| | gleanly | gleanly, page text only | trafilatura | readability |
| --- | --- | --- | --- | --- |
| recipes, 18 held-out sites (143) | **0.997** | **0.952** | 0.917 | 0.720 |
| recipes, 11 sites used in tuning (88) | **0.999** | **0.970** | 0.927 | 0.592 |
| product pages, 4 held-out shops (25) | **1.000** | 0.967 | 0.971 | 0.843 |
| product pages, 6 shops used in tuning (35) | **0.998** | **0.982** | 0.926 | 0.737 |

"gleanly" is what `load()` returns: it adds the recipe from the page's schema.org data
when the page text lacks it, so its lead there is partly by design. "Page text only" uses
that data just to find where the page shows the recipe or description; the text kept is
the page's own. On that measure gleanly is ahead on unseen recipe sites and level on
unseen shops.
[Details](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md)

**Extraction confidence:** gleanly's own confidence separates good from bad extractions
with an AUROC of 0.82 on held-out pages, so weak pages can be filtered out automatically.

## Search

Answer found in the top results for short fact questions from
[SimpleQA](https://github.com/openai/simple-evals) (MIT licence), 100 held-out questions,
keyless (Wikipedia backend):

| | Top 1 | Top 3 | Top 5 |
| --- | --- | --- | --- |
| before (whole question sent) | 22% | 29% | 31% |
| **now (names and numbers sent)** | **46%** | **60%** | **65%** |

The query rewrite was chosen among four on separate tuning questions. This measures
retrieval (is the answer in the loaded pages), not a written answer. A comparison with
paid search APIs comes next.

## OCR on real scans

glyphly, with no language named, against Tesseract 5.5 with its best models and the
language named, on 366 proofread Wikisource scans in 34 languages (median character
error per language):

| | Languages |
| --- | --- |
| glyphly better | **17** |
| even (within one point) | 10 |
| Tesseract better | 7 |

Mean of the per-language median character error: glyphly 14.4%, Tesseract 18.6%. For
example Hebrew 23% vs 61%. Details on the [glyphly page](glyphly.md).

## Limits

- The labelled web pages are news, blogs, forums, wikis and older pages; there is no
  documentation, shop or recent non-English set yet.
- The search benchmark checks whether the answer appears in the results, which can miss a
  paraphrase and can count a passing mention, equally for every engine.
- Real-scan OCR uses about a dozen pages per language: enough to rank the engines, not
  to give exact error rates.

Full method and every intermediate result:
[bench/README.md](https://github.com/JordanManoj/gleanly/blob/main/bench/README.md).
