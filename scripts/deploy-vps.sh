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

# Atomic release swap
ln -sfn "$REL_DIR" /srv/long-road-cricket/current.new
mv -Tf /srv/long-road-cricket/current.new /srv/long-road-cricket/current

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
