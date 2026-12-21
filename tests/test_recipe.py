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


def test_method_steps_in_plain_list_items_beat_a_signup_form() -> None:
    from gleanly.clean import extract_html

    form = (
        "<div class='header'><div class='auth'>"
        "<p>Share your review and contribute to our community!</p>"
        "<p>Save and access your favourite recipes and products.</p></div></div>"
    )
    steps = "".join(
        f"<li>Step {n}: heat two tablespoons of olive oil in a large pan over a medium heat, add "
        "the pancetta and the fennel seeds, then fry for three minutes, stirring now and then.</li>"
        for n in range(1, 6)
    )
    ingredients = (
        "<div class='ingredients'>"
        + "".join(
            f"<p>{q}</p>"
            for q in ("olive oil", "75g pancetta", "1 large carrot", "2 sticks of celery")
        )
        + "</div>"
    )
    page = (
        f"<html><body>{form}<main><h1>Ribollita</h1><div class='grid'>"
        f"<div><div>{ingredients}</div></div><div><div class='method'><ol>{steps}</ol></div></div>"
        "</div></main></body></html>"
    )
    text = " ".join(b.text for b in extract_html(parse_html(page), None).blocks)
    assert "Step 5: heat two tablespoons" in text
    assert "75g pancetta" in text
    assert "favourite recipes" not in text


def test_section_named_as_a_jump_target_is_not_navigation() -> None:
    from gleanly.clean import extract_html

    steps = "".join(
        f"<p>Étape {n} : faites revenir les oignons dans le beurre, ajoutez la courge, salez, "
        "poivrez et laissez cuire doucement pendant vingt minutes.</p>"
        for n in range(1, 4)
    )
    page = (
        "<html><body><main><h1>Courge rôtie</h1><p>Une recette simple, douce et parfumée, "
        "pour les soirs d'automne, avec des noix, du miel et de la cannelle.</p>"
        f"<section class='recipe_section instructions navigation_anchor_reference'>{steps}"
        "</section></main></body></html>"
    )
    text = " ".join(b.text for b in extract_html(parse_html(page), None).blocks)
    assert "Étape 3 : faites revenir" in text


def _recipe_ld(ingredients: list[str], steps: list[str]) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": "Tuna salad",
        "recipeIngredient": ingredients,
        "recipeInstructions": [{"@type": "HowToStep", "text": t} for t in steps],
    }
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def test_short_recipe_beside_a_long_author_bio_is_found_by_its_declared_lines() -> None:
    from gleanly.clean import extract_html

    ingredients = [
        "3 cans tuna in olive oil, drained",
        "2 hard-boiled eggs, chopped fine",
        "2 stalks celery, diced small",
        "1 carrot, peeled and shredded",
        "1 tablespoon mayonnaise or plain yogurt",
    ]
    steps = [
        "Dice all the vegetables and the eggs.",
        "Mix everything together in a large bowl.",
        "Chill for an hour before you serve it.",
    ]
    bio = (
        "<p>I have cooked for my family for thirty years, and my first original recipe was "
        "a cheese sandwich I invented at seven, with a toasted muffin and far too much "
        "butter, which my brothers still remind me about at every holiday dinner.</p>"
    ) * 4
    page = (
        f"<html><head>{_recipe_ld(ingredients, steps)}</head><body><main><h1>Tuna salad</h1>"
        "<section class='ingredients'><ul>"
        + "".join(f"<li><span>{i}</span></li>" for i in ingredients)
        + "</ul></section><section class='directions'><ul>"
        + "".join(f"<li>{s}</li>" for s in steps)
        + f"</ul></section><div class='contributor'><div class='bio'>{bio}</div></div>"
        "</main></body></html>"
    )
    text = " ".join(b.text for b in extract_html(parse_html(page), None).blocks)
    assert "hard-boiled eggs" in text
    assert "Mix everything together" in text


def test_declared_recipe_lines_all_short_do_not_break_extraction() -> None:
    from gleanly.clean import extract_html

    short = ["salt", "pepper", "2 eggs", "1 lemon", "olive oil", "fresh basil"] * 4
    page = (
        f"<html><head>{_recipe_ld(short, [])}</head><body><article><h1>Eggs</h1>"
        + "<p>Crack the eggs into a warm pan with the oil and cook them slowly until set.</p>" * 3
        + "</article></body></html>"
    )
    text = " ".join(b.text for b in extract_html(parse_html(page), None).blocks)
    assert "Crack the eggs" in text
