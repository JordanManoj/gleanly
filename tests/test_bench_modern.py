from __future__ import annotations

import pytest

modern = pytest.importorskip("bench.modern")


def test_markdown_text_keeps_what_a_reader_sees() -> None:
    md = (
        "---\ntitle: Fetch API\nslug: Web/API/Fetch_API\n---\n\n"
        '{{DefaultAPISidebar("Fetch API")}}\n<!-- editor note -->\n'
        "The **Fetch API** lets you [request resources](/en-US/docs/Web/API/Request).\n\n"
        "![diagram](fetch.png)\n\n```js\nfetch(url).then(r => r.json());\n```\n"
        "{{< note >}}Use `await` in async code.{{< /note >}}\n| a | b |\n"
    )
    text = modern.markdown_text(md)
    for kept in ("The", "Fetch API", "request resources", "fetch(url)", "Use", "await"):
        assert kept in text
    for gone in ("slug", "DefaultAPISidebar", "editor note", "/en-US/docs", "fetch.png", "**", "|"):
        assert gone not in text


def test_pages_are_picked_by_hash_not_by_hand() -> None:
    a = modern.Entry("mdn", "en", "https://example.org/a", "k")
    b = modern.Entry("mdn", "en", "https://example.org/b", "k")
    assert sorted([b, a], key=lambda e: modern._rank(e.url)) == sorted(
        [a, b], key=lambda e: modern._rank(e.url)
    )
    assert a.id != b.id
    assert len(a.id) == 16
