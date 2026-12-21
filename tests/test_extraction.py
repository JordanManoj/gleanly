from __future__ import annotations

from gleanly.clean import extract_html, extract_metadata, iter_json_ld, parse_html
from gleanly.client import assemble
from gleanly.models import BlockType

from .conftest import fixture_text


def _article():
    root = parse_html(fixture_text("article.html"))
    return root, extract_html(root, "https://fieldnotes.example/guides/tide-pools", method="http")


def test_main_content_drops_boilerplate() -> None:
    _, ex = _article()
    md, _ = assemble(ex.blocks, "u")
    assert md.startswith("# Understanding Tide Pools")
    for junk in ("cookies", "About", "Another article", "editors@example.org", "Copyright"):
        assert junk not in md


def test_structure_is_preserved() -> None:
    _, ex = _article()
    md, _ = assemble(ex.blocks, "u")
    assert "## Zones of the shore" in md
    assert "- The **spray zone** is wetted only by waves." in md
    assert "- The *high intertidal* zone" in md
    assert "| Zone | Max temp (C) |\n| --- | --- |\n| Spray | 34 |" in md
    assert "```python\ndef daily_max(readings):\n    return max(readings)\n```" in md
    assert "> Every tide pool is a world in miniature." in md


def test_relative_links_are_made_absolute() -> None:
    _, ex = _article()
    md, _ = assemble(ex.blocks, "u")
    assert "[guide to rocky shores](https://fieldnotes.example/guides/rocky-shores)" in md


def test_block_types_and_heading_levels() -> None:
    _, ex = _article()
    types = [b.type for b in ex.blocks]
    for t in (BlockType.HEADING, BlockType.PARAGRAPH, BlockType.LIST, BlockType.TABLE):
        assert t in types
    assert BlockType.CODE in types
    assert BlockType.QUOTE in types
    assert [b.level for b in ex.blocks if b.type is BlockType.HEADING] == [1, 2, 2]


def test_provenance_spans_and_xpaths() -> None:
    root, ex = _article()
    md, blocks = assemble(ex.blocks, "https://fieldnotes.example/x")
    tree = root.getroottree()
    for block in blocks:
        p = block.provenance
        assert md[p.char_start : p.char_end] == block.text
        assert p.source == "https://fieldnotes.example/x"
        assert p.dom_path is not None
        assert tree.xpath(p.dom_path), f"XPath {p.dom_path} does not resolve"
    h1 = tree.xpath(blocks[0].provenance.dom_path)[0]
    assert h1.tag == "h1"


def test_metadata() -> None:
    root = parse_html(fixture_text("article.html"))
    meta = extract_metadata(
        root, url="https://fieldnotes.example/guides/tide-pools", json_ld=iter_json_ld(root)
    )
    assert meta.title == "Understanding Tide Pools"
    assert meta.description == "A field guide to the ecology of rocky intertidal zones."
    assert meta.language == "en"
    assert meta.canonical_url == "https://fieldnotes.example/guides/tide-pools"
    assert meta.author == "Field Notes Staff"
    assert meta.published_at == "2025-03-14T09:00:00Z"
    assert meta.site_name == "Field Notes"
    assert meta.structured_data[0]["@type"] == "Article"


def test_metadata_falls_back_to_json_ld() -> None:
    html = (
        '<html><head><script type="application/ld+json">'
        '{"@type": "Article", "headline": "From LD", "author": [{"name": "A"}, {"name": "B"}],'
        ' "datePublished": "2024-01-02"}</script></head><body></body></html>'
    )
    root = parse_html(html)
    meta = extract_metadata(root, url=None, json_ld=iter_json_ld(root))
    assert meta.title == "From LD"
    assert meta.author == "A, B"
    assert meta.published_at == "2024-01-02"


def test_parse_html_tolerates_junk() -> None:
    for text in ("", "   ", '<?xml version="1.0"?><html><body><p>x</p></body></html>'):
        root = parse_html(text)
        assert root.tag == "html"


def test_invalid_json_ld_is_ignored() -> None:
    root = parse_html('<script type="application/ld+json">{not json</script>')
    assert iter_json_ld(root) == []


# ---------------------------------------------------------------- benchmark-driven rules

_PROSE = (
    "Researchers measured the tide every hour for a full year, and the data shows a clear "
    "seasonal pattern that matches the predictions of the original model."
)


def _md(html: str) -> str:
    root = parse_html(html)
    md, _ = assemble(extract_html(root, "https://x.example/a").blocks, "u")
    return md


def test_split_article_sections_are_merged() -> None:
    sections = "".join(
        f'<div class="ad"><p>Advertisement {i}</p></div>'
        f'<section><div class="story-body"><p>Part {i}. {_PROSE}</p>'
        f"<p>More {i}. {_PROSE}</p></div></section>"
        for i in range(4)
    )
    md = _md(f"<html><body><article>{sections}</article><aside>Popular</aside></body></html>")
    for i in range(4):
        assert f"Part {i}." in md
    assert "Advertisement" not in md
    assert "Popular" not in md


