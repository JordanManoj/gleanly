"""Archive rung: the Wayback Machine's copy of a page the live site would not serve.

Used only after the live fetch failed (blocked, rate limited, server error, unreachable),
never to get round a robots.txt refusal: that is checked before any fetch. The archived
copy is the page as the Internet Archive saw it on the snapshot date, and the Document
says so. Lookups use the Internet Archive's public availability API (no key).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone

import httpx

from gleanly.fetch.http import HttpResponse, http_get

AVAILABILITY_API = "https://archive.org/wayback/available"
# Live failures worth an archived copy. Not 401 (private), 404/410 (the page is gone on
# purpose) or 451 (withheld for legal reasons).
ARCHIVE_STATUSES = frozenset({403, 408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})


@dataclass(frozen=True)
class Snapshot:
    url: str  # the page itself, without the archive's toolbar (the ``id_`` form)
    timestamp: str  # YYYYMMDDhhmmss, UTC

    @property
    def date(self) -> str:
        """The snapshot date as YYYY-MM-DD."""
        when = datetime.strptime(self.timestamp[:8], "%Y%m%d").replace(tzinfo=timezone.utc)
        return when.date().isoformat()


async def find_snapshot(client: httpx.AsyncClient, url: str) -> Snapshot | None:
    """The newest successful Wayback Machine snapshot of ``url``, or None."""
    try:
        resp = await client.get(AVAILABILITY_API, params={"url": url})
        data = resp.json() if resp.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        return None
    closest = (data.get("archived_snapshots") or {}).get("closest") or {}
    stamp = str(closest.get("timestamp") or "")
    if not closest.get("available") or str(closest.get("status")) != "200" or len(stamp) < 8:
        return None
    if not stamp.isdigit():
        return None
    return Snapshot(url=f"https://web.archive.org/web/{stamp}id_/{url}", timestamp=stamp)


async def fetch_snapshot(
    client: httpx.AsyncClient, snapshot: Snapshot, original_url: str, *, max_bytes: int
) -> HttpResponse | None:
    """The archived page, as a response for ``original_url`` (so relative links resolve
    against the real site), or None when the archive did not serve it."""
    try:
        resp = await http_get(client, snapshot.url, max_bytes=max_bytes)
    except httpx.HTTPError:
        return None
    if not 200 <= resp.status_code < 300:
        return None
    return replace(resp, url=original_url)


__all__ = ["ARCHIVE_STATUSES", "AVAILABILITY_API", "Snapshot", "fetch_snapshot", "find_snapshot"]
