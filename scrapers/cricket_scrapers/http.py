"""Polite HTTP client wrapper with SHA-256 snapshot caching for open/permitted cricket data."""

from __future__ import annotations

import gzip
import json
import time
import urllib.parse
import urllib.request
from typing import Any

from .cache import SnapshotCache

USER_AGENT = "TheLongRoadCricket/0.1 (+https://thelongroadcricket.com; open-data-pipeline)"
MEDIAWIKI_API_URL = "https://en.wikipedia.org/w/api.php"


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


def _parse_retry_after(raw: str | None, default_wait: float) -> float:
    if not raw:
        return default_wait
    try:
        val = float(raw.strip())
        if val > 0:
            return min(30.0, val)
    except ValueError:
        pass
    return default_wait


def post_mediawiki_json_cached(
    cache: SnapshotCache,
    cache_key: str,
    form_data: dict[str, str],
    *,
    api_url: str = MEDIAWIKI_API_URL,
    client: Any | None = None,
    force: bool = False,
    pace_seconds: float = 0.12,
    timeout: int = 30,
    max_attempts: int = 5,
) -> dict[str, Any]:
    """
    Polite, deterministic, gzip-cached HTTP POST to the MediaWiki Action API.
    Handles HTTP 429/5xx and MediaWiki `maxlag` errors with Retry-After / exponential backoff,
    and NEVER caches error responses.
    """
    if not force:
        cached_gz = cache.get(cache_key, suffix=".json.gz")
        if cached_gz is not None:
            try:
                parsed = json.loads(gzip.decompress(cached_gz).decode("utf-8"))
                if isinstance(parsed, dict) and "error" not in parsed and "query" in parsed:
                    return parsed
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass

    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "gzip",
    }
    last_err: Exception | None = None
    owns_client = False
    http_client = client
    if http_client is None:
        try:
            import httpx  # type: ignore

            http_client = httpx.Client(timeout=timeout, follow_redirects=True, headers=headers)
            owns_client = True
        except ImportError:
            http_client = None

    try:
        for attempt in range(max_attempts):
            wait = min(30.0, 2.0 * (2**attempt))
            try:
                if http_client is not None:
                    resp = http_client.post(api_url, data=form_data, headers=headers, timeout=timeout)
                    status = resp.status_code
                    if status in {429, 500, 502, 503, 504}:
                        wait = _parse_retry_after(resp.headers.get("Retry-After"), wait)
                        last_err = RuntimeError(f"MediaWiki HTTP {status}")
                        if attempt + 1 < max_attempts:
                            time.sleep(wait)
                            continue
                        resp.raise_for_status()
                    resp.raise_for_status()
                    raw_bytes = resp.content
                    retry_hdr = resp.headers.get("Retry-After")
                else:
                    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
                    req = urllib.request.Request(api_url, data=encoded, headers=headers, method="POST")
                    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                        raw_bytes = resp.read()
                        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                            raw_bytes = gzip.decompress(raw_bytes)
                        retry_hdr = resp.headers.get("Retry-After")

                payload = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise RuntimeError("Unexpected non-dict MediaWiki API response")

                err = payload.get("error")
                if isinstance(err, dict):
                    code = str(err.get("code") or "")
                    info = str(err.get("info") or "")
                    if code == "maxlag" and attempt + 1 < max_attempts:
                        time.sleep(_parse_retry_after(retry_hdr, max(5.0, wait)))
                        continue
                    raise RuntimeError(f"MediaWiki API error {code}: {info}")

                if "query" not in payload:
                    raise RuntimeError("MediaWiki API response missing 'query' key")

                # Cache canonical UTF-8 JSON bytes gzipped with SHA-256 verification
                canonical_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                cache.put(cache_key, gzip.compress(canonical_bytes, compresslevel=6), suffix=".json.gz")
                if pace_seconds > 0:
                    time.sleep(pace_seconds)
                return payload
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                if attempt + 1 < max_attempts:
                    time.sleep(wait)
                else:
                    raise
    finally:
        if owns_client and http_client is not None:
            http_client.close()

    if last_err is not None:
        raise last_err
    raise RuntimeError("MediaWiki API request failed")

