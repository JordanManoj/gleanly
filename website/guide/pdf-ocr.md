# PDFs and scans

```bash
pip install "gleanly[pdf]"   # native PDFs
pip install "gleanly[ocr]"   # + OCR with glyphly: no other program to install
```

```python
doc = load("report.pdf")  # or "scan.jpg", or a URL serving either
doc.blocks[3].provenance  # kind="pdf" (text layer) or "image" (OCR), page, bbox
doc.quality.ocr_confidence  # the OCR engine's word confidence, when OCR was used
doc.quality.extraction_confidence  # PDFs: agreement between the text layer and OCR
```

## What gleanly adds to plain PDF text

- Headings, lists and re-joined hyphenation; running headers, footers and page numbers
  learned across pages and removed.
- Scanned pages inside a PDF are read with OCR automatically.
- **Text-layer check:** pages whose hidden text looks broken, plus a small sample, are
  compared with OCR. A layer that does not match the page (a wrong font map, a poor old
  OCR layer) is replaced, and the page is named in a warning.

## OCR

The `[ocr]` extra installs [glyphly](../glyphly.md), gleanly's own OCR engine. Its models
(about 31 MB) download once on first use, and other scripts fetch theirs when a page needs
them; `glyphly download --all` gets everything for offline use.

The script is detected by itself: Latin, Cyrillic, Greek, Arabic, Hebrew, Devanagari,
Bengali, Assamese, Gujarati, Punjabi, Odia, Kannada, Malayalam, Tamil, Telugu, Thai,
Chinese, Japanese and Korean. Naming the language still helps when you know it:

```python
load("scan.jpg", ocr_lang="mal")  # eng+ben for mixed pages
```

Choose an engine with `ocr_engine="glyphly"` or `"tesseract"`; the default `"auto"` uses
glyphly when installed. `ocr="never"` (CLI `--no-ocr`) turns OCR off.

!!! warning "Python 3.10"
    Assamese, Malayalam and Odia need Python 3.11 or later: their models need a newer ONNX
    Runtime than Python 3.10 can install. Everything else works on 3.10.
