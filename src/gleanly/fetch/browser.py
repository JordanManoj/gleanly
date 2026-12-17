"""Rung 3: render with a real browser (optional ``[browser]`` extra).

The browser identifies itself with the same honest User-Agent as plain HTTP.
No stealth plugins, fingerprint spoofing or CAPTCHA handling, by design.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from dataclasses import dataclass
from typing import Any

from gleanly.errors import BrowserUnavailable

INSTALL_HINT = (
    "Playwright is not installed. Install the extra with `pip install gleanly[browser]` "
    "and then run `playwright install chromium`."
)


# What a reader does to see the rest of a page: scroll down, press "Load more". Bounded,
# so an endless feed still ends.
MAX_SCROLLS = 8
MAX_CLICKS = 3
REVEAL_SECONDS = 10.0
_MORE = re.compile(r"^\s*(?:load|show|see|view)\s+more\b", re.I)


@dataclass(frozen=True)
class RenderedPage:
    url: str
    html: str
    status_code: int | None


async def render_page(url: str, *, user_agent: str, timeout: float) -> RenderedPage:
    try:
        from playwright.async_api import (  # pyright: ignore[reportMissingImports]
            async_playwright,
        )
    except ImportError as exc:
        raise BrowserUnavailable(INSTALL_HINT) from exc

    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.launch()
        except Exception as exc:  # binary missing, sandbox issues, ...
            raise BrowserUnavailable(
                f"Could not start Chromium ({exc}). Run `playwright install chromium`."
            ) from exc
        try:
            context = await browser.new_context(user_agent=user_agent)
            page = await context.new_page()
            response = await page.goto(url, wait_until="networkidle", timeout=timeout * 1000)
            await reveal(page, min(timeout, REVEAL_SECONDS))
            html = await page.content()
            return RenderedPage(
                url=page.url, html=html, status_code=response.status if response else None
            )
        finally:
            await browser.close()


async def reveal(page: Any, budget: float) -> None:
    """Load what a reader would see by scrolling to the end: scroll a screen at a time
    (lazy-loaded sections) and press up to ``MAX_CLICKS`` "Load more" buttons. Stops at the
    bottom of a page that no longer grows, after ``MAX_SCROLLS`` screens or ``budget``
    seconds."""
    loop = asyncio.get_running_loop()
    end = loop.time() + budget
    clicks = 0
    for _ in range(MAX_SCROLLS):
        if loop.time() > end:
            break
        before = await page.evaluate("document.documentElement.scrollHeight")
        await page.evaluate("window.scrollBy(0, window.innerHeight)")
        await _settle(page)
        if clicks < MAX_CLICKS:
            more = page.get_by_role("button", name=_MORE)
            if await more.count():
                try:
                    await more.first.click(timeout=2000)
                    clicks += 1
                    await _settle(page)
                    continue
                except Exception:  # hidden, detached or covered: leave it
                    pass
        grown = await page.evaluate("document.documentElement.scrollHeight") > before
        at_end = await page.evaluate(
            "window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2"
        )
        if at_end and not grown:
            break


async def _settle(page: Any) -> None:
    with contextlib.suppress(Exception):  # a page that keeps polling never goes idle
        await page.wait_for_load_state("networkidle", timeout=1500)
    await page.wait_for_timeout(200)
