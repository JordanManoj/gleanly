# glyphly: OCR with nothing to install

glyphly is the OCR engine behind gleanly, also usable on its own. It reads scans, photos
and images into text with every word's position and confidence. No Tesseract, no OpenCV,
no system programs: `pip install glyphly` brings NumPy, Pillow and ONNX Runtime, all as
wheels for Windows, macOS and Linux.

[glyphly on GitHub](https://github.com/JordanManoj/glyphly){ .md-button .md-button--primary }
[PyPI](https://pypi.org/project/glyphly/){ .md-button }

![A two-column 1894 German scan with every line boxed, and the text glyphly read from it in reading order](assets/glyphly-before-after.png){ .shot }

```python
import glyphly

page = glyphly.read("scan.png")  # path, bytes, PIL image or NumPy array
print(page.text)  # lines in reading order
print(page.confidence)  # 0..1
for word in page.lines[0].words:
    print(word.text, word.box, word.confidence)
```

```bash
glyphly read scan.png                          # text
glyphly read p1.jpg p2.jpg -f pdf -o book.pdf  # searchable PDF
glyphly read scan.png -f alto -o scan.xml      # ALTO XML for libraries and archives
glyphly download --all                         # every model, for offline use
```

## Accuracy on real scans

Against Tesseract 5.5 with its best models and the language named (glyphly gets no
language), 366 proofread Wikisource scans in 34 languages: **glyphly better in 17
languages, Tesseract in 7, 10 even**. Mean of the per-language median character error
14.4% vs 18.6%.

| Example | glyphly | Tesseract |
| --- | --- | --- |
| Hebrew | 23% | 61% |
| German (two-column pages) | 14% | 16% |

On generated test pages with exact ground truth (clean, fax, blur, noise, skew, JPEG,
shadows, phone photos), glyphly makes under 0.05% character errors, against 16.1% for
plain Tesseract.

## Languages

The script is detected by itself: Latin-script languages, Cyrillic, Greek, Arabic and
Persian, Hebrew (read right to left), Devanagari, Bengali, Assamese, Gujarati, Punjabi,
Odia, Kannada, Malayalam, Tamil, Telugu, Thai, Chinese, Japanese and Korean. Two-column
pages and tables are read in order. Every script has a regression test, so a change that
makes one worse cannot be released.

## Outputs

Text, JSON with lines, words, boxes and confidences, searchable PDF, ALTO v4 XML (valid
against the Library of Congress schema) and hOCR.
