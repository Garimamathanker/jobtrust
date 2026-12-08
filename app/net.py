"""One place to create HTTP clients, so tests can swap in a fake transport."""
from __future__ import annotations

import httpx

from app.config import get_settings

USER_AGENT = "JobTrust/0.1 (student project; job posting risk checker)"


class OfflineError(RuntimeError):
    """Raised when a lookup is needed but JOBTRUST_OFFLINE=1."""


def make_client(transport: httpx.BaseTransport | None = None, headers: dict | None = None) -> httpx.Client:
    settings = get_settings()
    if transport is None and settings.offline:
        raise OfflineError("Internet lookups are turned off (JOBTRUST_OFFLINE=1).")
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    h.update(headers or {})
    return httpx.Client(
        timeout=settings.http_timeout, headers=h, follow_redirects=True, transport=transport
    )
