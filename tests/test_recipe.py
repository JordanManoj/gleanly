"""Recipe pages: the recipe from schema.org JSON-LD when the page text lacks it."""

from __future__ import annotations

import json
from pathlib import Path

from gleanly import load
from gleanly.clean import parse_html
from gleanly.clean.recipe import find_recipe

INGREDIENTS = ["2 ripe pears", "1 tsp ground cinnamon", "1 tbsp lemon juice", "a pinch of salt"]
RECIPE = {
    "@context": "https://schema.org",
    "@graph": [
        {"@type": "WebPage", "name": "Spiced pear crisps"},
        {
            "@type": ["Recipe"],
            "name": "Spiced pear crisps",
            "recipeYield": ["4", "4 servings"],
            "totalTime": "PT2H10M",
            "recipeIngredient": INGREDIENTS,
            "recipeInstructions": [
                {
                    "@type": "HowToSection",
                    "name": "Prepare",
                    "itemListElement": [
                        {
                            "@type": "HowToStep",
                            "text": "Heat the oven to 120C &amp; line two trays.",
                        },
                        {
                            "@type": "HowToStep",
                            "text": "Slice the pears <b>thinly</b>, core and all.",
                        },
                    ],
                },
                {"@type": "HowToStep", "text": "Bake for two hours, turning once, until crisp."},
            ],
        },
    ],
}
STORY = (
    "<p>These crisps started as a way to use up a glut of pears from the tree in the garden, "
    "and they have become the snack everyone in the house asks for, all through autumn.</p>"
)


def _ld(obj: object) -> str:
    return f'<script type="application/ld+json">{json.dumps(obj)}</script>'


def test_find_recipe_reads_sections_steps_and_markup() -> None:
    found = find_recipe(parse_html(f"<html><head>{_ld(RECIPE)}</head><body></body></html>"))
    assert found is not None
    info, path = found
    assert path.endswith("script")
    assert info.name == "Spiced pear crisps"
    assert info.recipe_yield == "4"
    assert info.total_time == "PT2H10M"
    assert info.ingredients == INGREDIENTS
    assert info.steps == [
        "Prepare:",
        "Heat the oven to 120C & line two trays.",
        "Slice the pears thinly, core and all.",
        "Bake for two hours, turning once, until crisp.",
    ]


def test_missing_recipe_card_is_added_from_structured_data(tmp_path: Path) -> None:
    # The card is a widget of short lines the extractor does not take for the content.
    card = (
        "<div class='card' aria-hidden='true'>"
        + "".join(f"<span>{x}</span>" for x in INGREDIENTS)
        + "</div>"
    )
    page = (
        f"<html><head><title>Spiced pear crisps</title>{_ld(RECIPE)}</head><body>"
        f"<article><h1>Spiced pear crisps</h1>{STORY * 3}</article>{card}</body></html>"
    )
    path = tmp_path / "recipe.html"
    path.write_text(page, encoding="utf-8")
    doc = load(str(path))
    assert doc.metadata.recipe is not None
    md = doc.markdown
    assert "## Ingredients\n\n- 2 ripe pears" in md
    assert "## Method\n\n**Prepare:**\n1. Heat the oven" in md
    assert "3. Bake for two hours" in md
    method = next(b for b in doc.blocks if b.text.startswith("**Prepare:**"))
    assert "schema.org Recipe" in (method.provenance.dom_path or "")


def test_recipe_already_on_the_page_is_not_repeated(tmp_path: Path) -> None:
    items = "".join(f"<li>{x}</li>" for x in INGREDIENTS)
    steps = (
        "<ol><li>Heat the oven to 120C &amp; line two trays.</li>"
        "<li>Slice the pears thinly, core and all.</li>"
        "<li>Bake for two hours, turning once, until crisp.</li></ol>"
    )
    page = (
        f"<html><head>{_ld(RECIPE)}</head><body><article><h1>Spiced pear crisps</h1>{STORY}"
        f"<h2>Ingredients</h2><ul>{items}</ul><h2>Method</h2>{steps}</article></body></html>"
    )
    path = tmp_path / "recipe.html"
    path.write_text(page, encoding="utf-8")
    doc = load(str(path))
    assert doc.metadata.recipe is not None
    assert doc.markdown.count("2 ripe pears") == 1
    assert doc.markdown.count("Bake for two hours") == 1


def test_ingredient_list_beside_the_method_is_kept() -> None:
    from gleanly.clean import extract_html

    steps = "".join(
        f"<li><div class='step'><p>Step {n}: heat the oil in a wide pan, add the onions and "
        "cook them gently, stirring now and then, until soft and golden.</p></div></li>"
        for n in range(1, 5)
    )
    ingredients = (
        "<ul class='ingredients'><li>2 tbsp <a href='/glossary/olive-oil'>olive oil</a></li>"
        "<li>375g pack shortcrust pastry</li><li>½ lemon, juiced</li><li>3 large eggs</li></ul>"
    )
    rating = (
        "<ul class='rate'>"
        + "".join(f"<li><button>{n} star</button></li>" for n in range(1, 6))
        + "</ul>"
    )
    related = (
        "<ul class='related'>"
        + "".join(f"<li><a href='/n{n}'>{n} ways to cook with leeks</a></li>" for n in range(3, 7))
        + "</ul>"
    )
    page = (
        "<html><body><main><h1>Onion tart</h1><div class='recipe'>"
        f"<section>{ingredients}{rating}</section><section><ol>{steps}</ol></section>"
        f"{related}</div></main></body></html>"
    )
    text = " ".join(b.text for b in extract_html(parse_html(page), None).blocks)
    assert "Step 4: heat the oil" in text
    assert "375g pack shortcrust pastry" in text
    assert "olive oil" in text
    assert "star" not in text
    assert "ways to cook with leeks" not in text