def test_wrapper_class_words_do_not_drop_the_article() -> None:
    body = "".join(f"<p>{_PROSE} ({i})</p>" for i in range(6))
    html = (
        '<html><body><div class="l-sidebar-fixed l-article-body-segment has-share">'
        f"{body}</div></body></html>"
    )
    assert "(5)" in _md(html)


def test_whole_page_form_is_kept_but_search_form_dropped() -> None:
    body = "".join(f"<p>{_PROSE} ({i})</p>" for i in range(6))
    html = (
        '<html><body><form id="aspnetForm"><form class="search"><input name="q">'
        f"<p>Search the site</p></form><div>{body}</div></form></body></html>"
    )
    md = _md(html)
    assert "(5)" in md
    assert "Search the site" not in md


def test_captions_bylines_and_link_strips_are_dropped() -> None:
    body = "".join(f"<p>{_PROSE} ({i})</p>" for i in range(5))
    related = "".join(f'<li><a href="/s{i}">Related story number {i}</a></li>' for i in range(6))
    html = (
        "<html><body><article>"
        '<div class="byline">By Jane Reporter</div>'
        '<figure><img src="a.jpg" alt=""><figcaption>A tide pool at dawn.</figcaption></figure>'
        f'{body}<ul class="list">{related}</ul>'
        "</article></body></html>"
    )
    md = _md(html)
    assert "(4)" in md
    for junk in ("Jane Reporter", "tide pool at dawn", "Related story"):
        assert junk not in md


def test_div_paragraphs_count_for_container_choice() -> None:
    paras = "".join(f'<div class="zn-body__paragraph">{_PROSE} ({i})</div>' for i in range(6))
    html = (
        '<html><body><div class="nav"><a href="/">Home</a></div>'
        f'<div class="l-container">{paras}</div></body></html>'
    )
    md = _md(html)
    assert "(0)" in md
    assert "(5)" in md
    assert "Home" not in md


_PROSE = "Tide pools hold water when the sea goes out, and small animals live in them, too. "


def _text(html: str) -> str:
    return "\n".join(b.text for b in extract_html(parse_html(html), None).blocks)


def test_faq_list_is_taken_whole_not_one_answer() -> None:
    items = "".join(
        f"<li><strong>Question {i}?</strong> {_PROSE * (6 if i == 3 else 2)}</li>" for i in range(5)
    )
    html = f"<html><body><nav><a href='/'>Home</a></nav><div><ol>{items}</ol></div></body></html>"
    text = _text(html)
    assert all(f"Question {i}?" in text for i in range(5))


def test_cookie_notice_is_never_the_content() -> None:
    notice = (
        "<div class='box'><p>We use cookies to personalise content and ads, to provide social "
        "media features and to analyse our traffic, and we share it with partners.</p></div>"
    )
    html = f"<html><body>{notice}<div><p>{_PROSE * 3}</p><p>{_PROSE * 2}</p></div></body></html>"
    text = _text(html)
    assert "Tide pools" in text
    assert "cookies" not in text


def test_page_of_data_tables_keeps_the_tables() -> None:
    from gleanly.clean.blocks import with_tables

    rows = "".join(f"<tr><td>Week {i}</td><td>NYG</td><td>{i * 7}</td></tr>" for i in range(1, 9))
    html = (
        "<html><body><div class='login'>Register or Login to customize</div>"
        f"<table><tr><th>Week</th><th>Opp.</th><th>Yds</th></tr>{rows}</table></body></html>"
    )
    root = parse_html(html)
    out = with_tables(extract_html(root, None), root, None)
    text = "\n".join(b.text for b in out.blocks)
    assert "| Week 8 | NYG | 56 |" in text


ARTICLE = (
    "<p>The council voted on Thursday to join the flood warning network, ending years "
    "in which each town bought and kept its own river gauges.</p>"
    "<p>Sirens will sound in all four towns when any gauge passes the red line, and "
    "text alerts will give the expected peak time and level.</p>"
)


def test_unknown_tag_in_head_does_not_hide_the_page() -> None:
    # libxml2 keeps everything after an unknown tag in <head>; browsers show it as the body
    html = f"<html><head><title>T</title><mbox><div>{ARTICLE}</div></head></html>"
    root = parse_html(html)
    assert [c.tag for c in root] == ["head", "body"]
    assert "Sirens will sound" in " ".join(b.text for b in extract_html(root, None).blocks)


def test_second_html_tag_is_merged_into_one_body() -> None:
    # a page that ends and starts again: libxml2 leaves several heads and bodies side by side
    html = (
        "<html><head></head><body><p>Menu</p></body></html><script>x</script>"
        f"<html><head><title>x</title></head><body><div>{ARTICLE}</div></body></html>"
    )
    root = parse_html(html)
    assert [c.tag for c in root] == ["head", "body"]
    assert "Sirens will sound" in " ".join(b.text for b in extract_html(root, None).blocks)


