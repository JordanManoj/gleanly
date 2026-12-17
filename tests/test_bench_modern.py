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


def test_structured_key_keeps_only_visible_recipe_lines() -> None:
    structured = pytest.importorskip("bench.structured")
    import json

    steps = [
        {"@type": "HowToStep", "text": f"Step {n}: stir the pot well and wait"} for n in range(6)
    ]
    data = {
        "@graph": [
            {
                "@type": "Recipe",
                "recipeIngredient": ["two cups of flour", "a hidden secret spice blend"],
                "recipeInstructions": [{"@type": "HowToSection", "itemListElement": steps}],
            }
        ]
    }
    visible = "".join(f"<p>{s['text']}</p>" for s in steps) + "<p>two cups of flour</p>"
    html = (
        f'<html><head><script type="application/ld+json">{json.dumps(data)}</script></head>'
        f"<body>{visible}</body></html>"
    )
    assert len(structured.key_lines("recipe", html)) == 8
    key = structured.visible_key("recipe", html)
    assert "two cups of flour" in key
    assert "Step 5" in key
    assert "secret spice" not in key
