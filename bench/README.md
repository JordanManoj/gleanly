# Extraction benchmark

Measures how well each extractor recovers the main article text of a web page.

```bash
uv sync --group bench                      # installs baseline extractors
uv run python -m bench.run                 # all extractors, the Scrapinghub article set
uv run python -m bench.run -d all --split test   # all 8 datasets, held-out pages
uv run python -m bench.run -e gleanly --worst 10 --save
uv run python -m bench.confidence --split test   # does extraction_confidence predict F1?
```

The dataset is downloaded on first use into `bench/data/` (git-ignored; the pages are
third-party content). `--save` writes per-page scores to `bench/results/`.

## Reproduce the README numbers

Each headline number has one command, and `uv run python -m bench all` runs them all in
turn (`python -m bench list` shows what will run and what each needs; a benchmark whose
key or program is missing is skipped with the reason). Datasets download on first use into
`bench/data/` (git-ignored, third-party pages); nothing else is needed but
`uv sync --group bench`.

| README number | Command |
| --- | --- |
| Main-content F1 on all 8 datasets, held-out pages (comments off: gleanly 0.904, trafilatura 0.902; comments on: 0.909 vs 0.910) | `uv run python -m bench.run -d all --split test` |
| Against Firecrawl, 89 held-out pages (gleanly 0.921, Firecrawl 0.733) | `uv run python -m bench.firecrawl --per-dataset 15` (needs your own `FIRECRAWL_API_KEY`; about 89 credits, cached after the first run) |
| Extraction confidence spots bad pages (AUROC 0.82) | `uv run python -m bench.confidence --split test` |
| OCR on generated pages, held-out | `uv run python -m bench.ocr --split test` |
| Modern pages labelled by their publishers, held-out (gleanly 0.833, trafilatura 0.766; footnotes kept: 0.764) | `uv run python -m bench.modern build`, then `uv run python -m bench.modern run --split test` |
| Search: answer in the top 5 results, keyless (Wikipedia), 100 held-out SimpleQA questions (65%) | `uv run python -m bench.search --split test -n 100` |
| OCR on real scans, glyphly vs Tesseract (34 languages) | in the glyphly repo: `uv run python -m bench.real fetch`, then `uv run python -m bench.real run --split all -v glyphly-auto,tesseract` (Tesseract 5.5 with its best models must be installed) |

Firecrawl's answers are not shipped (they contain third-party page text), so that row needs a
key; every other row runs offline after the download.

## Metric

Bag-of-words comparison between extracted text and the hand-checked article body:

- **precision**: share of extracted words that belong to the article (low = boilerplate leaked in)
- **recall**: share of the article that was extracted (low = content lost)
- **F1**: harmonic mean, averaged over pages; `F1<0.5` counts badly failed pages

## Tuning discipline

Pages are split by a hash of their id into **dev** (~2/3, used for tuning) and **test**
(~1/3, held out). Every heuristic is tuned on `--split dev` only and kept only if it raises
the dev score. Report `--split test`: those pages never influenced a decision.

## Results: Zyte article-extraction-benchmark (181 pages)

Held-out **test** split (60 pages, never used for tuning), 2026-11-19:

| Extractor | F1 | median | precision | recall | F1<0.5 | ms/page |
| --- | --- | --- | --- | --- | --- | --- |
| **gleanly** | **0.946** | **0.990** | 0.938 | 0.968 | 2 | 14 |
| trafilatura 2.3.1 | 0.943 | 0.988 | 0.923 | 0.992 | 2 | 34 |
| readability-lxml 0.9 | 0.955 | 0.984 | 0.945 | 0.972 | 1 | 36 |

All 181 pages:

| Extractor | F1 | median | precision | recall | F1<0.5 | ms/page |
| --- | --- | --- | --- | --- | --- | --- |
| gleanly, before benchmark work | 0.778 | 0.911 | 0.753 | 0.870 | 28 | 11 |
| **gleanly, now** | **0.958** | **0.987** | 0.942 | 0.982 | 2 | 15 |
| trafilatura 2.3.1 | 0.948 | 0.987 | 0.933 | 0.983 | 4 | 30 |
| readability-lxml 0.9 | 0.958 | 0.984 | 0.942 | 0.981 | 1 | 33 |

### What changed (each step kept only because the dev score rose)

| Step | dev F1 |
| --- | --- |
| Start | 0.778 (all pages) |
| Class/id names weighed against how much prose an element holds; content words win | |
| Whole-page `<form>` (ASP.NET) kept; `<div>` text counts as paragraphs | |
| Link-heavy strips (related stories, share bars) pruned unless they hold prose | 0.913 |
| Scored container choice (length, commas, tag/class priors, link density) + sibling merge | 0.929 |
| Nested image links stripped correctly in plain text | 0.934 |
| Captions, credits, bylines, datelines dropped (bylines/dates stay in `metadata`) | 0.948 |
| Look-alike cousin merge for articles split across repeated containers (NYT, Wired) | 0.963 |

Tried and **rejected** (no dev gain): widening to an ancestor with more prose; voting
between extractors; switching to trafilatura when the two disagree; trimming leading and
trailing blocks that the independent check does not support (+0.001, noise).

### Agreement as a confidence signal

When gleanly and trafilatura agree, gleanly is almost always right; when they disagree,
it is wrong more often (dev split, quartiles of gleanly-vs-trafilatura F1):

| Agreement | gleanly F1 |
| --- | --- |
| lowest quarter (0.84) | 0.925 |
| 2nd (0.98) | 0.965 |
| 3rd (0.99) | 0.982 |
| top quarter (1.00) | 0.978 |

This is the basis for gleanly's extraction-confidence signal.

## Extraction confidence (`QualityReport.extraction_confidence`, `Block.support`)

A second extractor that shares nothing with the main one (it classifies every text block
by length, link density, sentence punctuation and its neighbours, and ignores class names
and the chosen container) re-reads the page. `Block.support` is the share of a block's
words it also kept; `extraction_confidence` is the same over the whole document. Tables,
code and images are not judged. No extra dependency, ~10 ms per page.

Measured with `bench.confidence` (does confidence rank pages by their actual F1?):

