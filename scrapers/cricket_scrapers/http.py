"""Polite HTTP client wrapper with SHA-256 snapshot caching for open/permitted cricket data."""

from __future__ import annotations

import urllib.request

from .cache import SnapshotCache

USER_AGENT = "TheLongRoadCricket/0.1 (+https://thelongroadcricket.com; open-data-pipeline)"


def fetch_bytes(url: str, cache: SnapshotCache, suffix: str = ".bin", force: bool = False, timeout: int = 30) -> bytes:
    """Fetch open/permitted data URLs using httpx if available, falling back to urllib, cached via SHA-256."""
    if not force:
        cached = cache.get(url, suffix=suffix)
        if cached is not None:
            return cached

    try:
        import httpx  # type: ignore

        with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(url)
            resp.raise_for_status()
            payload = resp.content
    except ImportError:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            payload = resp.read()

    cache.put(url, payload, suffix=suffix)
    return payload
