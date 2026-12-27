#!/usr/bin/env bash
set -euo pipefail

# Repeatable atomic VPS deployment script for The Long Road: Cricket.
# Usage:
#   VPS_HOST=root@<vps-ip> SITE_URL=https://thelongroadcricket.com bash scripts/deploy-vps.sh

VPS_HOST="${VPS_HOST:?Set VPS_HOST, e.g. root@168.231.74.70}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/id_ed25519_vps}"
SITE_URL="${SITE_URL:-https://thelongroadcricket.com}"
GIT_SHA="$(git rev-parse --short HEAD)"
RELEASE_ID="${RELEASE_ID:-$(date -u +%Y-%m-%d-%H%M%S)-${GIT_SHA}}"
TARBALL="/tmp/cricket-${RELEASE_ID}.tar.gz"

echo "==> Running full release verification gate (astro check + build + verify-release)"
SITE_URL="$SITE_URL" PUBLIC_SITE_URL="$SITE_URL" npm run verify:release

echo "==> Running Python scraper unit tests"
npm run test:scrapers

echo "==> Packaging standalone Astro SSR bundle (${RELEASE_ID})"
STAGE_DIR="$(mktemp -d)"
chmod 755 "$STAGE_DIR"
trap 'rm -rf "$STAGE_DIR" "$TARBALL"' EXIT
cp -a dist package.json package-lock.json "$STAGE_DIR/"
mkdir -p "$STAGE_DIR/src/assets/fonts"
cp -a src/assets/fonts/. "$STAGE_DIR/src/assets/fonts/"
cp -a scrapers supabase "$STAGE_DIR/"

tar -czf "$TARBALL" -C "$STAGE_DIR" .

echo "==> Uploading tarball to ${VPS_HOST}"
scp -i "$SSH_KEY" -o StrictHostKeyChecking=no "$TARBALL" "${VPS_HOST}:/tmp/"

echo "==> Activating release ${RELEASE_ID} on ${VPS_HOST}"
ssh -i "$SSH_KEY" -o StrictHostKeyChecking=no "$VPS_HOST" "RELEASE_ID='${RELEASE_ID}' bash -s" <<'REMOTE'
set -euo pipefail
REL_DIR="/srv/long-road-cricket/releases/${RELEASE_ID}"
rm -rf "$REL_DIR"
mkdir -p "$REL_DIR"
tar -xzf "/tmp/cricket-${RELEASE_ID}.tar.gz" -C "$REL_DIR"
rm -f "/tmp/cricket-${RELEASE_ID}.tar.gz"

cd "$REL_DIR"
npm ci --omit=dev
chown -R longroad:longroad "$REL_DIR"
chmod 755 "$REL_DIR"
chmod -R a+rX "$REL_DIR/dist/client"

APP_USER="longroad"
CURRENT_LINK="/srv/long-road-cricket/current"
VENV_DIR="/srv/long-road-cricket/venv"

# Atomic release swap
ln -sfn "$REL_DIR" "${CURRENT_LINK}.new"
mv -Tf "${CURRENT_LINK}.new" "$CURRENT_LINK"

# Keep venv pinned to the active current symlink via a .pth file (never a stale editable finder)
PURELIB="$("$VENV_DIR/bin/python" -B -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")"
test -d "$PURELIB"
if "$VENV_DIR/bin/python" -B -c "import importlib.metadata as m, sys; sys.exit(0 if any((d.metadata.get('Name') or '').lower().replace('_', '-') == 'cricket-scrapers' for d in m.distributions(path=[sys.argv[1]])) else 1)" "$PURELIB"; then
  sudo -u "$APP_USER" env PIP_NO_CACHE_DIR=1 "$VENV_DIR/bin/pip" uninstall -y cricket-scrapers
fi
find "$PURELIB" -maxdepth 1 \
  \( -name '__editable__*cricket_scrapers*' \
     -o -name '__editable__*cricket-scrapers*' \
     -o -name 'cricket_scrapers-*.dist-info' \
     -o -name 'cricket-scrapers-*.dist-info' \
     -o \( -name '*cricket_scrapers*.pth' ! -name 'cricket_scrapers_current.pth' \) \) \
  -exec rm -rf -- {} +
rm -f -- "$PURELIB"/__pycache__/__editable__*cricket_scrapers*.pyc "$PURELIB"/__pycache__/__editable__*cricket-scrapers*.pyc
TMP_PTH="$(mktemp "${PURELIB}/.cricket_scrapers_current.pth.XXXXXX")"
if ! { printf '%s\n' "${CURRENT_LINK}/scrapers" > "$TMP_PTH" && chmod 0644 "$TMP_PTH" && chown "${APP_USER}:${APP_USER}" "$TMP_PTH" && mv -f "$TMP_PTH" "$PURELIB/cricket_scrapers_current.pth"; }; then
  rm -f -- "$TMP_PTH"
  exit 1
fi

# Post-swap runtime assertion: venv resolves cricket_scrapers strictly under the current symlink
env -u PYTHONPATH -C / sudo -u "$APP_USER" "$VENV_DIR/bin/python" -B -c "
import pathlib, sys
import httpx, psycopg
import cricket_scrapers.cli as c
cur_link = pathlib.Path(sys.argv[1])
expected_entry = str(cur_link / 'scrapers')
assert expected_entry in sys.path, (expected_entry, sys.path)
assert not any('releases/initial' in p for p in sys.path), sys.path
mod_file = str(c.__file__)
assert mod_file.startswith(expected_entry + '/'), (mod_file, expected_entry)
cur_resolved = cur_link.resolve()
mod_resolved = pathlib.Path(mod_file).resolve()
assert mod_resolved.is_relative_to(cur_resolved), (mod_resolved, cur_resolved)
assert '/releases/initial' not in str(cur_resolved) and '/releases/initial' not in str(mod_resolved), (cur_resolved, mod_resolved)
c.build_parser()
print('VENV_IMPORT_OK', mod_file, '->', mod_resolved)
" "$CURRENT_LINK"

# Race-safe Nginx microcache flush
find /var/cache/nginx/longroad_cricket -type f -delete 2>/dev/null || true

systemctl restart long-road-cricket.service
for i in $(seq 1 15); do
  if curl -sf http://127.0.0.1:3630/healthz >/dev/null; then break; fi
  sleep 1
done
systemctl is-active long-road-cricket.service
curl -sf http://127.0.0.1:3630/healthz
echo ""
CSS_SAMPLE="$(find "$REL_DIR/dist/client/_astro" -name '*.css' -print -quit)"
if [ -n "$CSS_SAMPLE" ]; then
  sudo -u www-data test -r "$CSS_SAMPLE"
fi

# Keep last 5 releases for instant rollback; prune older directories
cd /srv/long-road-cricket/releases
ls -1dt */ 2>/dev/null | tail -n +6 | xargs -r rm -rf --
REMOTE

echo "==> Deployed ${RELEASE_ID} successfully."