| Signal | dev Spearman | dev AUROC* | test Spearman | test AUROC* |
| --- | --- | --- | --- | --- |
| old trust score (no cross-check) | -0.07 | 0.61 | -0.09 | 0.45 |
| **gleanly `extraction_confidence`** | **0.60** | **0.72** | **0.38** | **0.73** |
| agreement with trafilatura (needs a second library) | 0.50 | 0.73 | 0.38 | 0.73 |
| trust score with the cross-check folded in | 0.30 | 0.72 | 0.09 | 0.58 |

\*AUROC = how well it separates failed pages (F1 < 0.9) from good ones; 0.5 is chance.

Held-out pages by confidence quartile: 0.888 / 0.928 / 0.985 / 0.977 mean F1. Pages under
the warning threshold (0.8) averaged F1 0.805 against 0.963 for the rest. The test split
has only 5 failed pages, so treat its numbers as rough. Combining our check with
trafilatura agreement reached AUROC 0.77 on dev; not adopted, to keep the core light.
(The table above is the first, support-only version; see the next section for v2.)

### v2: coverage, checked on all eight datasets (2026-11-20)

`uv run python -m bench.confidence -d all --split test`

Run on all eight datasets, the support-only confidence was weak (pooled dev AUROC 0.60,
Spearman 0.20). The reason: across WCEB most failures are **missed prose** (648 dev pages
with recall < 0.9 against 283 with precision < 0.9), and support only sees leaked
boilerplate. v2 adds the other side:

- `extraction_support`: share of the extracted words the second extractor also kept;
- `extraction_coverage`: share of the second extractor's *prose* blocks (long, few links,
  sentence punctuation) found in the extraction. Measuring coverage against all kept
  blocks instead raised false alarms on cookie notes and footers;
- `extraction_confidence = support x sqrt(coverage)`. Coverage is the noisier side, so it
  gets less weight; on dev, exponent 0.5 had the best average AUROC across datasets
  (0.795; 0 -> 0.597, 1 -> 0.789) and kept the Scrapinghub AUROC at 0.72.

Warning threshold 0.7 (chosen on dev). Held-out test split, 1,270 pages:

| dataset | pages | Spearman | AUROC | flagged | F1 flagged | F1 rest |
| --- | --- | --- | --- | --- | --- | --- |
| scrapinghub-aeb | 52 | 0.26 | 0.78 | 13% | 0.941 | 0.966 |
| wceb-cetd | 226 | 0.68 | 0.90 | 7% | 0.645 | 0.926 |
| wceb-cleaneval | 248 | 0.59 | 0.83 | 11% | 0.604 | 0.949 |
| wceb-cleanportaleval | 16 | 0.69 | 1.00 | 0% | - | 0.949 |
| wceb-dragnet | 429 | 0.57 | 0.81 | 29% | 0.638 | 0.932 |
| wceb-google-trends-2017 | 55 | 0.42 | 0.65 | 24% | 0.721 | 0.916 |
| wceb-l3s-gn1 | 210 | 0.28 | 0.72 | 18% | 0.893 | 0.952 |
| wceb-readability | 34 | 0.50 | 0.91 | 12% | 0.756 | 0.981 |
| **all pooled** | **1,270** | **0.52** | **0.82** | **18%** | **0.692** | **0.940** |

Held-out pages by confidence quartile: 0.735 / 0.915 / 0.957 / 0.973 mean F1. The warning
also says which side is weak ("may be missing" vs "boilerplate may have leaked in").
Dragnet is flagged most because its labels include reader comments that gleanly leaves
out: the coverage check sees them as missed prose, which is correct.

## Results: eight datasets (2026-11-20)

The Scrapinghub set plus the seven other datasets of the Web Content Extraction Benchmark
(Bevendorff et al., SIGIR 2023; `-d wceb`): about 3,900 pages of news, blogs, forums,
wikis, mixed 2007-era pages, Google Trends results and tricky markup. Same metric, same
dev/test split by page id. The WCEB data carries no license of its own, so it is
downloaded into `bench/data/wceb/` for local evaluation only.

Held-out **test** pages (never used for tuning), mean F1:

| Dataset | pages | gleanly | trafilatura 2.3.1 | readability-lxml 0.9 |
| --- | --- | --- | --- | --- |
| scrapinghub-aeb | 54 | 0.947 | 0.943 | 0.955 |
| wceb-cetd | 227 | 0.905 | 0.928 | 0.909 |
| wceb-cleaneval | 261 | 0.890 | 0.900 | 0.874 |
| wceb-cleanportaleval | 16 | 0.949 | 0.948 | 0.952 |
| wceb-dragnet | 461 | 0.825 | 0.895 | 0.812 |
| wceb-google-trends-2017 | 64 | 0.834 | 0.838 | 0.789 |
| wceb-l3s-gn1 | 217 | 0.930 | 0.901 | 0.955 |
| wceb-readability | 39 | 0.936 | 0.929 | 0.956 |
| **macro average** | | **0.902** | **0.910** | **0.900** |
| macro without Dragnet | | 0.913 | 0.912 | 0.913 |

Dragnet's ground truth includes reader comments. Trafilatura extracts comments by default;
gleanly and Readability leave them out, which explains most of that gap (gleanly recall
0.81 vs 0.91 there). gleanly is the fastest of the three on every dataset (11-29 ms/page).

What changed this round (dev macro F1 over all eight datasets, 0.884 before):

| Step | dev macro F1 |
| --- | --- |
| A `<form>` is only skipped when small (search/login); whole-page ASP.NET forms are kept | 0.889 |
| A wrapper with a heading and prose is never a byline (WordPress `hentry ... author-admin`) | 0.889 (fixes a loss on the article set) |
| "promotion"/"promotional" count as boilerplate words | 0.889 |
| **Rescue:** if the main extractor finds <=150 words and the block classifier finds many times more, use the block classifier (`quality.extractor = "blocks"`, with a warning) | **0.900** |

Rejected: rescue up to 300 words (hurt the article set).

## Closing in on trafilatura (2026-12-06)

Tuned on the dev split only; each change kept because dev macro F1 rose or stayed level
with no dataset worse:

