"""SHA-256 content-addressed snapshot cache for Cricsheet bundles and official board archives."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class SnapshotCache:
    """Stores raw downloaded zip/CSV/JSON snapshots keyed by URL with SHA-256 integrity metadata."""

    def __init__(self, cache_dir: str | Path = ".raw_cache") -> None:
        self.root = Path(cache_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def url_key(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def sha256_bytes(payload: bytes) -> str:
        return hashlib.sha256(payload).hexdigest()

    def data_path(self, url: str, suffix: str = ".bin") -> Path:
        return self.root / f"{self.url_key(url)}{suffix}"

    def meta_path(self, url: str) -> Path:
        return self.root / f"{self.url_key(url)}.meta.json"

    def get(self, url: str, suffix: str = ".bin") -> bytes | None:
        dpath = self.data_path(url, suffix)
        mpath = self.meta_path(url)
        if not dpath.exists() or not mpath.exists():
            return None
        raw = dpath.read_bytes()
        meta = json.loads(mpath.read_text(encoding="utf-8"))
        if self.sha256_bytes(raw) != meta.get("sha256"):
            return None
        return raw

    def put(self, url: str, payload: bytes, suffix: str = ".bin", extra: dict[str, Any] | None = None) -> dict[str, Any]:
        digest = self.sha256_bytes(payload)
        dpath = self.data_path(url, suffix)
        mpath = self.meta_path(url)
        dpath.write_bytes(payload)
        meta: dict[str, Any] = {
            "url": url,
            "sha256": digest,
            "bytes": len(payload),
            "cached_at": datetime.now(timezone.utc).isoformat(),
            "file": dpath.name,
        }
        if extra:
            meta.update(extra)
        mpath.write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
        return meta
