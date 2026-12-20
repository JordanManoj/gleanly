"""The structured benchmark's furniture measure: only what the page marks as furniture."""

from bench.structured import furniture, furniture_pages

PAGE = """<html><body>
<header><nav><a href="/">Home</a> <a href="/recipes">All our recipes</a></nav></header>
<main><article><header><h1>Onion tart</h1></header>
<p>Heat the oil in a wide pan and cook the onions until soft and golden.</p>
<nav><a href="#method">Jump to method</a></nav></article></main>
<aside role="complementary"><p>Sign up for our weekly newsletter today</p></aside>
<div class="sidebar"><p>Popular this week in our kitchen</p></div>
<footer><p>Copyright Example Recipes Ltd</p></footer>
</body></html>"""


def test_furniture_counts_lines_shown_only_in_marked_furniture() -> None:
    regions = furniture_pages(PAGE)
    content = "Onion tart\nHeat the oil in a wide pan and cook the onions until soft and golden."
    assert furniture(content, regions) == 0.0
    junk = "Sign up for our weekly newsletter today\nCopyright Example Recipes Ltd"
    assert round(furniture(content + "\n" + junk, regions), 3) == round(11 / 28, 3)
    # inside the article, a nav is not furniture; a class-named sidebar is not counted
    assert furniture("Jump to method\nPopular this week in our kitchen", regions) == 0.0


def test_furniture_of_empty_output_is_zero() -> None:
    assert furniture("", furniture_pages(PAGE)) == 0.0
