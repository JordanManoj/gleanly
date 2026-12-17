# Trust, compliance, provenance

## Quality report and trust score

`doc.quality.score` (0 to 1) is comparable across web pages, PDFs and OCR. It is built
from signals you can read yourself: text density, link density, boilerplate ratio, how
the text was extracted, language, and, where they apply, OCR confidence and extraction
confidence. `doc.quality.warnings` says in plain words what looked wrong.

**Extraction confidence** comes from independent methods checking each other:

- On web pages, a separate block classifier re-reads the page. Its agreement with the
  extractor (`extraction_support`) and the prose it finds that was left out
  (`extraction_coverage`) give `extraction_confidence`. On held-out benchmark pages it
  separates good from bad extractions with an AUROC of 0.82.
- When a page embeds its content as data, the embedded text is checked against the
  visible text.
- On PDFs, the hidden text layer is compared with OCR of the same page.

The score is not yet calibrated against downstream answer accuracy; that is on the
roadmap.

## Compliance: can I use this for AI?

For every page gleanly collects the evidence and gives a verdict, `ai_use`:
`"allowed"`, `"disallowed"` or `"unclear"`, with `conditions` (attribution required,
personal data found) and the `evidence` behind it.

| Signal | Source |
| --- | --- |
| `robots_allowed`, `ai_crawlers_blocked` | robots.txt (RFC 9309), including rules for AI crawlers |
| `tdm_reserved`, `tdm_policy` | TDMRep: the `tdm-reservation` header and `/.well-known/tdmrep.json` |
| `ai_txt_allowed` | the site's `/ai.txt` |
| `noai` | `noai` robots directives |
| `license` | the page's declared licence, e.g. CC BY |
| `pii_detected`, `pii_types` | personal data in the text |

This is evidence collection, not legal advice.

## Provenance

Every block records where it came from: for web pages the URL, DOM path and character
span in the Markdown; for PDFs and scans the page number and bounding box. So any
sentence used downstream can be traced back to its source.
