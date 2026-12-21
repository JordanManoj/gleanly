"""Block-classifier extractor: gleanly's second, independent view of a page.

The main extractor (html.py) picks one content container, Readability-style. This one
shares nothing with it: it splits the page into text blocks at block-level tags and
classifies each block on its own (jusText/boilerpipe-style: length, link density,
sentence punctuation and its neighbours). It never looks at class names or containers.

It has two jobs:

- **Cross-check** (quality/crosscheck.py): words of the main extraction that this view
  also kept are "supported"; that gives the extraction confidence.
- **Rescue**: when the main extractor finds (almost) nothing but this view finds plenty,
  the page is laid out in a way container scoring does not handle, so this view is used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from lxml.html import HtmlElement

from gleanly.clean.html import (
    BLOCK_TAGS,
    CONSENT_CHARS,
    CONSENT_TEXT,
    HEADINGS,
    SKIP_TAGS,
    Extraction,
    HtmlExtractor,
    RawBlock,
    _is_element,
    _norm,
)
from gleanly.clean.text import count_words
from gleanly.models import BlockType

# Sentence ends: Latin and CJK stops, Devanagari danda, Arabic and Urdu question/full stop,
# Armenian, Ethiopic, Burmese and Khmer stops. Thai and Lao write no sentence punctuation,
# so their prose is judged by length and links alone (see _needs_stop).
_SENTENCE_END = re.compile(
    # spaced scripts: a stop followed by a space or the end
    "[.!?\u0964\u0965\u061f\u06d4\u0589\u1362\u104b\u17d4]"
    "['\")\\]\u201d\u2019]?(\\s|$)"
    # Chinese and Japanese full-width stops: no space follows them
    "|[\u3002\uff01\uff1f]"
)
_NO_STOP_SCRIPT = re.compile("[\u0e00-\u0eff]")  # Thai, Lao

# Block classes. Tuned on dev splits only; results are flat across nearby values.
BAD_LINK_DENSITY = 0.4
GOOD_WORDS = 20
GOOD_LINK_DENSITY = 0.25
SHORT_WORDS = 7
# Rescue: use this view when the main extraction has at most RESCUE_WORDS words and this
# view has RESCUE_RATIO times more (twice as many if the main one is nearly empty).
RESCUE_WORDS = 150
RESCUE_RATIO = 6
NEARLY_EMPTY = 50
MIN_RESCUE_WORDS = 20
TABLE_ROWS = 3  # a data table has at least this many rows of two or more cells


@dataclass
class Segment:
    el: HtmlElement  # element whose own text this is (provenance)
    text: str
    link_chars: int

    @property
    def words(self) -> int:
        return count_words(self.text)


# Tags the block view leaves out when it is used as the extractor.
FOOTER_TAGS = frozenset({"footer"})


def _page_root(root: HtmlElement) -> HtmlElement:
    """The <body>, unless broken markup left the text outside it."""
    body = root.find("body")
    if body is not None and len(body.text_content().strip()) > 50:
        return body
    return root


def _text_without(el: HtmlElement, skip: frozenset[str] | set[str]) -> str:
    """The element's text, leaving out nested elements whose tag is in ``skip``.

    ``text_content()`` would include e.g. a ``<style>`` nested inside a ``<span>`` (as in
    Wikipedia's reference lists), which then shows up as CSS in the extracted text.
    """
    out = [el.text or ""]
    for child in el:
        if _is_element(child) and child.tag not in skip:
            out.append(_text_without(child, skip))
        out.append(child.tail or "")
    return "".join(out)


def segments(root: HtmlElement, skip: frozenset[str] | set[str] = SKIP_TAGS) -> list[Segment]:
    """Split the page into text blocks at block-level tags, in document order.

    Elements whose tag is in ``skip`` are left out together with their text.
    """
    out: list[Segment] = []

    def flush(el: HtmlElement, parts: list[str], links: int) -> None:
        text = _norm(" ".join(parts)).strip()
        if text:
            out.append(Segment(el, text, links))

    def rec(el: HtmlElement) -> None:
        parts, links = [el.text or ""], 0
        for child in el:
            if _is_element(child) and child.tag not in skip:
                if child.tag in BLOCK_TAGS:
                    flush(el, parts, links)
                    parts, links = [], 0
                    rec(child)
                else:
                    parts.append(_text_without(child, skip))
                    anchors = [child] if child.tag == "a" else child.iter("a")
                    links += sum(len(_norm(a.text_content()).strip()) for a in anchors)
            parts.append(child.tail or "")
        flush(el, parts, links)

    rec(_page_root(root))
    return out


def _needs_stop(text: str) -> bool:
    """False for text mostly in a script that writes no sentence punctuation (Thai, Lao)."""
    return len(_NO_STOP_SCRIPT.findall(text)) * 2 < len(text)


def labels(segs: list[Segment]) -> list[str]:
    """Context-free class of each block: "good" (prose), "near", "short" or "bad"."""
    out: list[str] = []
    for seg in segs:
        density = seg.link_chars / len(seg.text)
        if density > BAD_LINK_DENSITY:
            out.append("bad")
        elif (
            seg.words >= GOOD_WORDS
            and density < GOOD_LINK_DENSITY
            and (_SENTENCE_END.search(seg.text) or not _needs_stop(seg.text))
        ):
            out.append("good")
        elif seg.words < SHORT_WORDS:
            out.append("short")
        else:
            out.append("near")
    return out


def classify(segs: list[Segment]) -> list[bool]:
    """True for blocks this method considers main content."""
    labels_ = labels(segs)

    def nearest(i: int, step: int) -> str:
        j = i + step
        while 0 <= j < len(labels_):
            if labels_[j] != "short":
                return labels_[j]
            j += step
        return "bad"

    keep: list[bool] = []
    for i, label in enumerate(labels_):
        if label == "good":
            keep.append(True)
        elif label == "near":  # medium block next to real prose
            keep.append("good" in (nearest(i, -1), nearest(i, 1)))
        elif label == "short":  # short block inside a run of prose
            keep.append(nearest(i, -1) == "good" and nearest(i, 1) == "good")
        else:
            keep.append(False)
    return keep


def content_segments(
    root: HtmlElement, skip: frozenset[str] | set[str] = SKIP_TAGS
) -> list[Segment]:
    segs = segments(root, skip)
    return [s for s, k in zip(segs, classify(segs), strict=True) if k]


def reference_text(root: HtmlElement) -> str:
    """This view of the page's main content, as plain text."""
    return "\n".join(s.text for s in content_segments(root))


def prose_text(root: HtmlElement) -> str:
    """Only the blocks that read as prose on their own (long, few links, sentences)."""
    segs = segments(root)
    return "\n".join(s.text for s, lab in zip(segs, labels(segs), strict=True) if lab == "good")


def extract_blocks(root: HtmlElement, method: str) -> Extraction:
    """Run this view as a full extractor, with an XPath for every block."""
    tree = root.getroottree()
    blocks: list[RawBlock] = []
    link_chars = 0
    # As an extractor, also leave out the page's <footer>s, as the main extractor does
    # (newsletter boxes, shop addresses); the confidence checks still read them.
    skip = SKIP_TAGS | FOOTER_TAGS
    for seg in content_segments(root, skip):
        if len(seg.text) <= CONSENT_CHARS and CONSENT_TEXT.search(seg.text):
            continue  # a cookie or privacy notice
        path = tree.getpath(seg.el)
        if seg.el.tag in HEADINGS:
            level = int(seg.el.tag[1])
            blocks.append(RawBlock(BlockType.HEADING, f"{'#' * level} {seg.text}", path, level))
        else:
            blocks.append(RawBlock(BlockType.PARAGRAPH, seg.text, path))
        link_chars += seg.link_chars
    page_chars = len(_norm(_page_root(root).text_content()).strip())
    return Extraction(
        blocks, method, link_chars=link_chars, page_chars=page_chars, extractor="blocks"
    )


def _data_tables(root: HtmlElement) -> list[HtmlElement]:
    """Tables that hold data (rows and columns of values), not layout or link menus."""
    found = []
    for table in root.iter("table"):
        if any(t.tag == "table" for t in table.iterdescendants()):
            continue  # a layout table wrapping others
        rows = [r for r in table.iter("tr") if len([c for c in r if c.tag in ("td", "th")]) >= 2]
        if len(rows) < TABLE_ROWS:
            continue
        text = len(_norm(table.text_content()).strip())
        links = sum(len(_norm(a.text_content()).strip()) for a in table.iter("a"))
        if text and links / text < BAD_LINK_DENSITY:
            found.append(table)
    return found


def with_tables(extraction: Extraction, root: HtmlElement, base_url: str | None) -> Extraction:
    """A page of data tables (scores, prices, timetables) has no prose to find: when the
    extraction is nearly empty, add the page's data tables as Markdown tables."""
    if extraction.word_count > NEARLY_EMPTY or extraction.method == "embedded":
        return extraction
    tables = _data_tables(root)
    if not tables:
        return extraction
    added: list[RawBlock] = []
    for table in tables:
        extractor = HtmlExtractor(root, base_url)
        extractor._container = table
        extractor._flow(table)
        added += extractor.blocks
    have = {b.text for b in extraction.blocks}
    blocks = extraction.blocks + [b for b in added if b.text not in have]
    if len(blocks) == len(extraction.blocks):
        return extraction
    return Extraction(
        blocks,
        extraction.method,
        link_chars=extraction.link_chars,
        page_chars=extraction.page_chars,
        extractor=extraction.extractor,
    )


def rescue(extraction: Extraction, root: HtmlElement) -> Extraction | None:
    """The block view, if the main extraction missed most of the page's prose."""
    words = extraction.word_count
    if words > RESCUE_WORDS or extraction.extractor != "main" or extraction.method == "embedded":
        return None
    candidate = extract_blocks(root, extraction.method)
    ratio = 2 if words <= NEARLY_EMPTY else RESCUE_RATIO
    if candidate.word_count > max(words * ratio, MIN_RESCUE_WORDS):
        return candidate
    return None


__all__ = [
    "Segment",
    "classify",
    "content_segments",
    "extract_blocks",
    "labels",
    "prose_text",
    "reference_text",
    "rescue",
    "segments",
    "with_tables",
]