def test_content_inside_a_second_head_is_kept() -> None:
    # The tree newer libxml2 versions build for a page that starts again: the second
    # page's content inside its <head>. Built by hand so every platform checks it.
    from lxml import html as lxml_html

    from gleanly.clean.html import _repair

    root = lxml_html.document_fromstring("<html><head></head><body><p>Menu</p></body></html>")
    second = lxml_html.Element("head")
    lxml_html.etree.SubElement(second, "title").text = "x"
    second.append(lxml_html.fragment_fromstring(f"<div>{ARTICLE}</div>"))
    root.append(second)
    _repair(root)
    assert [c.tag for c in root] == ["head", "body"]
    assert "Sirens will sound" in " ".join(b.text for b in extract_html(root, None).blocks)


def test_live_blog_keeps_every_update() -> None:
    post = (
        # nested as deep as real live blogs: the repeated post is far above the paragraphs
        '<article class="post"><div class="post-in"><div class="wrap"><div class="body">'
        '<div class="text"><div class="section"><div class="content">'
        "<p>Update {n}: crews reopened the river road at noon, and the council said the "
        "pumps would run through the night, while volunteers filled sandbags by the bridge "
        "for the second day in a row.</p><p>Residents were asked to keep off the levee, "
        "since the water was still rising slowly, and to follow the alerts.</p>"
        "</div></div></div></div></div></div></article>"
    )
    html = (
        "<html><body><nav><a href='/'>Home</a></nav><main><div class='stream'>"
        + "".join(post.format(n=n) for n in range(1, 5))
        + "</div></main><footer>Contact us</footer></body></html>"
    )
    text = " ".join(b.text for b in extract_html(parse_html(html), None).blocks)
    for n in range(1, 5):
        assert f"Update {n}:" in text
    assert "Contact us" not in text


def test_list_page_keeps_its_annotated_lists() -> None:
    def ruler(n: int) -> str:
        return (
            f"<li><a href='/wiki/Land_{n}'>Land {n}</a><ul><li>King: "
            f"<a href='/wiki/Ruler_{n}'>Ruler Number {n}</a> (10{n}0-11{n}0)</li></ul></li>"
        )

    html = (
        "<html><body><nav><ul><li><a href='/a'>Home</a></li><li><a href='/b'>About</a></li>"
        "<li><a href='/c'>Contact</a></li></ul></nav><main><h1>Rulers in 1091</h1>"
        "<section><h2>Africa</h2><ul>" + "".join(ruler(n) for n in range(1, 4)) + "</ul>"
        "</section><section><h2>Asia</h2><ul>" + "".join(ruler(n) for n in range(4, 8)) + "</ul>"
        "</section><section><h2>Sources</h2><ol>"
        + "".join(
            f"<li><a href='#back{n}'>^</a> <a href='https://news.example/{n}'>Report {n} in "
            "a newspaper of the time</a> 1091</li>"
            for n in range(3)
        )
        + "</ol></section></main></body></html>"
    )
    text = " ".join(b.text for b in extract_html(parse_html(html), "https://wiki.example/x").blocks)
    for n in range(1, 8):
        assert f"Ruler Number {n}" in text
    assert "Contact" not in text
    assert "newspaper of the time" not in text


def test_login_overlay_does_not_beat_a_short_article() -> None:
    para = (
        "<p>The singer said on Tuesday that the tour would go ahead in the spring, after "
        "months of talks with the venues, and that tickets bought last year stay valid.</p>"
    )
    overlay = (
        "<section class='public-login'><div class='overlay-content'>"
        + "<p>Sign in, or sign up, with Google, Apple, Facebook, X, or email, and we will "
        "send a confirmation email, which you open, read, and click, within a day.</p>"
        * 2
        + "</div></section>"
    )
    html = f"<html><body><article>{para * 3}</article>{overlay}</body></html>"
    text = " ".join(b.text for b in extract_html(parse_html(html), None).blocks)
    assert "tour would go ahead" in text
    assert "confirmation email" not in text


def test_footnote_list_left_out_only_when_asked() -> None:
    from gleanly.clean import extract_html, parse_html

    prose = "".join(
        f"<p id='p{n}'>Paragraph {n} of the article, with a claim that needs a source and "
        f"gets one<sup id='ref{n}'><a href='#note{n}'>[{n}]</a></sup>, then carries on.</p>"
        for n in range(1, 5)
    )
    toc = (
        "<ol class='toc'>"
        + "".join(f"<li><a href='#s{n}'>Section {n} of the article</a></li>" for n in range(1, 4))
        + "</ol>"
    )
    notes = (
        "<ol>"
        + "".join(
            f"<li id='note{n}'><a href='#ref{n}'>↑</a> Source number {n}, a book, page {n}.</li>"
            for n in range(1, 5)
        )
        + "</ol>"
    )
    sections = "".join(f"<h2 id='s{n}'>Section {n}</h2>" for n in range(1, 2))
    page = (
        f"<html><body><article><h1>Topic</h1>{toc}{sections}{prose}{notes}</article></body></html>"
    )

    kept = " ".join(b.text for b in extract_html(parse_html(page), None).blocks)
    assert "Source number 4" in kept
    dropped = " ".join(
        b.text for b in extract_html(parse_html(page), None, include_references=False).blocks
    )
    assert "Source number" not in dropped
    assert "Paragraph 4 of the article" in dropped
