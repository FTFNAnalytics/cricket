import tempfile
import unittest
from pathlib import Path

from cricket_scrapers.cache import SnapshotCache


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


if __name__ == "__main__":
    unittest.main()
