"""Recipes from schema.org data (JSON-LD ``Recipe``): ingredients and method.

Recipe pages put a long story first and the recipe card apart from it, often in a widget a
main-content extractor does not pick. Nearly every recipe site also publishes the recipe as
schema.org JSON-LD for search engines. This module reads it into a
:class:`~gleanly.models.RecipeInfo`, and, when the page text chosen lacks the ingredients or
the method, adds them as blocks whose provenance points at the JSON-LD script.
"""

from __future__ import annotations

import html
import re
from typing import Any

from lxml.html import HtmlElement

from gleanly.clean.html import RawBlock, markdown_to_plain
from gleanly.clean.metadata import iter_json_ld, json_ld_objects
from gleanly.models import BlockType, RecipeInfo

# Ingredients or steps count as present when this share of them is already in the text;
# below it, the whole list is added (a partial list on the page is not the recipe).
PRESENT = 0.8
_TAG = re.compile(r"<[^>]+>")
_SPACE_PUNCT = re.compile(r"\s+([,.;:!?)])")


def _types(obj: dict[str, Any]) -> set[str]:
    t = obj.get("@type")
    values = t if isinstance(t, list) else [t]
    return {v.rsplit("/", 1)[-1].lower() for v in values if isinstance(v, str)}


def _clean(value: Any) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return None
    text = " ".join(html.unescape(_TAG.sub(" ", value)).replace("\xa0", " ").split())
    text = _SPACE_PUNCT.sub(r"\1", text)  # "<b>thinly</b>, core": no space before the comma
    return text or None


def _first(value: Any) -> str | None:
    if isinstance(value, list):
        return next((c for v in value if (c := _clean(v))), None)
    return _clean(value)


def _list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [c for v in value if (c := _clean(v))]
    if (c := _clean(value)) is not None:  # some sites put every ingredient in one string
        return [line.strip() for line in c.split("\n") if line.strip()]
    return []


def _steps(value: Any) -> list[str]:
    """recipeInstructions: a string, a list of strings, HowToStep or HowToSection trees."""
    if isinstance(value, str):
        text = html.unescape(re.sub(r"<(?:br|/p|/li)[^>]*>", "\n", value, flags=re.I))
        return [c for line in text.split("\n") if (c := _clean(line))]
    if isinstance(value, list):
        return [s for v in value for s in _steps(v)]
    if isinstance(value, dict):
        if "itemListElement" in value:  # HowToSection: its name, then its steps
            name = _clean(value.get("name"))
            inner = _steps(value["itemListElement"])
            return ([f"{name.rstrip(':')}:"] if name and inner else []) + inner
        for key in ("text", "description", "name"):
            if (c := _clean(value.get(key))) is not None:
                return [c]
    return []


def find_recipe(root: HtmlElement) -> tuple[RecipeInfo, str] | None:
    """The page's recipe from JSON-LD, with the script's XPath; None if absent."""
    for script_path, data in iter_json_ld(root):
        for obj in json_ld_objects(data):
            if "recipe" not in _types(obj):
                continue
            info = RecipeInfo(
                name=_clean(obj.get("name")),
                recipe_yield=_first(obj.get("recipeYield")),
                prep_time=_first(obj.get("prepTime")),
                cook_time=_first(obj.get("cookTime")),
                total_time=_first(obj.get("totalTime")),
                ingredients=_list(obj.get("recipeIngredient") or obj.get("ingredients")),
                steps=_steps(obj.get("recipeInstructions")),
            )
            if info.ingredients or info.steps:
                return info, script_path
    return None


def _norm(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _share_present(lines: list[str], plain: str) -> float:
    lines = [ln for ln in lines if not ln.endswith(":")]
    if not lines:
        return 1.0
    return sum(_norm(ln)[:60] in plain for ln in lines) / len(lines)


def recipe_blocks(info: RecipeInfo, script_path: str, blocks: list[RawBlock]) -> list[RawBlock]:
    """Ingredients and method blocks for the parts the extracted ``blocks`` lack."""
    plain = _norm(" ".join(markdown_to_plain(b.text) for b in blocks))
    where = f"{script_path} (schema.org Recipe)"
    out: list[RawBlock] = []
    if info.ingredients and _share_present(info.ingredients, plain) < PRESENT:
        out.append(RawBlock(BlockType.HEADING, "## Ingredients", where, 2, kind="embedded"))
        items = "\n".join(f"- {line}" for line in info.ingredients)
        out.append(RawBlock(BlockType.LIST, items, where, kind="embedded"))
    if info.steps and _share_present(info.steps, plain) < PRESENT:
        out.append(RawBlock(BlockType.HEADING, "## Method", where, 2, kind="embedded"))
        lines, n = [], 1
        for step in info.steps:
            if step.endswith(":"):
                lines.append(f"**{step}**")
            else:
                lines.append(f"{n}. {step}")
                n += 1
        out.append(RawBlock(BlockType.LIST, "\n".join(lines), where, kind="embedded"))
    return out


__all__ = ["find_recipe", "recipe_blocks"]
