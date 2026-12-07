import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cricket_scrapers.cache import SnapshotCache
from cricket_scrapers.http import fetch_bytes


class TestSnapshotCache(unittest.TestCase):
    def test_put_get_and_integrity_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            url = "https://cricsheet.org/register/people.csv"
            payload = b"identifier,name\nba607b88,Virat Kohli\n"

            meta = cache.put(url, payload, suffix=".csv")
            self.assertEqual(meta["bytes"], len(payload))
            self.assertEqual(cache.get(url, suffix=".csv"), payload)

            # Corrupt cached file and verify integrity check invalidates cache hit
            data_file = Path(tmp) / meta["file"]
            data_file.write_bytes(b"corrupted")
            self.assertIsNone(cache.get(url, suffix=".csv"))

    def test_malformed_json_meta_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            url = "https://query.wikidata.org/sparql?query=1"
            cache.put(url, b"{}", suffix=".json")
            cache.meta_path(url).write_text("{broken json", encoding="utf-8")
            self.assertIsNone(cache.get_meta(url))
            self.assertIsNone(cache.get(url, suffix=".json"))

    def test_invalid_utf8_meta_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            url = "https://query.wikidata.org/sparql?query=2"
            cache.put(url, b"{}", suffix=".json")
            cache.meta_path(url).write_bytes(b"\xff\xfe\x00\x80")
            self.assertIsNone(cache.get_meta(url))
            self.assertIsNone(cache.get(url, suffix=".json"))

    def test_non_dict_json_meta_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            for idx, bad_json in enumerate(("[]", "null", "123", '"text"')):
                url = f"https://query.wikidata.org/sparql?query=nd{idx}"
                cache.put(url, b"{}", suffix=".json")
                cache.meta_path(url).write_text(bad_json, encoding="utf-8")
                self.assertIsNone(cache.get_meta(url))
                self.assertIsNone(cache.get(url, suffix=".json"))

    def test_missing_or_non_string_sha256_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            for idx, bad_meta in enumerate(('{}', '{"sha256": 123}', '{"sha256": null}', '{"sha256": ""}')):
                url = f"https://query.wikidata.org/sparql?query=sha{idx}"
                cache.put(url, b"{}", suffix=".json")
                cache.meta_path(url).write_text(bad_meta, encoding="utf-8")
                self.assertIsNone(cache.get(url, suffix=".json"))

    def test_missing_payload_or_missing_meta_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            url1 = "https://example.org/missing-payload"
            cache.put(url1, b"abc", suffix=".json")
            cache.data_path(url1, suffix=".json").unlink()
            self.assertIsNone(cache.get(url1, suffix=".json"))

            url2 = "https://example.org/missing-meta"
            cache.put(url2, b"abc", suffix=".json")
            cache.meta_path(url2).unlink()
            self.assertIsNone(cache.get(url2, suffix=".json"))

    def test_http_fetch_bytes_recovers_from_corrupt_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            url = "https://query.wikidata.org/sparql?format=json&query=SELECT+1"
            cache.put(url, b"stale", suffix=".json")
            cache.meta_path(url).write_text("[not-a-dict]", encoding="utf-8")

            fresh = b'{"results":{"bindings":[]}}'

            class _FakeResp:
                content = fresh

                def raise_for_status(self) -> None:
                    return None

            class _FakeClient:
                def __init__(self, *args, **kwargs) -> None:
                    pass

                def __enter__(self):
                    return self

                def __exit__(self, *args) -> None:
                    return None

                def get(self, target_url: str):
                    return _FakeResp()

            with mock.patch("httpx.Client", _FakeClient):
                got = fetch_bytes(url, cache=cache, suffix=".json")
            self.assertEqual(got, fresh)
            self.assertEqual(cache.get(url, suffix=".json"), fresh)

    def test_extra_cannot_override_reserved_integrity_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            url = "https://example.org/protected-meta"
            payload = b"verified-content"
            meta = cache.put(
                url,
                payload,
                suffix=".json",
                extra={"sha256": "bogus", "url": "https://evil.invalid", "bytes": 0, "file": "evil.bin", "note": "ok"},
            )
            self.assertEqual(meta["sha256"], cache.sha256_bytes(payload))
            self.assertEqual(meta["url"], url)
            self.assertEqual(meta["bytes"], len(payload))
            self.assertEqual(meta["file"], cache.data_path(url, ".json").name)
            self.assertEqual(meta["note"], "ok")
            self.assertEqual(cache.get(url, suffix=".json"), payload)


if __name__ == "__main__":
    unittest.main()
