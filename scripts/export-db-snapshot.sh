#!/usr/bin/env bash
set -euo pipefail

# Export a compressed PostgreSQL custom-format snapshot of longroad_cricket for fast VPS restore.
# Usage:
#   DATABASE_URL=postgresql://longroad:...@127.0.0.1:5432/longroad_cricket bash scripts/export-db-snapshot.sh [out.dump]
# Restore on VPS:
#   pg_restore --clean --if-exists --no-owner -d "$DATABASE_URL" longroad_cricket.dump

DATABASE_URL="${DATABASE_URL:?Set DATABASE_URL}"
OUT_FILE="${1:-/tmp/longroad_cricket_$(date -u +%Y%m%d).dump}"

echo "==> Exporting PostgreSQL snapshot to ${OUT_FILE}"
pg_dump --format=custom --compress=6 --no-owner --no-acl "$DATABASE_URL" -f "$OUT_FILE"
ls -lh "$OUT_FILE"
