"""SHA-256 content-addressed snapshot cache for Cricsheet bundles and official board archives."""

from __future__ import annotations

import hashlib
import json
import os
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

    def get_meta(self, url: str) -> dict[str, Any] | None:
        mpath = self.meta_path(url)
        if not mpath.is_file():
            return None
        try:
            parsed = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def get(self, url: str, suffix: str = ".bin") -> bytes | None:
        dpath = self.data_path(url, suffix)
        if not dpath.is_file():
            return None
        meta = self.get_meta(url)
        if meta is None:
            return None
        expected_sha = meta.get("sha256")
        if not isinstance(expected_sha, str) or not expected_sha:
            return None
        try:
            raw = dpath.read_bytes()
        except OSError:
            return None
        if self.sha256_bytes(raw) != expected_sha:
            return None
        return raw

    def put(self, url: str, payload: bytes, suffix: str = ".bin", extra: dict[str, Any] | None = None) -> dict[str, Any]:
        digest = self.sha256_bytes(payload)
        dpath = self.data_path(url, suffix)
        mpath = self.meta_path(url)
        dtmp = dpath.with_name(f".{dpath.name}.{os.getpid()}.tmp")
        dtmp.write_bytes(payload)
        os.replace(dtmp, dpath)
        meta: dict[str, Any] = dict(extra) if extra else {}
        meta.update(
            {
                "url": url,
                "sha256": digest,
                "bytes": len(payload),
                "cached_at": datetime.now(timezone.utc).isoformat(),
                "file": dpath.name,
            }
        )
        mtmp = mpath.with_name(f".{mpath.name}.{os.getpid()}.tmp")
        mtmp.write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(mtmp, mpath)
        return meta