| Change | dev macro |
| --- | --- |
| Start (0.1.0a6) | 0.901 |
| One item of a list (an FAQ answer) is no longer taken for the whole content: when other items of the list also hold text, the list is the container | 0.901 (CETD: one failed page fixed) |
| Text inside skipped elements (a `<select>`'s options) no longer votes for a container | 0.901 |
| Cookie and privacy notices ("We use cookies to ...") are never content, in both extractors | 0.901 (Google Trends precision 0.840 -> 0.848) |
| Pages of data tables (scores, prices) with nearly no prose keep their tables as Markdown | **0.902** (Google Trends 0.782 -> 0.790, CleanEval 0.898 -> 0.901) |

Held-out (test split), all eight datasets:

| | gleanly | gleanly + comments | trafilatura | readability |
| --- | --- | --- | --- | --- |
| macro F1 | 0.904 (was 0.903) | 0.908 | 0.910 | 0.900 |
| macro F1 without Dragnet | **0.915** | 0.909 | 0.912 | 0.913 |

The remaining gap is Dragnet, whose labels include reader comments (trafilatura keeps
comments by default; gleanly with `include_comments=True` scores 0.901 there against
trafilatura's 0.895). Comments stay off by default because they cost every dataset whose
labels leave them out (Zyte, CleanPortalEval, L3S, Readability).

## Like for like with trafilatura, and broken HTML repaired (2026-12-17)

Trafilatura keeps reader comments by default and gleanly leaves them out, so the bench now
runs both settings of both tools (`trafilatura-no-comments` is trafilatura with
`include_comments=False`). One fix this round: libxml2 mis-nests two kinds of broken page
that browsers display fine (an unknown tag in `<head>` keeps the whole page in `<head>`; a
page that ends and starts again leaves several `<body>`s side by side), so `parse_html` now
repairs the tree the way a browser would. 58 of the ~3,975 pages have such a tree; on dev
L3S rose 0.917 -> 0.922, no dataset worse.

Held-out (test split), all eight datasets:

| | gleanly | trafilatura 2.3.1 |
| --- | --- | --- |
| comments off (gleanly's default) | **0.904** | 0.902 |
| comments on (trafilatura's default) | 0.908 | **0.910** |
| ms/page (comments off) | **27** | 36 |

Level on accuracy, about 1.4x faster. Where trafilatura still leads, comments off:
Zyte articles (0.940 vs 0.962), Google Trends (0.838 vs 0.850), Readability (0.929 vs 0.934).
Where gleanly leads: L3S (0.941 vs 0.917), CleanPortalEval, Dragnet, CETD (without comments).
On dev, if gleanly could always pick the better of its two extractors (container scoring vs
the block classifier) it would reach 0.928 macro: whole-page selectors trained on dev
(leave-one-dataset-out) did not find it without costing the Zyte set, so the gap lies in
choosing and extending the container, page by page.

## Modern pages, labelled by their publishers (`bench/modern.py`, 2026-12-17)

The eight datasets above are 2007-2018 snapshots. This set is today's pages, and its answer
key comes from the publishers, not from us: Wikipedia's own plain-text extract (7
languages: en, de, hi, ml, he, ar, ru), and the Markdown source of MDN docs, Kubernetes docs
and Go blog posts. Pages are picked by a fixed hash from each site's own index (sitemap,
blog index, Wikipedia's random list); a page whose key is under 80% visible on it is
dropped as a mismatch. 202 pages; the URLs are in `bench/modern_pages.json`, the pages and
keys download into `bench/data/modern/` (`python -m bench.modern build`). Structured-data
keys (JSON-LD `articleBody`) were tried first: current news sites no longer publish them.

| held-out (69 pages) | gleanly | trafilatura | readability |
| --- | --- | --- | --- |
| Go blog | **0.984** | 0.970 | 0.983 |
| Kubernetes docs | 0.851 | 0.850 | **0.857** |
| MDN docs | 0.862 | **0.869** | 0.703 |
| Wikipedia (7 languages, macro) | 0.706 | 0.709 | **0.724** |
| macro over the 10 groups | 0.764 | **0.766** | 0.761 |
| time per page | **~50 ms** | ~90 ms | ~100+ ms |

Dev (133 pages): gleanly 0.822, trafilatura 0.827, readability 0.772. Level with
trafilatura on today's pages and about twice as fast. Tuned this round on dev: modern
Wikipedia wraps every section in its own class-less `<section>`, and gleanly kept only the
biggest; the series rule now covers `<section>`/`<article>` siblings (dev Hebrew 0.774 ->
0.804, Hindi 0.895 -> 0.905; the older datasets unchanged).

List pages (same day): a list whose items carry words or dates of their own beside their
links ("King: Dunama I (1080-1133)") is content, not a menu; footnote and external-link
lists do not count. One German list page 0.01 -> 0.96; dev German Wikipedia 0.736 -> 0.830,
dev modern macro 0.822 -> 0.832 (trafilatura 0.827); older datasets dev 0.904 (unchanged),
held-out 0.905. The held-out modern split has no list page, so it stays at 0.764. It also
fixed nested sub-items that were dropped when they were short.

Login and paywall overlays (same day): login, signin, signup, registration, paywall and
overlay joined the boilerplate class words; dev Google Trends 0.792 -> 0.799, nothing else
moved (held-out unchanged, 0.905). Tried and dropped: keeping a sibling of the chosen
container when its prose sits too deep to vote (product feature copy, recipe methods); it
did not help Google Trends and cost CleanPortalEval 0.967 -> 0.949.

## Recipe and shop pages (`bench/structured.py`, 2026-12-18)

Recipe and shop pages are where main-content extractors fail most: the recipe card or the
product copy sits apart from the story or the reviews. The key is the publisher's own
schema.org text (a `Recipe`'s ingredients and steps, a `Product`'s description), keeping
only the lines the page shows: at least half of a line's 4-word runs must appear, in order,
in the page's visible text (shared words alone are not enough; one shop uses its
description's words in other sentences, and its pages were dropped). Score: recall of the
key's words (the key is part of the content, so precision is not measured), with the
median output length beside it. Pages picked by hash from each site's sitemap, robots.txt
respected: 48 recipes from six sites (BBC Good Food, Budget Bytes, Minimalist Baker, Love
and Lemons, RecipeTin Eats, Marmiton) and 35 product pages from six shops (Gymshark, IKEA,
Ruggable, Adafruit, Halfords, HEMA). Of 36 shops tried, the rest had no schema.org
product, refused or failed the fetch, or had too short a description (the build prints
the reasons per site).

Updated 2026-12-20: sixteen more recipe sites were added after all tuning and never looked
at; ten published usable recipe data (80 pages: Jamie Oliver, CuisineAZ, Lecker, Natasha's
Kitchen, Pinch of Yum, Sally's Baking Addiction, Gimme Some Oven, Hebbar's Kitchen,
Skinnytaste, Spend With Pennies; Smitten Kitchen, King Arthur, Maangchi, Just One
Cookbook, Taste and Kwestia Smaku gave none). Results are reported apart for sites looked
at while tuning (`TUNED_ON`) and these held-out ones.

A furniture check was added as a precision measure: the share of the output's words on
lines shown only in what the page itself marks as navigation, header, footer or sidebar
(HTML5 elements outside `main`/`article`, or ARIA roles), never judged by class names, so
gleanly's own rules play no part. It is a lower bound: most of these sites do not mark
their furniture that way, so it reads 0 for almost every extractor and page.

| recall / furniture (median words) | gleanly + data | gleanly, page only | trafilatura | readability |
| --- | --- | --- | --- | --- |
| recipes, tuned on (48, 6 sites) | **1.000** / 0 (838) | 0.896 / 0 (838) | 0.929 / 0 (1194) | 0.734 / 0 (680) |
| recipes, held out (80, 10 sites) | **0.998** / 0 (897) | 0.822 / 0 (897) | 0.970 / 0 (812) | 0.734 / 0 (750) |
| product pages, tuned on (35, 6 shops) | **0.998** / 0.048 (219) | 0.904 / 0.062 (158) | 0.926 / 0 (326) | 0.737 / 0 (163) |

Held out, page only: the seven WordPress recipe-plugin sites are 0.994-1.000 for both
gleanly and trafilatura; gleanly loses on the three others, Jamie Oliver 0.173 (trafilatura
0.911), CuisineAZ 0.282 (0.829) and Lecker 0.773 (0.989). With the data, all ten are
0.998. Furniture: on HEMA gleanly keeps the footer's newsletter box (0.272 of its words).
Both gaps are open and not yet looked at; a fix will need fresh held-out sites again.

Second round (2026-12-20), recipe sites outside WordPress. Before any change, twenty more
recipe sites were added and left unseen; six gave usable pages (Betty Bossi, Delish,
Food.com, Kotikokki, Olive, Taste of Home: 48 pages), the rest had no recipe data or
refused the fetch. Jamie Oliver, CuisineAZ and Lecker then became tuning sites (moved to `TUNED_ON`).
Found and changed:

- Jamie Oliver's method is a numbered list of plain `<li>` steps, which had no vote, so a
  sign-up form won. An item of a numbered list with at least 150 characters of its own
  text now votes like a paragraph, for the element holding its list. Allowing every list
  (`<ul>` too) cost held-out Malayalam Wikipedia 0.677 -> 0.624 and CleanEval 0.889 ->
  0.887, so it is limited to `<ol>`.
- CuisineAZ marks its ingredient and method sections `navigation_anchor_reference`: a
  place the page's menu jumps to, read as navigation. A class token holding "anchor" is
  no longer a boilerplate hint.
- Jamie Oliver's ingredients are one `<p>` per line in a `<div>`, five levels from the
  method: the ingredient-list rule now also takes a `<div>` of paragraphs and looks five
  levels up (six cost Lecker).
- Lecker was not fixed: its steps sit two wrappers deep and an image block whose class
  says "content" wins. Not voting with text inside a link (its teaser cards are links)
  made it worse (0.773 -> 0.278) and was dropped.

| page only, recall | before | after | trafilatura |
| --- | --- | --- | --- |
| Jamie Oliver (tuned) | 0.173 | **1.000** | 0.911 |
| CuisineAZ (tuned) | 0.282 | **1.000** | 0.829 |
| Lecker (tuned) | 0.773 | 0.773 | **0.989** |
| 13 held-out recipe sites (104 pages) | 0.869 | 0.875 | **0.938** |
| older datasets, held out | 0.905 | 0.905 | 0.902 |
| modern pages, held out | 0.764 | 0.764 | 0.766 |

On the held-out recipe sites the changes barely carry over (+0.006: Food.com 0.291 ->
0.428, Delish 0.931 -> 0.883). gleanly from the page alone stays behind there, most on
Food.com (0.428 vs 0.978) and Betty Bossi (0.499 vs 0.914). With the page's recipe data
(what `load()` returns) every group is 0.998-0.999. Every site in this benchmark
publishes recipe data by construction, so the page-only number matters for sites that
publish none, which this set cannot include.

"gleanly + data" is what `load()` returns: it reads the same schema.org data, so its lead
is partly by design. Page only, per shop: Ruggable, Adafruit, Halfords and HEMA (shops not
looked at while tuning) gleanly 0.999, trafilatura 0.964; Gymshark 0.754 (0.829); IKEA
0.322 (0.975), the gap left.

Tuned on Gymshark (the first ten shop pages): its description sits in a tab apart from the
"designed for" box gleanly chose, and its pages are short, so the router took them for a
JavaScript app and switched to the app's embedded data. Now (1) a product description
declared in schema.org data and visible outside the chosen container brings its page box
along (the text and location are the page's own; the data only points to it), and (2) a
short page whose extraction holds that declared text is not taken for a JavaScript app.
Gymshark page-only 0.479 -> 0.754; no change on the other shops, on the eight older
datasets or on the modern pages (none declare a product).

Tuned on IKEA and Gymshark again (21 Dec): IKEA keeps its description in a tab panel the
page marks `hidden` until clicked, and Gymshark on some pages only in a slide-over sheet
opened by a "Description" button. Now a hidden `role="tabpanel"` counts as visible (one
click away; other hidden text is still dropped), the declared description's box replaces
a panel inside it that won the vote, and a description found only in a slide-over panel
is taken from there. Page only: IKEA 0.322 -> 1.000, Gymshark 0.754 -> 0.926; tuned shops
0.845 -> 0.987. No change on the eight older datasets or the modern pages. Before this
work, 40 more shops were picked as held-out (none looked at while tuning): only 3 shops
and one single page gave usable keys (most publish no schema.org product, a description
too short to test, or refuse the download). On those, gleanly and trafilatura both score
1.000 on the 3 shops, before and after; the held-out evidence for this change is thin.

Recipes, third round (21 Dec): tuned on Food.com and Betty Bossi, the two worst held-out
sites, after adding 20 fresh recipe sites as held out (7 gave usable keys: the rest
publish no recipe data or refuse the download). Food.com's recipe is short and its long
author bio won the vote; the fix is the product rule applied to recipes: the
ingredients and method declared in schema.org lead to their boxes on the page (probes
taken inside single lines, since ingredients are one per line). Page only, tuned sites
0.825 -> 0.970 (Food.com 0.43 -> 1.00, Betty Bossi 0.50 -> 0.98, Marmiton 0.52 -> 0.78,
Lecker 0.77 -> 0.94). Held out, 18 sites, looked at once: 0.910 -> 0.952, trafilatura
0.917. Worst held out: Archana's Kitchen 0.50 (trafilatura 0.80), Tudo Gostoso 0.85
(1.00). No change on the eight older datasets, the modern pages or the shops.

Recipes, page only, per site: Minimalist Baker, Budget Bytes, Love and Lemons and
RecipeTin Eats gleanly 0.997-1.000 (trafilatura 0.818-1.000); BBC Good Food 0.857 (0.941);
Marmiton 0.524 (0.823). Tuned on BBC Good Food, where the method list won the content vote
and its ingredient list, too short to vote, was dropped: a list beside the chosen container
whose items are mostly short and start with a quantity ("375g pastry", "½ lemon") is kept,
reading only the text a reader sees and not counting items that are whole links (a
headline list) or have no words (a rating's "1 2 3"). It uses no schema.org data, so it
also works on sites without any. BBC Good Food 0.617 -> 0.857; older datasets and modern
pages unchanged (dev, every dataset equal or better). Marmiton, kept aside as an unseen
check, did not move: every ingredient there is a whole link card, which looks like a link
list and is left as a known gap. With the data, a recipe list is now added whole unless 80%
of it is already on the page (was 50%): recipes 0.985 -> 1.000.

## Against Firecrawl (`bench/firecrawl.py`, 2026-12-05)

Firecrawl's `/v2/parse` endpoint read the same saved HTML as gleanly (no live-site drift),
main content only (`onlyMainContent: true`), on held-out pages: 15 per dataset from all
eight datasets; 89 of the 120 got an answer (31 failed with API errors and are left out for
every tool). Every output was turned into plain text the same way (Markdown links reduced
to their text) and scored with token F1 against the human labels.

| Dataset | Firecrawl | **gleanly** | trafilatura | readability |
| --- | --- | --- | --- | --- |
| Zyte AEB | 0.654 | 0.965 | 0.992 | 0.973 |
| CETD | 0.777 | 0.924 | 0.953 | 0.932 |
| CleanEval | 0.914 | 0.893 | 0.877 | 0.911 |
| CleanPortalEval | 0.683 | 0.967 | 0.947 | 0.952 |
| Dragnet | 0.488 | 0.899 | 0.930 | 0.828 |
| Google Trends 2017 | 0.828 | 0.929 | 0.925 | 0.861 |
| L3S-GN1 | 0.671 | 0.949 | 0.938 | 0.957 |
| Readability | 0.851 | 0.841 | 0.918 | 0.877 |
| **Macro F1** | **0.733** | **0.921** | **0.935** | **0.911** |

| Tool | precision | recall | pages with F1 < 0.5 |
| --- | --- | --- | --- |
| Firecrawl | 0.641 | 0.944 | 10 of 89 |
| gleanly | 0.950 | 0.919 | 4 |
| trafilatura | 0.952 | 0.934 | 1 |
| readability | 0.953 | 0.898 | 5 |

Firecrawl finds nearly all the article text (recall 0.94) but keeps much that is not
article: menus, "skip to main" links, ads, sidebars and footers (precision 0.64). Stripping
every link and image URL from its Markdown lifts it only to 0.749. On a few pages it
returned the page furniture and lost the article (recall 0.02). gleanly is 0.19 ahead;
trafilatura stays 0.014 ahead of gleanly on these pages (as on the full held-out set).

Limits: 89 pages; text F1 only (not table or code formatting); the parse endpoint, not
Firecrawl's live scraper, so JavaScript rendering and its proxies (which reach sites that
block automated clients, something gleanly deliberately does not do) are not measured.
Reproduce: set `FIRECRAWL_API_KEY`, then `uv run python -m bench.firecrawl --save`; answers
are cached in `bench/data/firecrawl/`, so `--offline` re-scores without credits.

## Limits of this dataset

- Scrapinghub: 181 English-heavy news/blog pages. The WCEB sets broaden this, but there is
  still no docs, shop or recent non-English set.
- CETD and CleanPortalEval have many pages per site, so **cross-page template learning**
  can now be measured (`Page.site`).
- The ground truth excludes captions and bylines, so the benchmark rewards dropping them.

## Optional comments (`include_comments=True`, 2026-11-20)

Comment sections are found by class/id (`comments`, `disqus`, ...), excluding ones that
wrap the article (WordPress `<body class="comments-open">`) or are already extracted; inside
them only blocks the block classifier labels as prose are kept, and forms are skipped.
Datasets disagree on whether comments are content, so it is opt-in. Held-out test split
(`-e gleanly,gleanly-comments,trafilatura,readability`):

| dataset | gleanly | gleanly + comments | trafilatura | readability |
| --- | --- | --- | --- | --- |
| scrapinghub-aeb | 0.947 | 0.936 | 0.943 | 0.955 |
| wceb-cetd | 0.905 | **0.934** | 0.928 | 0.909 |
| wceb-cleaneval | 0.890 | 0.896 | 0.900 | 0.874 |
| wceb-cleanportaleval | 0.949 | 0.926 | 0.948 | 0.952 |
| wceb-dragnet | 0.825 | **0.901** | 0.895 | 0.812 |
| wceb-google-trends-2017 | 0.834 | 0.821 | 0.838 | 0.789 |
| wceb-l3s-gn1 | 0.930 | 0.924 | 0.901 | 0.955 |
| wceb-readability | 0.936 | 0.926 | 0.929 | 0.956 |
| macro | 0.902 | 0.908 | 0.910 | 0.900 |

With the setting that matches each dataset's labelling, gleanly averages 0.916.

## Cross-page template learning: tried, not adopted (2026-11-20)

Tested on CETD and CleanPortalEval, the two datasets with many pages per site (sibling
pages used for their HTML only, never their labels; dev pages scored):

| variant | CETD | CleanPortalEval |
| --- | --- | --- |
| gleanly (baseline) | 0.905 | 0.960 |
| drop extracted blocks that repeat on >= half of 3 siblings | 0.905 | 0.960 |
| only non-repeating prose blocks | 0.918 | 0.883 |
| baseline + non-repeating prose it missed | 0.849 | 0.817 |
| site-consistent container (majority vote of 5 siblings) | 0.905 (0 pages changed) | 0.960 |

Why there is no headroom: gleanly already picks the same container on nearly every page of
a site, and on these sites its precision is ~1.0 (Yahoo 1.000, BBC 0.995, Wiki 0.992).
Every remaining error is recall against liberal labels (share bars, "Related stories",
datelines, wiki navboxes), which template removal can only make worse. The +0.013 of the
"non-repeating prose" view on CETD is reader comments, which `include_comments` already
captures better (0.936). The datasets where gleanly leaks boilerplate (L3S, CleanEval) have
one page per site, so template learning cannot be measured there. Revisit with a dataset
of modern multi-page sites with precision failures.


## Real-world regression pages (2026-11-20)

`tests/test_realworld.py` runs four original pages that copy common layouts (news CMS,
docs generator, WordPress with comments, hosted shop) against stored Markdown. They exposed
three bugs the benchmarks did not, all fixed:

- the `<h1>` headline sitting just outside the article-body container was dropped;
- a lone "Edit" link at the edge of a docs page leaked in;
- WordPress `entry-meta` ("Posted on ...") was not treated as byline furniture.

Dev macro F1 stays 0.900. The headline fix moves Scrapinghub 0.963 -> 0.956 and Readability
0.937 -> 0.936 only because those two answer keys omit headlines (headline found in the key
on 0/84 and 3/31 affected pages, against 82-97% on the other six datasets, which go up).
Kept, because users expect the title in the text.

## OCR (`bench/ocr.py`, 2026-11-20)

`uv run python -m bench.ocr --split test`

Pages rendered from our own text (a fixed English word list, numbers, names,
punctuation) in 5 fonts, then degraded 8 ways: clean 300 dpi, fax 100 dpi, blur, noise,
3 degree skew, JPEG quality 10, faint print with a shadow, and a "phone photo" (tilt, blur,
shadow, JPEG). 9 texts: every third is held out (120 test images, 240 dev). Exact ground
truth, no third-party data. Metric: character / word error rate (CER / WER).

Held-out test split, plain Tesseract 5.5 vs gleanly's OCR:

| condition | plain Tesseract | gleanly |
| --- | --- | --- |
| clean 300 dpi | 2.28% | **0.00%** |
| fax 100 dpi | **0.08%** | 1.19% |
| blur | 6.29% | **4.18%** |
| noise | **0.07%** | 0.25% |
| skew 3 deg | **0.14%** | 0.17% |
| JPEG q10 | **0.02%** | 0.06% |
| faint print + shadow | 58.5% | **0.08%** |
| phone photo | 61.4% | **0.22%** |
| **mean CER** | 16.1% | **0.77%** |
| **mean WER** | 16.9% | **1.13%** |
| images under 1% CER | 71% | **96%** |
| time per image (4 in parallel) | 287 ms | 445 ms |

What changed (each step measured on dev before keeping it):

1. **Background flattening** (max filter + blur estimates the paper, which is subtracted):
   dev mean CER 16.6% -> 2.3%. Fixes shadows and faint print, Tesseract's worst cases.
2. **Text-size normalisation** to ~26 px lines, measured in narrow vertical strips:
   2.3% -> 1.4%. Wide fonts at 300 dpi no longer get split into fake columns. A first
   version measured across the full width and broke skewed pages (lines merge), hence the
   strips. Targets 18/22/32 px were worse.

Tried and dropped: a **layout self-check** (re-read as one column when lines come out
fragmented). It fixed the split-column pages but misfired on skewed pages and photos
(dev 1.4% -> 1.7%), and step 2 already fixes those pages.

Known costs: fax-quality text is upscaled about 2.4x, which costs ~1% CER there; and OCR
confidence ranks pages a little less sharply (Spearman with 1-CER 0.52 -> 0.39) because
far fewer pages fail. Blur is the largest remaining error (4.2%).

Also tried and dropped: **confidence-guided re-OCR** (lines under 0.80 confidence cropped,
enlarged 2x, sharpened, stacked and read again; a new reading kept only if clearly more
confident and of similar length). Dev CER 1.38% -> 1.37% at +20% time: the blur errors are
confident misreadings, so a confidence trigger rarely fires on them.

## PDF text layer vs OCR (2026-11-20)

Many PDFs carry a text layer that does not match the page: fonts with a wrong character
map extract as gibberish ("Uif" for "The"), and old scans carry poor invisible OCR. With
OCR available, gleanly checks pages whose text looks implausible (few word-like tokens,
almost no common function words, replacement/private-use characters) plus a sample of
`pdf_check_pages` (default 2) other pages. It compares the layer's words with OCR's:
support (layer words OCR also read), coverage (OCR words the layer has), agreement =
support x sqrt(coverage), the same form as the HTML cross-check. Below 0.5 agreement with
confident OCR (>= 0.6) the page's text is replaced by OCR and a warning names the page.
The agreement of the pages that keep their layer becomes the PDF's
`extraction_confidence`, so PDFs get a measured confidence like web pages.

Tested with generated PDFs (`tests/test_ocr.py`): a shifted character map and a scan with
a poor hidden OCR layer are both replaced; a correct layer is kept with confidence > 0.85.
There is no public, license-clean corpus of broken PDFs to benchmark this on yet.

### OCR against a strong open engine, and a hard suite (2026-11-21)

Goal: accuracy on par with the best paid OCR, free. So gleanly is now measured against
**RapidOCR** (PaddleOCR's PP-OCRv6 models on ONNX Runtime, Apache-2.0; bench group only),
not only against plain Tesseract.

Standard suite, held-out test split (120 images):

| | plain Tesseract | gleanly | RapidOCR |
| --- | --- | --- | --- |
| mean CER | 16.1% | **0.8%** | 5.1% |
| blur | 6.3% | 4.2% | **2.6%** |
| phone photo | 61.4% | **0.2%** | 1.8% |
| clean 300 dpi | 2.3% | **0.0%** | 9.5% (drops words in long lines of wide fonts) |
| time per image (4 parallel) | 0.36 s | 0.48 s | 2.5 s |
| Spearman(confidence, accuracy) | 0.52 | 0.38 | **0.78** |

A **hard suite** (`--suite hard`, `bench/ocr_hard.py`) adds small print, two columns, a
ruled table, white-on-dark text, colour, a perspective photo and a cheap scan. Its first
held-out run found two gleanly bugs (table 97.7% CER, white-on-dark 17.2%) where plain
Tesseract was fine; RapidOCR mixed the two columns (68.8%). Fixed:

- solid rows (table rules, borders) no longer count as text lines when measuring text size;
- mostly dark pages are inverted before clean-up;
- images are only shrunk, never enlarged (dev, both suites, 30 images per condition:
  mean CER 3.0% -> 1.3%; table 32.6% -> 0%). Open item: clean 300 dpi Courier pages read
  worse unscaled (1.8% -> 7.5%); a small enlargement cap (1.3-1.4x) is to be tested.

The held-out hard-suite numbers after these fixes are still to be measured (runs were
stopped by low memory on the development laptop).

Next idea: run both engines where it matters and cross-check them word by word (gleanly's
method for web pages and PDF text layers); RapidOCR's confidence is much better calibrated
and it is stronger on blur, Tesseract+clean-up is stronger elsewhere.

Follow-up (2026-11-22): shrink-only fixed tables but left clean 300 dpi Courier pages at
7.5% CER (split into fake columns). Enlarging up to 1.3x fixes those, but broke tables
again (3.7%). Final rule: **enlarge at most 1.3x, never on ruled pages** (horizontal rules
in several strips; detected on all 5 table fonts and none of the other 14 page types).
Dev, both suites, 15 types x 30 images:

| | shrink only | rule (1.3x, not on ruled pages) |
| --- | --- | --- |
| clean 300 dpi | 7.47% | **1.76%** |
| two columns | 0.33% | **0.14%** |
| cheap scan | 0.29% | **0.18%** |
| table | 0.00% | **0.00%** |
| phone photo | 0.34% | 0.35% |
| **mean (15 types)** | 1.27% | **0.84%** |

### Final held-out OCR results (2026-11-22)

Test split only (texts 2, 5 and 8; 5 fonts; 15 images per page type), final settings,
measured once. Plain Tesseract and RapidOCR figures are from the same test split.

| | plain Tesseract | RapidOCR | **gleanly** |
| --- | --- | --- | --- |
| standard suite (8 conditions), mean CER | 16.1% | 5.1% | **0.61%** |
| hard suite (7 cases), mean CER | 0.5% | 15.1% | **0.01%** |

Per page type (gleanly): every type below 0.3% CER except **blur (4.2%)**, the main
remaining weakness. Before this week's fixes gleanly's hard-suite CER was 16.5% (tables
97.7%, white-on-dark 17.2%). Caveat: these are generated pages; real scans (review item
Q2) and Docling/Marker/paid OCR (Q3) are not compared yet.


## Shop pages (`bench/shop.py`, 2026-11-22)

A real user's first test was a Nike product page: gleanly returned the story text and the
delivery terms of ten countries (35% repeated paragraphs) but no price, sizes or product
code; the score (0.67) contradicted its own low-confidence warning (0.18).

`bench/shop.py --fetch` saves product pages to `bench/data/shop/` (git-ignored, robots.txt
respected); `bench/shop.py` checks four facts per page, written down by hand from the page:
product name, price and a description sentence in the Markdown, and name + price +
currency in `metadata.product`.

| | facts found | Nike repeated paragraphs |
| --- | --- | --- |
| before (0.1.0a2) | 2/8 | 35% |
| after (schema.org facts, repeats once, visible-only framework text) | **8/8** | **0%** |

Only two shops so far: of eight tried, Bose, Decathlon and LEGO refuse an honest client
(403), Thomann's robots.txt disallows it, and three URLs no longer pointed at a product
page (a collection, a list of links, a maintenance page). The maintenance page scoring 0.69
became review item Q10; IKEA's text being mostly customer reviews became Q11.

### OCR without Tesseract: first measurement (2026-11-22)

Goal (maintainer decision): OCR that needs no separately installed program, at least as
accurate as today. First step: RapidOCR (PP-OCRv6 small, ONNX) with and without gleanly's
Tesseract-tuned clean-up. Standard suite, dev split, 240 images:

| | RapidOCR as is | + background flattening | + flattening + rescale (26 px) | (36 px) |
| --- | --- | --- | --- | --- |
| mean CER | **4.3%** | 6.7% | 6.6% | 6.6% |
| blur | **4.4%** | 16.5% | 15.1% | 16.4% |
| clean 300 dpi | 6.1% | 6.1% | 5.6% | 6.5% |
| Courier | **11.6%** | 16.6% | 16.6% | 16.6% |

The clean-up that cut Tesseract's errors by 25x makes this engine worse (it was tuned for
Tesseract's binarisation), and the engine as packaged stays far behind gleanly's current
pipeline (0.61% held-out). Its errors sit in long lines and wide fonts, where its text
detector drops words, not in character recognition. So Tesseract stays the default; the
no-Tesseract engine (its own project, `glyphly`) must first fix detection and then match
the current pipeline on held-out before it replaces anything.

## Search (`bench/search.py`, 2026-12-16)

Questions and answers: [SimpleQA](https://github.com/openai/simple-evals) (OpenAI, MIT
license), 4,326 short fact questions with one indisputable answer, written to test search.
A fixed hash-based third is held out (`--split test`); choices are made on `--split dev`.
A question counts as answered at k when the answer appears in the text of one of the top k
results (gleanly loads every hit, so the full page is searched); "tokens" also accepts all
answer words in any order. This is a retrieval measure: containment can miss a paraphrase
and can count an answer mentioned in passing, equally for every engine. Each engine's
answers are cached in `bench/data/search/<engine>/`, so a comparison costs one API call per
question per engine.

**Wikipedia query (keyless backend).** MediaWiki's search needs (almost) every word to
match, so a whole question returns few and off-target pages. Rewrites tried on 60 dev
questions (answer in top 1 / 3 / 5, tokens@5):

| Query sent to Wikipedia | @1 | @3 | @5 | tokens@5 | median s |
| --- | --- | --- | --- | --- | --- |
| the whole question (v0) | 0.150 | 0.217 | 0.250 | 0.350 | 3.8 |
| content words (stop words removed) | 0.250 | 0.333 | 0.383 | 0.467 | 5.4 |
| **names and numbers only** (`key_terms`) | **0.383** | **0.483** | **0.533** | 0.583 | 6.7 |
| all three, fused | 0.267 | 0.483 | 0.517 | 0.617 | 7.5 |

Adopted: names and numbers (simplest, best at 1 and 5). Held-out, 100 questions:

| | @1 | @3 | @5 | tokens@5 | median s |
| --- | --- | --- | --- | --- | --- |
| v0 (whole question) | 0.220 | 0.290 | 0.310 | 0.430 | 3.6 |
| **names and numbers** | **0.460** | **0.600** | **0.650** | **0.760** | 6.6 |

Slower because the better hits are longer pages. Next: the same benchmark for Brave /
SearXNG and Tavily (each needs your own key or instance).

**Ranking (which fetched page comes first).** `bench/search_tune.py` records every candidate
once (up to 20 per question, each loaded like `search()` does; 200 dev and 100 held-out
questions, cached in `bench/data/search/candidates/`), then compares rankings offline. The
pages are those of the day of recording (2026-12-24): Wikipedia's search drifts, so the
held-out v0 row below (0.61 at 5) differs from the 0.65 measured on 2026-12-16.

Grid on dev: weights for the fused rank, whole-page relevance (v0), the best 30- and 80-word
passage (query words close together; names and numbers count double), the title, and the
trust floor; 10 or 20 pages fetched. Adopted (ranking v1): 0.25 rank (as 1 / log2(1 +
position)), 0.5 page, 1 + 1 passages, 0.5 title, x (0.5 + 0.5 trust), 10 pages. Trust stays
in although it changes nothing here (every page is Wikipedia, scored alike): on the open web
it is the guard against low-quality pages. Fetching 20 pages instead of 10 added 2 points of
recall for twice the time, and was not adopted.

| answer in top k | dev @1 | @3 | @5 | held-out @1 | @3 | @5 |
| --- | --- | --- | --- | --- | --- | --- |
| Wikipedia's own order | 0.485 | 0.540 | 0.560 | 0.520 | 0.600 | 0.620 |
| ranking v0 | 0.440 | 0.555 | 0.590 | 0.460 | 0.580 | 0.610 |
| **ranking v1** | **0.520** | **0.575** | **0.595** | **0.550** | **0.630** | **0.640** |
| any of the 10 fetched pages (ceiling) | 0.600 | | | 0.640 | | |

v0 put the right page first less often than Wikipedia's own order: whole-page word overlap
favours long pages, which contain every common word somewhere. v1 reaches the ceiling at 5
on held-out questions; what remains is retrieval (for a third of the questions no fetched
page holds the answer), not ranking.

Tried, not adopted (2026-12-26): a local cross-encoder reranker on the same recorded
candidates (dev, 200 questions; each page scored by its best of 4 passages, mixed with v1).
`cross-encoder/ms-marco-MiniLM-L6-v2` (Apache-2.0, 91 MB ONNX): right page first 0.520 ->
0.530 at best, top 5 unchanged (0.595); alone it is worse (0.455). `mxbai-rerank-xsmall-v1`
(Apache-2.0, 87 MB int8): 0.520 -> 0.530, top 5 unchanged; alone 0.490. One or two
questions out of 200 is noise, for a model download and about half a second a page on a
laptop CPU, so the held-out questions were not spent on it. The gap at rank 1 (0.52 vs the
0.60 ceiling) is mostly pages that hold the answer without being about the question.

**Retrieval (which pages Wikipedia returns).** Of the 80 dev questions where no fetched page
held the answer, 29 got no page at all: the names-and-numbers query was too strict
("Martha Rosler 2006", "Udhampur Krimchi Temples Jammu" find nothing). Adopted: a query
ladder that fills up a short answer, first the names without the numbers, then the words
joined with OR (`query_ladder`). Also found: the API sometimes answers a quick series of
requests with an error; one retry after a pause fixes it (it had emptied 20 dev and 4
held-out questions of the recordings above). A cleaner name rule (no sentence-initial
words, content words when one name is left) was tried and dropped (dev recall 0.590 ->
0.565 alone, no gain inside the ladder).

Held out, both recorded the same day with the retry (`--tag base2 --first-query-only` vs
`--tag ladder2`, ranking v1):

| | answer in 10 pages | no page | @1 | @3 | @5 |
| --- | --- | --- | --- | --- | --- |
| first query only | 0.660 | 5 | 0.550 | 0.650 | 0.660 |
| **query ladder** | **0.690** | **0** | 0.550 | 0.630 | **0.670** |

Dev (200): answer in the 10 pages 0.590 -> 0.685 (same pages, fetched once and cached by
URL). The held-out gain is smaller than dev's; the @3 dip
is two questions.

