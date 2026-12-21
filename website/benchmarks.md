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
| comments off (gleanly's default) | **0.905** | 0.902 |
| comments on (trafilatura's default) | 0.908 | **0.910** |
| time per page | **27 ms** | 36 ms |

Level on accuracy and about 1.4x faster. Closing the remaining gap is the current work.

**Today's pages**, labelled by their publishers: 202 current pages (Wikipedia in 7
languages, MDN, Kubernetes docs, the Go blog), each scored against the publisher's own
plain text or Markdown source. Held-out pages (69):

| | gleanly | trafilatura | readability |
| --- | --- | --- | --- |
| F1 | 0.764 | **0.766** | 0.761 |
| time per page | **~50 ms** | ~90 ms | ~100+ ms |

Level again, and about twice as fast.

**Recipe and shop pages**, keyed by the recipe or product text the publisher declares in
schema.org data and the page visibly shows: 236 pages. Share of that text captured
(recall):

| | gleanly | gleanly, page text only | trafilatura | readability |
| --- | --- | --- | --- | --- |
| recipes, 13 held-out sites (104) | **0.998** | 0.875 | 0.938 | 0.776 |
| recipes, 9 sites used in tuning (72) | **0.999** | 0.906 | 0.923 | 0.599 |
| product pages, 4 held-out shops (25) | **1.000** | 0.967 | 0.971 | 0.843 |
| product pages, 6 shops used in tuning (35) | **0.998** | **0.982** | 0.926 | 0.737 |

"gleanly" is what `load()` returns: it reads the same schema.org data, so its lead is
partly by design; it means you get the whole recipe or description whenever a site
publishes one. From the page text alone gleanly now leads on the shops it was tuned on
(IKEA and Gymshark fixed) and is level on unseen shops, but is still behind on recipes,
most on Food.com and Betty Bossi.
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
