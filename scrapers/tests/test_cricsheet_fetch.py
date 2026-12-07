"""Offline unit tests for cricsheet_common.fetch_cricsheet_bytes (caching, 304 refresh, retries, 4xx, BUG-1)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error

from cricket_scrapers.adapters.cricsheet_common import fetch_cricsheet_bytes
from cricket_scrapers.cache import SnapshotCache


class _FixtureHTTPServer:
    """Ephemeral 127.0.0.1 HTTP server with scriptable response queues and request recording."""

    def __init__(self) -> None:
        self.responses: list[tuple[int, dict[str, str], bytes]] = []
        self.requests: list[dict[str, object]] = []
        self._lock = threading.Lock()

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                with parent._lock:
                    parent.requests.append(
                        {
                            "path": self.path,
                            "headers": {k.lower(): v for k, v in self.headers.items()},
                        }
                    )
                    if parent.responses:
                        status, hdrs, body = parent.responses.pop(0)
                    else:
                        status, hdrs, body = 500, {}, b"unexpected request"

                self.send_response(status)
                for k, v in hdrs.items():
                    self.send_header(k, v)
                if status != 304:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if status != 304 and body:
                    self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def enqueue(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
        with self._lock:
            self.responses.append((status, dict(headers or {}), body))

    def reset_requests(self) -> None:
        with self._lock:
            self.requests.clear()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class TestFetchCricsheetBytes(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = _FixtureHTTPServer()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.cache = SnapshotCache(self.tmpdir.name)

    def tearDown(self) -> None:
        self.srv.close()
        self.tmpdir.cleanup()

    def test_cache_miss_stores_metadata_and_subsequent_hit_makes_zero_requests(self) -> None:
        url = f"{self.srv.base_url}/people.csv"
        etag = '"v1-etag"'
        last_mod = "Sun, 06 Dec 2026 12:00:00 GMT"
        self.srv.enqueue(200, b"id,name\n1,A\n", {"ETag": etag, "Last-Modified": last_mod})

        first = fetch_cricsheet_bytes(url, self.cache, suffix=".csv", force=False, refresh=False)
        self.assertEqual(first, b"id,name\n1,A\n")
        self.assertEqual(len(self.srv.requests), 1)
        req_headers = self.srv.requests[0]["headers"]
        self.assertNotIn("if-none-match", req_headers)
        self.assertNotIn("if-modified-since", req_headers)

        meta = json.loads(self.cache.meta_path(url).read_text(encoding="utf-8"))
        self.assertEqual(meta["etag"], etag)
        self.assertEqual(meta["last_modified"], last_mod)
        self.assertEqual(meta["sha256"], SnapshotCache.sha256_bytes(b"id,name\n1,A\n"))

        # Subsequent cache hit must make 0 HTTP requests
        second = fetch_cricsheet_bytes(url, self.cache, suffix=".csv", force=False, refresh=False)
        self.assertEqual(second, b"id,name\n1,A\n")
        self.assertEqual(len(self.srv.requests), 1)

    def test_conditional_refresh_304_preserves_cache_and_200_updates_cache(self) -> None:
        url = f"{self.srv.base_url}/ipl_json.zip"
        etag_v1 = '"ipl-v1"'
        last_mod_v1 = "Sat, 05 Dec 2026 10:00:00 GMT"
        self.srv.enqueue(200, b"zip-v1", {"ETag": etag_v1, "Last-Modified": last_mod_v1})

        initial = fetch_cricsheet_bytes(url, self.cache, suffix=".zip")
        self.assertEqual(initial, b"zip-v1")
        meta_before = self.cache.meta_path(url).read_text(encoding="utf-8")

        # 304 Not Modified: sends conditional headers and does not mutate cache
        self.srv.reset_requests()
        self.srv.enqueue(304)
        refreshed_304 = fetch_cricsheet_bytes(url, self.cache, suffix=".zip", refresh=True)
        self.assertEqual(refreshed_304, b"zip-v1")
        self.assertEqual(len(self.srv.requests), 1)
        hdrs = self.srv.requests[0]["headers"]
        self.assertEqual(hdrs.get("if-none-match"), etag_v1)
        self.assertEqual(hdrs.get("if-modified-since"), last_mod_v1)
        self.assertEqual(self.cache.meta_path(url).read_text(encoding="utf-8"), meta_before)

        # 200 OK on conditional refresh: overwrites bytes and metadata
        etag_v2 = '"ipl-v2"'
        last_mod_v2 = "Sun, 06 Dec 2026 18:00:00 GMT"
        self.srv.reset_requests()
        self.srv.enqueue(200, b"zip-v2-updated", {"ETag": etag_v2, "Last-Modified": last_mod_v2})
        refreshed_200 = fetch_cricsheet_bytes(url, self.cache, suffix=".zip", refresh=True)
        self.assertEqual(refreshed_200, b"zip-v2-updated")
        self.assertEqual(len(self.srv.requests), 1)
        hdrs2 = self.srv.requests[0]["headers"]
        self.assertEqual(hdrs2.get("if-none-match"), etag_v1)
        self.assertEqual(hdrs2.get("if-modified-since"), last_mod_v1)

        meta_after = json.loads(self.cache.meta_path(url).read_text(encoding="utf-8"))
        self.assertEqual(meta_after["etag"], etag_v2)
        self.assertEqual(meta_after["last_modified"], last_mod_v2)
        self.assertEqual(self.cache.get(url, suffix=".zip"), b"zip-v2-updated")

    def test_transient_429_503_retries_with_backoff_and_exhaustion_raises(self) -> None:
        url_ok = f"{self.srv.base_url}/transient_ok.zip"
        self.srv.enqueue(429, b"rate limited")
        self.srv.enqueue(503, b"service unavailable")
        self.srv.enqueue(200, b"recovered-payload", {"ETag": '"ok"'})

        with mock.patch("cricket_scrapers.adapters.cricsheet_common.time.sleep") as sleep_mock:
            data = fetch_cricsheet_bytes(url_ok, self.cache, suffix=".zip", retries=3)

        self.assertEqual(data, b"recovered-payload")
        self.assertEqual(len(self.srv.requests), 3)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [1.0, 2.0])

        # Exhausted 503 raises after `retries` attempts
        url_fail = f"{self.srv.base_url}/transient_fail.zip"
        self.srv.reset_requests()
        for _ in range(3):
            self.srv.enqueue(503, b"still down")

        with mock.patch("cricket_scrapers.adapters.cricsheet_common.time.sleep") as sleep_mock:
            with self.assertRaises(RuntimeError) as ctx:
                fetch_cricsheet_bytes(url_fail, self.cache, suffix=".zip", retries=3)

        self.assertIn("503", str(ctx.exception))
        self.assertEqual(len(self.srv.requests), 3)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [1.0, 2.0])

    def test_permanent_4xx_fails_immediately_without_retry_httpx_and_urllib(self) -> None:
        import httpx

        # httpx path: 404 and 403 fail on attempt 1 with 0 sleeps
        for status in (404, 403, 400):
            url = f"{self.srv.base_url}/missing_{status}_httpx.zip"
            self.srv.reset_requests()
            self.srv.enqueue(status, b"client error")
            with mock.patch("cricket_scrapers.adapters.cricsheet_common.time.sleep") as sleep_mock:
                with self.assertRaises(httpx.HTTPStatusError) as ctx:
                    fetch_cricsheet_bytes(url, self.cache, suffix=".zip", retries=3)
            self.assertEqual(ctx.exception.response.status_code, status)
            self.assertEqual(len(self.srv.requests), 1, f"httpx retried permanent HTTP {status}")
            self.assertEqual(sleep_mock.call_count, 0, f"httpx slept on permanent HTTP {status}")

        # urllib fallback path: mask httpx in sys.modules
        with mock.patch.dict("sys.modules", {"httpx": None}):
            for status in (404, 403, 400):
                url = f"{self.srv.base_url}/missing_{status}_urllib.zip"
                self.srv.reset_requests()
                self.srv.enqueue(status, b"client error")
                with mock.patch("cricket_scrapers.adapters.cricsheet_common.time.sleep") as sleep_mock:
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        fetch_cricsheet_bytes(url, self.cache, suffix=".zip", retries=3)
                    try:
                        self.assertEqual(ctx.exception.code, status)
                    finally:
                        ctx.exception.close()
                self.assertEqual(len(self.srv.requests), 1, f"urllib retried permanent HTTP {status}")
                self.assertEqual(sleep_mock.call_count, 0, f"urllib slept on permanent HTTP {status}")

    def test_urllib_fallback_handles_200_304_and_transient_retries(self) -> None:
        url = f"{self.srv.base_url}/urllib_flow.zip"
        with mock.patch.dict("sys.modules", {"httpx": None}):
            self.srv.enqueue(429, b"slow down")
            self.srv.enqueue(503, b"try again")
            self.srv.enqueue(200, b"urllib-v1", {"ETag": '"u1"', "Last-Modified": "Sun, 06 Dec 2026 01:00:00 GMT"})
            with mock.patch("cricket_scrapers.adapters.cricsheet_common.time.sleep") as sleep_mock:
                v1 = fetch_cricsheet_bytes(url, self.cache, suffix=".zip", retries=3)
            self.assertEqual(v1, b"urllib-v1")
            self.assertEqual(len(self.srv.requests), 3)
            self.assertEqual([c.args[0] for c in sleep_mock.call_args_list], [1.0, 2.0])

            # Conditional refresh 304 via urllib
            self.srv.reset_requests()
            self.srv.enqueue(304)
            v1_304 = fetch_cricsheet_bytes(url, self.cache, suffix=".zip", refresh=True)
            self.assertEqual(v1_304, b"urllib-v1")
            self.assertEqual(len(self.srv.requests), 1)
            self.assertEqual(self.srv.requests[0]["headers"].get("if-none-match"), '"u1"')

    def test_bug1_corrupted_and_nondict_meta_json_recover_across_all_modes(self) -> None:
        """BUG-1 regression: malformed or non-dict .meta.json must recover under refresh=False, refresh=True, and force=True."""
        corrupt_payloads = [
            ("truncated", "{truncated json"),
            ("nondict_list", "[]"),
            ("nondict_null", "null"),
        ]
        modes = [
            ("default", False, False),
            ("refresh", False, True),
            ("force", True, False),
        ]

        for corrupt_label, corrupt_text in corrupt_payloads:
            for mode_label, force_flag, refresh_flag in modes:
                with self.subTest(corrupt=corrupt_label, mode=mode_label):
                    url = f"{self.srv.base_url}/bug1_{corrupt_label}_{mode_label}.csv"
                    # Seed a data file paired with a corrupted .meta.json
                    self.cache.data_path(url, suffix=".csv").write_bytes(b"stale-corrupt-data")
                    self.cache.meta_path(url).write_text(corrupt_text, encoding="utf-8")

                    fresh_body = f"fresh-{corrupt_label}-{mode_label}".encode("utf-8")
                    fresh_etag = f'"repaired-{corrupt_label}-{mode_label}"'
                    self.srv.reset_requests()
                    self.srv.enqueue(200, fresh_body, {"ETag": fresh_etag})

                    result = fetch_cricsheet_bytes(
                        url,
                        self.cache,
                        suffix=".csv",
                        force=force_flag,
                        refresh=refresh_flag,
                    )
                    self.assertEqual(result, fresh_body)
                    self.assertEqual(len(self.srv.requests), 1)

                    # Conditional headers must NOT be sent when cached metadata is unusable or force=True
                    req_headers = self.srv.requests[0]["headers"]
                    self.assertNotIn("if-none-match", req_headers)
                    self.assertNotIn("if-modified-since", req_headers)

                    # Cache + .meta.json must now be fully repaired and readable via SnapshotCache.get()
                    self.assertEqual(self.cache.get(url, suffix=".csv"), fresh_body)
                    repaired_meta = json.loads(self.cache.meta_path(url).read_text(encoding="utf-8"))
                    self.assertIsInstance(repaired_meta, dict)
                    self.assertEqual(repaired_meta["sha256"], SnapshotCache.sha256_bytes(fresh_body))
                    self.assertEqual(repaired_meta["etag"], fresh_etag)

    def test_force_true_bypasses_valid_cache_without_conditional_headers(self) -> None:
        url = f"{self.srv.base_url}/force_refresh.zip"
        self.srv.enqueue(200, b"v1", {"ETag": '"v1"', "Last-Modified": "Sat, 05 Dec 2026 00:00:00 GMT"})
        self.assertEqual(fetch_cricsheet_bytes(url, self.cache, suffix=".zip"), b"v1")

        self.srv.reset_requests()
        self.srv.enqueue(200, b"v2-forced", {"ETag": '"v2"'})
        res = fetch_cricsheet_bytes(url, self.cache, suffix=".zip", force=True, refresh=True)
        self.assertEqual(res, b"v2-forced")
        self.assertEqual(len(self.srv.requests), 1)
        hdrs = self.srv.requests[0]["headers"]
        self.assertNotIn("if-none-match", hdrs)
        self.assertNotIn("if-modified-since", hdrs)
        self.assertEqual(self.cache.get(url, suffix=".zip"), b"v2-forced")


if __name__ == "__main__":
    unittest.main()
