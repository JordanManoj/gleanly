"""Main-content extraction and HTML -> Markdown conversion.

The tree is never mutated, so every emitted block keeps the XPath of its source
element in the original document (block-level provenance).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from lxml import etree  # pyright: ignore[reportAttributeAccessIssue]
from lxml import html as lxml_html
from lxml.html import HtmlElement

from gleanly.clean.text import count_words
from gleanly.models import BlockType

_WS = re.compile(r"\s+")
_HSPACE = re.compile(r"[ \t\f\v\r]+")
_XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
# </body> and </html> end nothing a browser would act on: content after them still goes in
# the body. libxml2 versions differ on what follows them, so they are dropped before parsing.
_DOC_END = re.compile(r"</(?:body|html)\s*>", re.I)
_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MD_MARKS = re.compile(r"[*`#>|]+")
_LANG_CLASS = re.compile(r"(?:language|lang)-([\w+#.-]+)", re.I)

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "header", "footer", "aside", "nav",
    "ul", "ol", "dl", "pre", "table", "blockquote", "figure", "figcaption", "hr",
    "details", "summary", "address", "center", "fieldset", "li", "dt", "dd",
    "tr", "td", "th", "tbody", "thead", "tfoot", "caption", "body", "html",
} | HEADINGS  # fmt: skip
# A full stop that ends a sentence, in Latin and CJK punctuation.
_SENTENCE_STOP = re.compile(r"\.( |$)|[\u3002\uff01\uff1f]")
SKIP_TAGS = {
    "script", "style", "noscript", "template", "svg", "nav", "aside", "iframe",
    "button", "select", "input", "textarea", "canvas", "dialog", "object", "embed",
    "head", "title", "meta", "link", "math",
}  # fmt: skip
# Cookie and privacy notices, whatever their markup: never the content.
CONSENT_TEXT = re.compile(
    r"^\W*(?:this (?:web)?site|we(?: and our partners)?) (?:uses?|use) cookies"
    r"|^\W*by (?:continuing to (?:use|browse)|using) (?:this|our) (?:web)?site,? "
    r"you (?:agree|accept)"
    r"|^\W*we (?:value|care about) your privacy",
    re.I,
)
CONSENT_CHARS = 700  # a notice is short; a privacy-policy page is not
LIST_ITEM_CHARS = 80  # an item this long is content, not a menu entry
FULL_PAGE_TAGS = {"nav", "aside"}  # skipped as boilerplate, kept by full_page
SKIP_ROLES = {"navigation", "contentinfo", "complementary", "search", "dialog", "alertdialog",
              "menu", "menubar", "toolbar", "banner"}  # fmt: skip
BOILERPLATE_WORDS = {
    "nav", "navbar", "navigation", "menu", "footer", "sidebar", "breadcrumb", "breadcrumbs",
    "cookie", "cookies", "consent", "gdpr", "banner", "advert", "advertisement", "ad", "ads",
    "promo", "promotion", "promotional", "sponsored", "share", "sharing", "social", "related",
    "newsletter", "subscribe", "login", "signin", "signup", "registration", "paywall", "overlay",
    "comment", "comments", "popup", "modal", "masthead", "topbar", "toolbar", "pagination",
    "skip", "sr-only", "visually-hidden",
}  # fmt: skip
NEVER_HINT = {"html", "body", "main", "article"}
_PARA_TAGS = {"p", "pre", "blockquote"}
_LINK_CHECKED = {"ul", "ol", "div", "section", "table", "dl"}
# Class/id words that suggest real content. A boilerplate word next to one of these
# ("post-share-wrapper" vs "article-content has-share") is not trusted on its own.
CONTENT_WORDS = {
    "article", "content", "post", "entry", "story", "body", "text", "main", "blog", "prose",
    "column", "page",
}  # fmt: skip
# Words that mark boilerplate no matter what else the class says.
STRONG_BOILERPLATE = {
    "nav", "navbar", "navigation", "menu", "footer", "breadcrumb", "breadcrumbs", "cookie",
    "cookies", "consent", "gdpr", "newsletter", "popup", "modal", "sidebar",
}  # fmt: skip
# A hinted element holding at least this much non-link text is kept regardless of its name.
SUBSTANTIAL_TEXT = 500
# How far up from the best block to look for repeated copies of it (split articles).
LOOKALIKE_LEVELS = 3
# Footnote lists (at least FOOTNOTE_ITEMS items, FOOTNOTE_SHARE of them linking back to
# their mark earlier in the page) are left out unless references are asked for.
FOOTNOTE_ITEMS = 3
FOOTNOTE_SHARE = 0.6
# A recipe's declared ingredients and method lead to their boxes on the page, as a product's
# description does.
DECLARED_RECIPE = True
# Probes in one-item-per-line declared text come from lines of at least this many words.
PROBE_LINE_WORDS = 4
# The declared description is taken from a slide-over panel when the page shows it nowhere
# else (a "Description" button opening a sheet).
OPENABLE_PANELS = True
# The declared description's box replaces a container it holds (at most DECLARED_LEVELS up).
DECLARED_ENCLOSING = True
# A tab panel the page marks hidden (not the open tab) is still read: the reader opens it
# with one click.
OPENABLE_TABS = True
# Class words that name a jump target: a class holding one says where a menu jumps to.
_JUMP_TARGET = {"anchor", "anchors"}
# An item of a numbered list (method steps) whose own text, not its links', is at least
# this long votes like a paragraph.
LI_PROSE_CHARS = 150
LI_VOTING_LISTS = ("ol",)
# Ingredient-style lists beside the chosen container (at most QUANTITY_LEVELS up): at least
# QUANTITY_ITEMS items, QUANTITY_SHARE of them short and starting with a quantity.
QUANTITY_LEVELS = 5
QUANTITY_ITEMS = 3
QUANTITY_SHARE = 0.6
QUANTITY_CHARS = 90
_LETTER = re.compile(r"[^\W\d_]")
_QUANTITY = re.compile(r"^\W{0,3}(?:\d|[\u00bc-\u00be\u2150-\u215e])")
# A product description declared in schema.org data (at least DECLARED_WORDS words) that is
# visible outside the chosen container: its box (the nearest element, at most
# DECLARED_LEVELS up, holding DECLARED_SHARE of its words) is kept too.
DECLARED_WORDS = 20
DECLARED_LEVELS = 6
DECLARED_SHARE = 0.6
# A link list inside the content is kept when this share of its items (at least
# ANNOTATED_ITEMS of them) carry this many letters or digits of their own beside their links.
ANNOTATED_ITEMS = 3
ANNOTATED_SHARE = 0.6
ANNOTATION_CHARS = 4
_WORD_CHARS = re.compile(r"[^\W_]")
# How far up to look for a series of posts that holds the best block (live blogs), and how
# much prose each other post of the series needs.
SERIES_LEVELS = 8
SERIES_PROSE = 200
CAPTION_WORDS = {"caption", "credit", "credits"}
BYLINE_WORDS = {"byline", "dateline", "timestamp", "tags", "author", "date", "meta", "posted"}
# A lone link at the very start or end of the content ("Edit", "Back to top") is furniture.
LONE_LINK = re.compile(r"\[[^\]]{1,30}\]\([^)]*\)")
LONE_LINK_WORDS = 3
# Forms with less text than this are search boxes, logins or sign-ups.
FORM_TEXT = 500


@dataclass
class RawBlock:
    type: BlockType
    text: str
    dom_path: str | None
    level: int | None = None
    kind: str = "html"
    support: float | None = None
    role: str = "main"  # "main" content or a reader "comment"
    page: int | None = None  # 1-based page (PDF, OCR)
    bbox: tuple[float, float, float, float] | None = None  # x0, top, x1, bottom on the page
    size: float | None = None  # font size or line height, used by document layout


@dataclass
class Extraction:
    blocks: list[RawBlock]
    method: str
    link_chars: int = 0
    page_chars: int = 0
    extractor: str = "main"  # "main" (container scoring) or "blocks" (block classifier)
    content_chars: int = field(init=False)
    word_count: int = field(init=False)

    def __post_init__(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        plain = " ".join(markdown_to_plain(b.text) for b in self.blocks)
        self.content_chars = len(plain)
        self.word_count = count_words(plain)


def markdown_to_plain(md: str) -> str:
    text = md
    while True:  # nested constructs such as [![alt](img)](link) need several passes
        stripped = _MD_LINK.sub(r"\1", text)
        if stripped == text:
            break
        text = stripped
    text = _MD_MARKS.sub("", text)
    return _WS.sub(" ", text).strip()


def parse_html(text: str) -> HtmlElement:
    text = _DOC_END.sub("", _XML_DECL.sub("", text))
    if not text.strip():
        text = "<html><body></body></html>"
    try:
        root = lxml_html.document_fromstring(text)
    except (etree.ParserError, ValueError):
        return lxml_html.document_fromstring("<html><body></body></html>")
    _repair(root)
    return root


# What may stand in <head>; anything else there was meant for the body.
_HEAD_TAGS = {"title", "meta", "link", "style", "script", "base", "noscript", "template"}


def _repair(root: HtmlElement) -> None:
    """Undo two ways libxml2 mis-nests broken pages that browsers display fine: an
    unknown tag in <head> keeps the whole page inside <head>, and a second <html> tag
    nests a whole document (with its own body) inside the first."""
    for el in [e for e in root.iter("html") if e is not root]:
        el.drop_tag()
    head, body = root.find("head"), root.find("body")
    # Unwrap, never delete, a second head: some libxml2 versions put the second page's
    # content inside it. Its <title>, <meta> and <script> are skipped by extraction anyway.
    for el in [e for e in root.iter("head", "body") if e is not head and e is not body]:
        el.drop_tag()
    if body is not None:  # whatever the nesting left beside the body belongs at its end
        for el in [c for c in root if c is not head and c is not body]:
            body.append(el)
    if head is None:
        return
    misplaced = (i for i, c in enumerate(head) if _is_element(c) and c.tag not in _HEAD_TAGS)
    stray = next(misplaced, None)
    if stray is None:
        return
    if body is None:
        body = lxml_html.Element("body")
        root.append(body)
    for i, el in enumerate(list(head)[stray:]):
        body.insert(i, el)


def _norm(text: str | None) -> str:
    return _WS.sub(" ", text) if text else ""


def _word_bag(text: str) -> Counter[str]:
    return Counter(re.findall(r"\w+", text.casefold()))


def _probes(text: str) -> list[str]:
    """Five-word runs from a few places in ``text`` (not only its start, which markup
    often glues to a heading: "ESSENTIALSWith comfy ...")."""
    if "\n" in text:  # one item per line (ingredients, steps): runs inside a single line
        lines = [ln.split() for ln in text.split("\n")]
        long = [w for w in lines if len(w) >= PROBE_LINE_WORDS]
        if not long:
            return []
        picks = [long[i] for i in sorted({0, len(long) // 3, 2 * len(long) // 3, len(long) - 1})]
        return [" ".join(w[1:6] if len(w) > 5 else w) for w in picks]
    words = text.split()
    out = []
    for at in (8, 20, 3, 32):
        run = words[at : at + 5]
        if len(run) == 5:
            out.append(" ".join(run))
    return out


def declared_texts(root: HtmlElement) -> list[str]:
    """Text the page declares in its schema.org data as its content: a product's
    description (at least DECLARED_WORDS words), tags removed."""
    from gleanly.clean.metadata import iter_json_ld, json_ld_objects

    found: list[str] = []
    for _, data in iter_json_ld(root):
        for obj in json_ld_objects(data):
            types = obj.get("@type")
            values = types if isinstance(types, list) else [types]
            kinds = {v.rsplit("/", 1)[-1].lower() for v in values if isinstance(v, str)}
            desc = obj.get("description")
            if kinds & {"product", "productgroup"} and isinstance(desc, str):
                desc = _norm(re.sub(r"<[^>]+>", " ", desc)).strip()
                if len(desc.split()) >= DECLARED_WORDS:
                    return [desc]
    if DECLARED_RECIPE:  # a recipe's ingredients and method, each a list of lines
        from gleanly.clean.recipe import find_recipe

        recipe = find_recipe(root)
        if recipe is not None:
            for items in (recipe[0].ingredients, recipe[0].steps):
                lines = [" ".join(_norm(i).split()) for i in items if not i.endswith(":")]
                text = "\n".join(ln for ln in lines if ln)
                if len(text.split()) >= DECLARED_WORDS:
                    found.append(text)
    return found


def holds_declared(root: HtmlElement, extraction: Extraction) -> bool:
    """True if the extraction already holds most of the text the page declares."""
    texts = declared_texts(root)
    if not texts:
        return False
    got = _word_bag(" ".join(markdown_to_plain(b.text) for b in extraction.blocks))
    want = _word_bag(texts[0])
    return sum((got & want).values()) >= DECLARED_SHARE * sum(want.values())


def _clean_lines(text: str) -> str:
    lines = (_HSPACE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _parent_tag(el: HtmlElement) -> str | None:
    parent = el.getparent()
    return parent.tag if parent is not None else None


def _is_element(node: object) -> bool:
    return isinstance(getattr(node, "tag", None), str)


def _text_without_skipped(el: HtmlElement) -> str:
    """Text of ``el`` without the text of skipped descendants (a <select>'s options, a
    <script>): such text is never extracted, so it must not vote for a container."""
    if not any(_is_element(d) and d.tag in SKIP_TAGS for d in el.iterdescendants()):
        return el.text_content()
    parts = [el.text or ""]
    for child in el:
        if _is_element(child) and child.tag not in SKIP_TAGS:
            parts.append(_text_without_skipped(child))
        parts.append(child.tail or "")
    return "".join(parts)


class HtmlExtractor:
    def __init__(
        self,
        root: HtmlElement,
        base_url: str | None,
        *,
        path_prefix: str = "",
        kind: str = "html",
        full_page: bool = False,
        include_references: bool = False,
    ) -> None:
        self.full_page = full_page
        self.include_references = include_references
        self.root = root
        self.tree = root.getroottree()
        self.base_url = base_url
        base = root.find(".//base[@href]")
        if base is not None:
            href = base.get("href") or ""
            self.base_url = urljoin(base_url, href) if base_url else href or None
        self.path_prefix = path_prefix
        self.kind = kind
        self.blocks: list[RawBlock] = []
        self.link_chars = 0
        self._container: HtmlElement | None = None
        self._hint_cache: dict[HtmlElement, bool] = {}
        self._link_cache: dict[HtmlElement, bool] = {}
        self._holders: list[tuple[HtmlElement, str]] | None = None
        self._declared_cache: list[str] | None = None
        self._order: dict[HtmlElement, int] | None = None
        self._unskip: set[HtmlElement] = set()
        self._by_id: dict[str, HtmlElement] | None = None
        self._density_cache: dict[HtmlElement, float] = {}
        self._keep_roots: set[HtmlElement] = set()
        self._keep_path: set[HtmlElement] = set()
        self._lca: HtmlElement | None = None

    # ------------------------------------------------------------------ public
    def extract(self, method: str = "http", *, include_comments: bool = False) -> Extraction:
        body = self.root.find("body")
        if body is None:
            body = self.root
        if self.full_page:  # everything a reader sees: menus, sidebars, footers too
            self._container = body
            self._flow(body)
            page_chars = len(_norm(self._visible_text(body, skip=False)).strip())
            return Extraction(
                self.blocks, method, link_chars=self.link_chars, page_chars=page_chars
            )
        container = self._choose_container(body)
        self._container = container
        self._flow(container)
        self._drop_edge_links()
        self._add_title(body, container)
        if include_comments:
            from gleanly.clean.comments import comment_blocks, comment_sections

            def extracted(el: HtmlElement) -> bool:
                inside = any(a is container for a in el.iterancestors())
                return inside and not self._skipped_or_under_skipped(el, container)

            self.blocks += comment_blocks(comment_sections(body, container, extracted))
        page_chars = len(_norm(self._visible_text(body, skip=False)).strip())
        return Extraction(self.blocks, method, link_chars=self.link_chars, page_chars=page_chars)

    def _drop_edge_links(self) -> None:
        """Remove "Edit this page" / "Back to top" style links at the edges of the content."""
        for idx in (-1, 0):
            if not self.blocks:
                return
            b = self.blocks[idx]
            text = b.text.strip()
            if (
                b.type == BlockType.PARAGRAPH
                and LONE_LINK.fullmatch(text)
                and count_words(markdown_to_plain(text)) <= LONE_LINK_WORDS
            ):
                del self.blocks[idx]

    def _add_title(self, body: HtmlElement, container: HtmlElement) -> None:
        """Many CMSs put the <h1> headline just outside the article-body container."""
        if any(b.type == BlockType.HEADING and b.level == 1 for b in self.blocks):
            return
        h1s = [h for h in body.iter("h1") if not self._skipped_or_under_skipped(h, body)]
        if len(h1s) != 1:
            return
        h1 = h1s[0]
        if h1 is container or any(a is h1 for a in container.iterancestors()):
            return
        if any(a is container for a in h1.iterancestors()):
            return  # inside the container but dropped on purpose
        for el in body.iter():  # only a headline that comes before the content
            if el is container:
                break
            if el is h1:
                text = markdown_to_plain(self._inline_children(h1))
                if text:
                    self.blocks.insert(
                        0, RawBlock(BlockType.HEADING, f"# {text}", self._path(h1), 1, self.kind)
                    )
                return

    # --------------------------------------------------------------- skipping
    def _is_skipped(self, el: HtmlElement) -> bool:
        if el in self._unskip:  # the way to a declared description in a slide-over panel
            return False
        tag = el.tag
        if tag in SKIP_TAGS and not (self.full_page and tag in FULL_PAGE_TAGS):
            return True
        if el is self._container:
            return False
        if self.full_page:  # only what a reader cannot see
            style = (el.get("style") or "").replace(" ", "").lower()
            return (
                el.get("hidden") is not None
                or el.get("aria-hidden") == "true"
                or "display:none" in style
                or "visibility:hidden" in style
            )
        if self._keep_roots and el is not self._lca:
            parent = el.getparent()
            on_path = el in self._keep_roots or el in self._keep_path
            if not on_path and (parent is self._lca or parent in self._keep_path):
                return True
        if tag == "footer":
            return True
        if tag in ("p", "div", "section") and self._consent_notice(el):
            return True
        if self._is_meta(el):
            return True
        if tag == "form":  # search boxes, logins; but some CMSs wrap the whole page in one
            return len(_norm(el.text_content()).strip()) < FORM_TEXT
        if tag == "header":
            return not self._inside_content(el)
        if (el.get("hidden") is not None or el.get("aria-hidden") == "true") and not (
            OPENABLE_TABS and (el.get("role") or "").lower() == "tabpanel"
        ):  # a closed tab is one click away, unlike hidden text
            return True
        style = (el.get("style") or "").replace(" ", "").lower()
        if "display:none" in style or "visibility:hidden" in style:
            return True
        if (el.get("role") or "").lower() in SKIP_ROLES:
            return True
        if tag in ("ol", "ul") and self._footnote_list(el):
            return True
        if tag in _LINK_CHECKED and self._link_heavy(el):
            return True
        if tag not in NEVER_HINT:
            return self._hinted_boilerplate(el)
        return False

    @staticmethod
    def _consent_notice(el: HtmlElement) -> bool:
        """A cookie or privacy notice ("We use cookies to personalise content ...")."""
        head = ""
        for piece in el.itertext():  # the start is enough to tell, and cheap
            head += piece
            if len(head) > 150:
                break
        if not CONSENT_TEXT.search(_norm(head).strip()):
            return False
        return len(_norm(el.text_content()).strip()) <= CONSENT_CHARS

    def _is_meta(self, el: HtmlElement) -> bool:
        """Captions, bylines, datelines and tag lists: page furniture, not article text."""
        if el.tag == "figcaption":
            return True
        hint = f"{el.get('class') or ''} {el.get('id') or ''}".lower()
        if not hint.strip():
            return False
        parts = {part for w in re.split(r"[\s_]+", hint) for part in w.split("-")}
        if not parts & (CAPTION_WORDS | BYLINE_WORDS):
            return False
        # A wrapper such as WordPress' "hentry post author-admin" holds the whole post.
        has_title = el.find(".//h1") is not None or el.find(".//h2") is not None
        if has_title and any(len(_norm(p.text_content()).strip()) >= 80 for p in el.iter("p")):
            return False
        if parts & CAPTION_WORDS:
            return len(_norm(el.text_content())) < 400
        if parts & BYLINE_WORDS:  # kept in Document.metadata instead
            return len(_norm(el.text_content())) < 200
        return False

    def _link_heavy(self, el: HtmlElement) -> bool:
        """Related-story strips, share bars, video carousels: mostly links or images.

        Elements that contain the chosen content container are never removed.
        """
        container = self._container
        if container is None:  # still choosing the container: only prune inside it later
            return False
        cached = self._link_cache.get(el)
        if cached is not None:
            return cached
        result = False
        if not any(a is el for a in container.iterancestors()):
            text = _norm(el.text_content()).strip()
            links = list(el.iter("a"))
            if links or el.find(".//img") is not None:
                link_text = sum(len(_norm(a.text_content()).strip()) for a in links)
                own = len(text) - link_text
                if own < 20:  # nothing but links/images...
                    result = True
                elif text and link_text / len(text) > 0.5 and len(links) >= 2:
                    # ...unless real prose sits next to the links (article + link sidebar)
                    result = self._prose_paragraphs(el) < 3
                # ...or each item says something of its own (a list of rulers, of works)
                result = result and not self._annotated_list(el)
        self._link_cache[el] = result
        return result

    def _hinted_boilerplate(self, el: HtmlElement) -> bool:
        """Class/id names are a hint, weighed against how much real text the element holds.

        Real sites put words like "share" or "consent" on wrappers around the whole
        article, so a name alone must not discard a large, prose-heavy element.
        """
        cached = self._hint_cache.get(el)
        if cached is not None:
            return cached
        result = False
        hint = f"{el.get('class') or ''} {el.get('id') or ''}".lower()
        # "navigation_anchor_reference" names a place the page's own menu jumps to, not a menu
        hint = " ".join(t for t in hint.split() if not _JUMP_TARGET & set(re.split(r"[-_]+", t)))
        if hint.strip():
            words = set(re.split(r"[\s_]+", hint))
            parts = {part for w in words for part in w.split("-")}
            bad = parts & BOILERPLATE_WORDS
            if bad:
                # Per class token: "share-buttons" is boilerplate, while a body class like
                # "mm-use-consent-management-enabled" sits beside real content tokens.
                strong = any(
                    set(w.split("-")) & STRONG_BOILERPLATE and not set(w.split("-")) & CONTENT_WORDS
                    for w in words
                )
                positive = bool(parts & CONTENT_WORDS)
                if positive:
                    # "l-sidebar-fixed l-article-body-segment": the content word wins
                    # unless the element is tiny (e.g. "article-share" with three links).
                    result = len(_norm(el.text_content()).strip()) < 200
                elif strong:
                    result = not self._is_substantial(el, strict=True)
                else:
                    result = not self._is_substantial(el)
        self._hint_cache[el] = result
        return result

    def _footnote_list(self, el: HtmlElement) -> bool:
        """Footnotes: a list whose items each link back to their mark earlier in the text
        (Wikipedia's "↑", WordPress's "↩"). Sources cited by the text, not the text."""
        if self.include_references:
            return False
        items = [li for li in el if _is_element(li) and li.tag == "li"]
        if len(items) < FOOTNOTE_ITEMS:
            return False
        if self._order is None:
            self._order = {node: i for i, node in enumerate(self.root.iter())}
            self._by_id = {}
            for node in self.root.iter():
                if _is_element(node) and node.get("id"):
                    self._by_id.setdefault(node.get("id"), node)
        order, by_id = self._order, self._by_id or {}
        start = order.get(el, 0)

        def backlinked(li: HtmlElement) -> bool:
            for a in li.iter("a"):
                href = a.get("href") or ""
                target = by_id.get(href[1:]) if href.startswith("#") and len(href) > 1 else None
                if target is not None and order.get(target, start) < start:
                    return True
            return False

        return sum(backlinked(li) for li in items) >= FOOTNOTE_SHARE * len(items)

    def _annotated_list(self, el: HtmlElement) -> bool:
        """Lists (or a section of lists) whose items mostly carry their own words or dates
        beside their links
        ("Kaiser: Kedus Harbe (1079-1119)"): content, unlike a menu, where each item is
        only a link. A short list is judged with its neighbours: the nearest enclosing
        element with enough items. Reference lists and external-link lists (items that
        link to other sites or to footnotes) are not content of this kind."""
        if el.tag not in ("ul", "ol", "section", "div") or el.find(".//li") is None:
            return False
        scope = el
        items = self._leaf_items(scope)
        while len(items) < ANNOTATED_ITEMS:
            parent = scope.getparent()
            if parent is None or parent.tag in ("body", "html") or scope is self._container:
                return False
            scope = parent
            items = self._leaf_items(scope)
        annotated = 0
        for li in items:
            if any(self._off_page(a.get("href") or "") for a in li.iter("a")):
                continue
            own = _norm(li.text_content())
            for a in li.iter("a"):
                own = own.replace(_norm(a.text_content()), " ", 1)
            if len(_WORD_CHARS.findall(own)) >= ANNOTATION_CHARS:
                annotated += 1
        return annotated >= ANNOTATED_SHARE * len(items)

    def _off_page(self, href: str) -> bool:
        """A footnote anchor, or a link to another site."""
        if href.startswith("#"):
            return True
        if not href.startswith(("http://", "https://", "//")):
            return False
        return urlsplit(href).netloc != urlsplit(self.base_url or "").netloc

    @staticmethod
    def _leaf_items(el: HtmlElement) -> list[HtmlElement]:
        """Innermost list items that hold a link (plain bullets say nothing about links)."""
        return [
            li for li in el.iter("li") if li.find(".//li") is None and li.find(".//a") is not None
        ]

    @staticmethod
    def _prose_paragraphs(el: HtmlElement) -> int:
        """Paragraphs of at least 80 characters that are mostly not link text."""
        count = 0
        for p in el.iter("p"):
            text = _norm(p.text_content()).strip()
            if len(text) < 80:
                continue
            link_text = sum(len(_norm(a.text_content()).strip()) for a in p.iter("a"))
            if link_text / len(text) < 0.5:
                count += 1
        return count

    @staticmethod
    def _is_substantial(el: HtmlElement, *, strict: bool = False) -> bool:
        """Lots of prose and few links: this element carries content."""
        text = _norm(el.text_content()).strip()
        if len(text) < SUBSTANTIAL_TEXT * (4 if strict else 1):
            return False
        link_text = sum(len(_norm(a.text_content()).strip()) for a in el.iter("a"))
        paragraphs = sum(1 for p in el.iter("p") if len(_norm(p.text_content()).strip()) >= 80)
        return link_text / len(text) < 0.3 and paragraphs >= (5 if strict else 3)

    @staticmethod
    def _inside_content(el: HtmlElement) -> bool:
        return any(
            a.tag in ("article", "main") or a.get("role") == "main" for a in el.iterancestors()
        )

    def _skipped_or_under_skipped(self, el: HtmlElement, stop: HtmlElement) -> bool:
        node: HtmlElement | None = el
        while node is not None and node is not stop:
            if self._is_skipped(node):
                return True
            node = node.getparent()
        return False

    def _visible_text(self, el: HtmlElement, *, skip: bool = True) -> str:
        parts: list[str] = []

        def rec(e: HtmlElement) -> None:
            if e.text:
                parts.append(e.text)
            for child in e:
                if _is_element(child):
                    hidden = child.tag in SKIP_TAGS or (skip and self._is_skipped(child))
                    if not hidden:
                        rec(child)
                if child.tail:
                    parts.append(child.tail)

        rec(el)
        return " ".join(parts)

    # -------------------------------------------------------------- container
    def _choose_container(self, body: HtmlElement) -> HtmlElement:
        """Pick the element that holds the main content.

        Every paragraph-like element votes for its parent (full weight), grandparent (1/2)
        and great-grandparent (1/6) with a score from its length and comma count. Each
        candidate starts from a tag and class/id prior and is scaled by (1 - link density).
        Siblings of the winner that also look like content are kept with it.
        """
        scores: dict[HtmlElement, float] = {}
        for p in self._paragraph_like(body):
            if self._skipped_or_under_skipped(p, body):
                continue
            text = _norm(p.text_content() if p.tag in _PARA_TAGS else self._own_text(p)).strip()
            if len(text) < 25 or self._consent_notice(p):
                continue
            commas = text.count(",") + text.count("，")  # noqa: RUF001 (fullwidth CJK comma)
            value = 1 + commas + min(len(text) // 100, 3)
            ancestors = list(p.iterancestors())
            if p.tag == "li" and ancestors and ancestors[0].tag in ("ul", "ol"):
                ancestors = ancestors[1:]  # a step votes for what holds its list, like a paragraph
            for level, anc in enumerate(ancestors[:3]):
                if anc is body.getparent():
                    break
                if anc not in scores:
                    scores[anc] = self._prior(anc)
                scores[anc] += value / (1, 2, 6)[level]
        if not scores:
            return body
        final = {el: sc * (1 - self._link_density(el)) for el, sc in scores.items()}
        top = max(final, key=lambda e: final[e])
        top = self._whole_list(top, final)
        return self._with_siblings(top, final)

    def _whole_list(self, top: HtmlElement, final: dict[HtmlElement, float]) -> HtmlElement:
        """One item of a list (an FAQ answer, a step) is rarely the whole content: when
        other items of the same list also hold text, take the list."""
        if top.tag not in ("li", "dd"):
            return top
        parent = top.getparent()
        if parent is None or parent.tag not in ("ol", "ul", "dl"):
            return top
        rich = [
            sib
            for sib in parent
            if _is_element(sib)
            and sib.tag == top.tag
            and len(_norm(sib.text_content()).strip()) >= LIST_ITEM_CHARS
            and self._link_density(sib) < 0.5
        ]
        if len(rich) < 2:
            return top
        final.setdefault(parent, final[top])
        return parent

    def _with_siblings(self, top: HtmlElement, final: dict[HtmlElement, float]) -> HtmlElement:
        """Add siblings and look-alike cousins that also hold content (split articles)."""
        enclosing = self._declared_enclosing(top)
        if enclosing is not None:  # top is one panel of the declared description's box
            final.setdefault(enclosing, final[top])
            top = enclosing
        parent = top.getparent()
        if parent is None or parent.tag in ("html",):
            return top
        threshold = max(10.0, final[top] * 0.2)
        keep: set[HtmlElement] = {top}
        for sib in parent:
            if sib is top or not _is_element(sib) or sib.tag in SKIP_TAGS:
                continue
            if final.get(sib, 0.0) >= threshold:
                keep.add(sib)
            elif sib.tag == "p":
                text = _norm(sib.text_content()).strip()
                density = self._link_density(sib)
                if (len(text) >= 80 and density < 0.25) or (
                    0 < len(text) < 80 and density == 0 and _SENTENCE_STOP.search(text)
                ):
                    keep.add(sib)
        keep |= self._lookalikes(top)
        keep |= self._series(top)
        # a declared box inside one already kept adds nothing and must not narrow it
        keep |= {d for d in self._declared(top) if not any(a in keep for a in d.iterancestors())}
        keep |= self._quantity_lists(top)
        if len(keep) == 1:
            return top
        return self._restrict_to(keep)

    def _quantity_lists(self, top: HtmlElement) -> set[HtmlElement]:
        """Ingredient-style lists near ``top``: most items short and starting with a
        quantity ("375g pastry", "2 tbsp olive oil", "½ citron"). A recipe's method wins
        the content vote with its long steps, and its ingredients, too short to vote,
        sit beside it. Lists are <ul>/<ol>, or a <div> holding only paragraphs, one per
        ingredient."""
        found: set[HtmlElement] = set()
        for anc in list(top.iterancestors())[:QUANTITY_LEVELS]:
            if anc.tag in ("body", "html"):
                break
            for lst in anc.iter("ul", "ol", "div"):
                if lst in found or lst is top or any(a is top for a in lst.iterancestors()):
                    continue
                if any(a is lst for a in top.iterancestors()):
                    continue
                kids = [k for k in lst if _is_element(k)]
                items = [k for k in kids if k.tag == ("p" if lst.tag == "div" else "li")]
                if len(items) < QUANTITY_ITEMS or (lst.tag == "div" and len(items) < len(kids)):
                    continue
                texts = [_norm(self._visible_text(li)).strip() for li in items]
                short = sum(len(t) <= QUANTITY_CHARS for t in texts)
                counted = sum(  # a headline list's items are whole links; ingredients not
                    bool(_QUANTITY.match(t))
                    and len(_LETTER.findall(t)) >= 3  # "2 tbsp oil", not a rating's "1 2 3"
                    and self._link_density(li) < 0.7
                    for li, t in zip(items, texts, strict=True)
                )
                if (
                    short >= QUANTITY_SHARE * len(texts)
                    and counted >= QUANTITY_SHARE * len(texts)
                    and not self._skipped_or_under_skipped(lst, self.root)
                ):
                    found.add(lst)
            if found:
                break
        return found

    def _declared(self, top: HtmlElement) -> set[HtmlElement]:
        """The visible element that holds the text the page declares in its schema.org
        data (a product's description), when it lies outside ``top``: shop pages spread
        their content over separate boxes (a description tab, a features box). The text
        kept is the page's own, with its real location; the data only points to it."""
        found: set[HtmlElement] = set()
        for text in self._declared_texts():
            want = _word_bag(text)
            box = self._declared_box(text, want, sum(want.values()))
            if box is None:
                continue
            inside = box is top or any(a is top for a in box.iterancestors())
            holds_top = any(a is box for a in top.iterancestors())
            if holds_top:
                continue
            if self._skipped_or_under_skipped(box, self.root):  # in a slide-over panel
                self._unskip |= {box, *box.iterancestors()}
            if not inside:
                found.add(box)
        return found

    def _declared_enclosing(self, top: HtmlElement) -> HtmlElement | None:
        """The declared description's box when it holds ``top`` close by (at most
        DECLARED_LEVELS up): ``top`` won the vote as one panel inside it ("good to know"
        inside the product-details tab), and the whole box is the content."""
        if not DECLARED_ENCLOSING:
            return None
        near = list(top.iterancestors())[:DECLARED_LEVELS]
        for text in self._declared_texts():
            want = _word_bag(text)
            box = self._declared_box(text, want, sum(want.values()))
            if box is not None and box is not top and any(a is box for a in near):
                return box
        return None

    def _declared_box(self, text: str, want: Counter[str], total: int) -> HtmlElement | None:
        """The first visible, not skipped box holding most of ``text`` (pages often show a
        description twice: in a slide-over panel and in the page); failing that, the box
        in a slide-over panel, when that is the only place the page shows it."""
        fallback: HtmlElement | None = None
        for probe in _probes(text):
            for start, holder_text in self._text_holders():
                if probe not in holder_text:
                    continue
                el = start
                for _ in range(DECLARED_LEVELS):  # up to the box holding most of the text
                    got = _word_bag(_norm(el.text_content()))
                    if sum((got & want).values()) >= DECLARED_SHARE * total:
                        break
                    parent = el.getparent()
                    if parent is None or parent.tag in ("body", "html"):
                        break
                    el = parent
                else:
                    continue
                if not self._skipped_or_under_skipped(el, self.root):
                    return el
                if fallback is None and self._in_panel(el):
                    fallback = el
        return fallback if OPENABLE_PANELS else None

    @staticmethod
    def _in_panel(el: HtmlElement) -> bool:
        """Inside a slide-over or dialog panel that a button on the page opens."""
        return any(
            a.tag in ("aside", "dialog") or (a.get("role") or "").lower() == "dialog"
            for a in el.iterancestors()
        )

    def _declared_texts(self) -> list[str]:
        if self._declared_cache is None:
            self._declared_cache = declared_texts(self.root)
        return self._declared_cache

    def _text_holders(self) -> list[tuple[HtmlElement, str]]:
        """Paragraph-like elements with their normalised text, in page order (cached)."""
        if self._holders is None:
            self._holders = [
                (el, " ".join(_norm(el.text_content()).split()))
                for el in self.root.iter("p", "li", "span", "div", "td", "dd")
                if el.find(".//p") is None and el.find(".//div") is None
            ]
        return self._holders

    def _lookalikes(self, top: HtmlElement) -> set[HtmlElement]:
        """Repeated containers with the same tag and class as ``top`` (split articles).

        Sites such as NYT or Wired wrap every few paragraphs in a new copy of the same
        container; each copy that holds prose belongs to the article.
        """
        cls = top.get("class")
        if not cls:
            return set()
        found: set[HtmlElement] = set()
        for anc in list(top.iterancestors())[:LOOKALIKE_LEVELS]:
            if anc.tag in ("body", "html"):
                break
            for el in anc.iter(top.tag):
                if el is top or el.get("class") != cls or el in found:
                    continue
                if self._is_skipped(el) or self._link_density(el) >= 0.5:
                    continue
                if self._prose_chars(el) >= 80:
                    found.add(el)
        return found

    def _series(self, top: HtmlElement) -> set[HtmlElement]:
        """Posts of a series that holds ``top`` (a live blog: every update in its own copy
        of the same container; an encyclopedia article: every section in its own
        <section>). Each kept post holds prose and few links."""
        for anc in [top, *list(top.iterancestors())[:SERIES_LEVELS]]:
            parent = anc.getparent()
            cls = anc.get("class")
            if parent is None or anc.tag in ("body", "html"):
                continue
            if not cls and anc.tag not in ("section", "article"):  # a plain <div> says nothing
                continue
            posts = [
                sib
                for sib in parent
                if sib is not anc
                and _is_element(sib)
                and sib.tag == anc.tag
                and sib.get("class") == cls
                and not self._is_skipped(sib)
                and self._link_density(sib) < 0.3
                and self._prose_chars(sib) >= SERIES_PROSE
            ]
            if len(posts) >= 2:
                return {anc, *posts}
        return set()

    def _restrict_to(self, keep: set[HtmlElement]) -> HtmlElement:
        """Use the closest common ancestor of ``keep`` and skip everything off-path."""
        chains = [[k, *k.iterancestors()] for k in keep]
        common = set(chains[0])
        for chain in chains[1:]:
            common &= set(chain)
        lca = next(a for a in chains[0] if a in common)
        path: set[HtmlElement] = set()
        for k in keep:
            for a in k.iterancestors():
                if a is lca:
                    break
                path.add(a)
        self._keep_roots, self._keep_path, self._lca = keep, path, lca
        return lca

    def _prose_chars(self, el: HtmlElement) -> int:
        """Characters in <p> paragraphs that read like prose (long enough, few links)."""
        total = 0
        for p in el.iter("p"):
            text = _norm(p.text_content()).strip()
            if len(text) >= 40 and self._link_density(p) < 0.5:
                total += len(text)
        return total

    def _prior(self, el: HtmlElement) -> float:
        """Starting score from the tag and from class/id words."""
        tag = el.tag
        score = {"div": 5.0, "article": 10.0, "main": 5.0, "section": 3.0, "pre": 3.0,
                 "td": 3.0, "blockquote": 3.0}.get(tag, 0.0)  # fmt: skip
        if tag in ("address", "ol", "ul", "dl", "dd", "dt", "li", "form"):
            score -= 3
        elif tag in HEADINGS or tag == "th":
            score -= 5
        for attr in ("class", "id"):
            value = (el.get(attr) or "").lower()
            if not value:
                continue
            parts = {part for w in re.split(r"[\s_]+", value) for part in w.split("-")}
            if parts & CONTENT_WORDS:
                score += 25
            if parts & BOILERPLATE_WORDS:
                score -= 25
        return score

    def _link_density(self, el: HtmlElement) -> float:
        cached = self._density_cache.get(el)
        if cached is None:
            text = len(_norm(el.text_content()).strip())
            links = sum(len(_norm(a.text_content()).strip()) for a in el.iter("a"))
            cached = links / text if text else 0.0
            self._density_cache[el] = cached
        return cached

    @staticmethod
    def _own_text(el: HtmlElement) -> str:
        """Text that belongs to ``el`` itself: its text, inline children and tails."""
        parts = [el.text or ""]
        for child in el:
            if _is_element(child) and child.tag not in BLOCK_TAGS and child.tag not in SKIP_TAGS:
                parts.append(_text_without_skipped(child))
            parts.append(child.tail or "")
        return " ".join(parts).strip()

    def _paragraph_like(self, body: HtmlElement) -> Iterator[HtmlElement]:
        """<p>, <pre>, <blockquote>, plus <div>/<section>/<td> that hold prose directly, and
        list items holding a sentence of their own (a recipe's method steps).

        Many CMSs (CNN, forums, older blogs) use <div> or <br>-separated text instead of <p>.
        """
        for el in body.iter():
            if not _is_element(el):
                continue
            if (
                el.tag in _PARA_TAGS
                or (el.tag in ("div", "section", "td") and len(_norm(self._own_text(el))) >= 25)
                or (
                    el.tag == "li"
                    and _parent_tag(el) in LI_VOTING_LISTS
                    and len(_norm(self._own_text(el)).strip()) >= LI_PROSE_CHARS
                )
            ):
                yield el

    # ------------------------------------------------------------- emission
    def _path(self, el: HtmlElement) -> str:
        path = self.tree.getpath(el)
        return f"{self.path_prefix}{path}" if self.path_prefix else path

    def _emit(self, btype: BlockType, text: str, el: HtmlElement, level: int | None = None) -> None:
        text = text.strip()
        if text:
            self.blocks.append(RawBlock(btype, text, self._path(el), level, self.kind))

    def _emit_paragraph(self, text: str, el: HtmlElement) -> None:
        text = _clean_lines(text)
        if not text:
            return
        btype = BlockType.IMAGE if re.fullmatch(r"!\[[^\]]*\]\([^)]*\)", text) else None
        self._emit(btype or BlockType.PARAGRAPH, text, el)

    # ------------------------------------------------------------ block flow
    def _flow(self, el: HtmlElement) -> None:
        """Walk a container: block children become blocks, loose inline runs paragraphs."""
        buf: list[str] = [_norm(el.text)]
        for child in el:
            if _is_element(child) and not self._is_skipped(child):
                if child.tag in BLOCK_TAGS:
                    self._emit_paragraph("".join(buf), el)
                    buf = []
                    self._block(child)
                else:
                    buf.append(self._inline_node(child))
            buf.append(_norm(child.tail))
        self._emit_paragraph("".join(buf), el)

    def _block(self, el: HtmlElement) -> None:
        tag = el.tag
        if tag in HEADINGS:
            level = int(tag[1])
            text = markdown_to_plain(self._inline_children(el))
            if text:
                self._emit(BlockType.HEADING, f"{'#' * level} {text}", el, level)
        elif tag == "p":
            self._emit_paragraph(self._inline_children(el), el)
        elif tag in ("ul", "ol"):
            self._emit(BlockType.LIST, self._render_list(el, 0), el)
        elif tag == "dl":
            self._emit(BlockType.LIST, self._render_dl(el), el)
        elif tag == "pre":
            self._emit(BlockType.CODE, self._render_pre(el), el)
        elif tag == "table":
            self._table(el)
        elif tag == "blockquote":
            self._blockquote(el)
        elif tag == "hr":
            return
        else:
            self._flow(el)

    def _render_pre(self, el: HtmlElement) -> str:
        code = el.find(".//code")
        lang = ""
        for node in (code, el):
            if node is not None and (m := _LANG_CLASS.search(node.get("class") or "")):
                lang = m.group(1)
                break
        text = el.text_content().strip("\n")
        fence = "```"
        while fence in text:
            fence += "`"
        return f"{fence}{lang}\n{text}\n{fence}"

    def _render_list(self, el: HtmlElement, depth: int) -> str:
        ordered = el.tag == "ol"
        try:
            n = int(el.get("start") or 1)
        except ValueError:
            n = 1
        lines: list[str] = []
        for li in el:
            if not _is_element(li) or li.tag != "li" or self._is_skipped(li):
                continue
            nested: list[HtmlElement] = []
            text = _clean_lines(self._inline_children(li, nested_lists=nested)).replace("\n", " ")
            marker = f"{n}." if ordered else "-"
            n += 1
            lines.append(f"{'  ' * depth}{marker} {text}".rstrip())
            for sub in nested:
                rendered = self._render_list(sub, depth + 1)
                if rendered:
                    lines.append(rendered)
        return "\n".join(lines)

    def _render_dl(self, el: HtmlElement) -> str:
        lines: list[str] = []
        for child in el:
            if not _is_element(child) or self._is_skipped(child):
                continue
            text = _clean_lines(self._inline_children(child)).replace("\n", " ")
            if not text:
                continue
            if child.tag == "dt":
                lines.append(f"**{markdown_to_plain(text)}**")
            elif child.tag == "dd":
                lines.append(f": {text}")
        return "\n".join(lines)

    def _table(self, el: HtmlElement) -> None:
        if el.find(".//table") is not None:  # layout table: treat as a container
            self._flow(el)
            return
        rows: list[list[str]] = []
        for tr in el.iter("tr"):
            row: list[str] = []
            for cell in tr:
                if not _is_element(cell) or cell.tag not in ("td", "th"):
                    continue
                text = _clean_lines(self._inline_children(cell)).replace("\n", " ")
                row.append(text.replace("|", "\\|"))
                try:
                    span = int(cell.get("colspan") or 1)
                except ValueError:
                    span = 1
                row.extend([""] * (min(span, 50) - 1))
            if any(row):
                rows.append(row)
        if not rows:
            return
        width = max(len(r) for r in rows)
        if width == 1:  # single-column tables are layout, not data
            self._flow(el)
            return
        caption = el.find("caption")
        if caption is not None:
            self._emit_paragraph(self._inline_children(caption), caption)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        self._emit(BlockType.TABLE, "\n".join(lines), el)

    def _blockquote(self, el: HtmlElement) -> None:
        saved = self.blocks
        self.blocks = []
        self._flow(el)
        inner, self.blocks = self.blocks, saved
        text = "\n\n".join(b.text for b in inner)
        quoted = "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))
        self._emit(BlockType.QUOTE, quoted, el)

    # -------------------------------------------------------------- inline
    def _inline_children(
        self, el: HtmlElement, nested_lists: list[HtmlElement] | None = None
    ) -> str:
        parts = [_norm(el.text)]
        for child in el:
            if _is_element(child) and not self._is_skipped(child):
                if nested_lists is not None and child.tag in ("ul", "ol"):
                    nested_lists.append(child)
                else:
                    parts.append(self._inline_node(child, nested_lists))
            parts.append(_norm(child.tail))
        return "".join(parts)

    @staticmethod
    def _wrap(inner: str, left: str, right: str | None = None) -> str:
        core = inner.strip()
        if not core:
            return inner
        lead = " " if inner[:1].isspace() else ""
        trail = " " if inner[-1:].isspace() else ""
        return f"{lead}{left}{core}{right if right is not None else left}{trail}"

    def _abs(self, url: str) -> str:
        return urljoin(self.base_url, url) if self.base_url else url

    def _inline_node(self, el: HtmlElement, nested_lists: list[HtmlElement] | None = None) -> str:
        tag = el.tag
        if tag == "br":
            return "\n"
        if tag == "img":
            src = el.get("src") or el.get("data-src") or ""
            if not src or src.startswith("data:") or el.get("width") == "1":
                return ""
            alt = _norm(el.get("alt")).strip().replace("]", "")
            return f"![{alt}]({self._abs(src)})"
        if tag in ("code", "kbd", "samp", "tt"):
            text = _norm(el.text_content())
            tick = "``" if "`" in text else "`"
            return self._wrap(text, tick)
        # Nested lists inside block wrappers (e.g. <li><div><ul>) still become sub-lists.
        inner = self._inline_children(el, nested_lists if tag in BLOCK_TAGS else None)
        if tag == "a":
            href = (el.get("href") or "").strip()
            self.link_chars += len(markdown_to_plain(inner))
            if not href or href.startswith(("javascript:", "#")) or not inner.strip():
                return inner
            return self._wrap(inner, "[", f"]({self._abs(href)})")
        if tag in ("strong", "b"):
            return self._wrap(inner, "**")
        if tag in ("em", "i", "cite"):
            return self._wrap(inner, "*")
        if tag in ("del", "s", "strike"):
            return self._wrap(inner, "~~")
        if tag in BLOCK_TAGS:
            return f" {inner} "
        return inner


def extract_html(
    root: HtmlElement,
    base_url: str | None,
    *,
    method: str = "http",
    include_comments: bool = False,
    include_references: bool = False,
    full_page: bool = False,
) -> Extraction:
    """Main content as Markdown blocks; ``full_page`` keeps every visible part of the
    page (navigation, sidebars, footer) instead. ``include_references=True`` keeps
    footnote lists (sources the text cites), which are left out by default."""
    return HtmlExtractor(
        root, base_url, full_page=full_page, include_references=include_references
    ).extract(method, include_comments=include_comments and not full_page)


def extract_fragment(
    fragment_html: str, base_url: str | None, *, path_prefix: str, kind: str
) -> list[RawBlock]:
    """Extract blocks from an HTML fragment (e.g. HTML stored inside JSON)."""
    root = parse_html(f"<html><body>{fragment_html}</body></html>")
    extractor = HtmlExtractor(root, base_url, path_prefix=path_prefix, kind=kind)
    body = root.find("body")
    extractor._container = body if body is not None else root
    extractor._flow(extractor._container)
    return extractor.blocks
