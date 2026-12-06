"""Export the slide deck to PDF (and PNG previews): uv run python docs/slides/build.py"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent


def main() -> int:
    previews = "--png" in sys.argv
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")  # the Edge already on Windows
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.goto((HERE / "index.html").as_uri())
        page.pdf(
            path=str(HERE / "gleanly-slides.pdf"),
            width="1280px",
            height="720px",
            print_background=True,
        )
        if previews:
            out = HERE / "preview"
            out.mkdir(exist_ok=True)
            n = page.evaluate("document.querySelectorAll('.slide').length")
            for k in range(1, n + 1):
                page.goto((HERE / "index.html").as_uri() + f"#{k}")
                page.reload()
                page.wait_for_timeout(1800)
                page.screenshot(path=str(out / f"slide{k:02d}.png"))
        browser.close()
    print("wrote", HERE / "gleanly-slides.pdf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
