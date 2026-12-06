#!/usr/bin/env bash
set -euo pipefail

# One-time Ubuntu 24.04 VPS provisioning script for The Long Road: Cricket.
# Run as root on the target VPS:
#   DOMAIN=thelongroadcricket.com DB_PASS='strong_password' GA4_ID='G-XXXX' bash scripts/provision-vps.sh

DOMAIN="${DOMAIN:?Set DOMAIN, e.g. thelongroadcricket.com}"
DB_PASS="${DB_PASS:?Set DB_PASS for PostgreSQL longroad user}"
GA4_ID="${GA4_ID:-}"
REPO_URL="${REPO_URL:-https://github.com/FTFNAnalytics/cricket.git}"

echo "==> 1. Creating service user and directories"
id -u longroad >/dev/null 2>&1 || useradd -r -m -s /bin/bash longroad
mkdir -p /srv/long-road-cricket/releases /srv/long-road-cricket/raw_cache /etc/long-road-cricket /var/cache/nginx/longroad_cricket
chown -R longroad:longroad /srv/long-road-cricket
chown -R www-data:www-data /var/cache/nginx/longroad_cricket

echo "==> 2. Cloning/updating initial release into /srv/long-road-cricket/releases/initial"
if [ ! -d /srv/long-road-cricket/releases/initial ]; then
  sudo -u longroad git clone "$REPO_URL" /srv/long-road-cricket/releases/initial
fi
cd /srv/long-road-cricket/releases/initial
sudo -u longroad npm ci
sudo -u longroad SITE_URL="https://${DOMAIN}" PUBLIC_SITE_URL="https://${DOMAIN}" npm run build
ln -sfn /srv/long-road-cricket/releases/initial /srv/long-road-cricket/current

echo "==> 3. Provisioning PostgreSQL database longroad_cricket"
sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='longroad'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE ROLE longroad LOGIN PASSWORD '${DB_PASS}';"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='longroad_cricket'" | grep -q 1 || \
  sudo -u postgres createdb -O longroad longroad_cricket
sudo -u postgres psql -d longroad_cricket -f /srv/long-road-cricket/current/supabase/migrations/001_core_schema.sql
sudo -u postgres psql -d longroad_cricket -f /srv/long-road-cricket/current/supabase/migrations/002_materialized_views.sql
sudo -u postgres psql -d longroad_cricket -c "GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO longroad; GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO longroad; ALTER MATERIALIZED VIEW mv_player_career_summary OWNER TO longroad; ALTER MATERIALIZED VIEW mv_team_alumni OWNER TO longroad; ALTER MATERIALIZED VIEW mv_competition_pathways OWNER TO longroad; ALTER MATERIALIZED VIEW mv_t20_globetrotters OWNER TO longroad; ALTER MATERIALIZED VIEW mv_all_format_players OWNER TO longroad;"

echo "==> 4. Installing Python 3.12 scraper venv"
if [ ! -d /srv/long-road-cricket/venv ]; then
  sudo -u longroad python3 -m venv /srv/long-road-cricket/venv
fi
sudo -u longroad /srv/long-road-cricket/venv/bin/pip install -q -e /srv/long-road-cricket/current/scrapers

echo "==> 5. Writing /etc/long-road-cricket/env"
cat >/etc/long-road-cricket/env <<EOF
DATABASE_URL=postgresql://longroad:${DB_PASS}@127.0.0.1:5432/longroad_cricket
SITE_URL=https://${DOMAIN}
PUBLIC_SITE_URL=https://${DOMAIN}
PUBLIC_SITE_NAME="The Long Road: Cricket"
PUBLIC_GA4_ID=${GA4_ID}
PORT=3630
HOST=127.0.0.1
EOF
chown root:longroad /etc/long-road-cricket/env
chmod 640 /etc/long-road-cricket/env

echo "==> 6. Installing systemd units (app + Wed 06:00 UTC refresh timer)"
cp /srv/long-road-cricket/current/deploy/long-road-cricket.service /etc/systemd/system/
cp /srv/long-road-cricket/current/deploy/long-road-cricket-refresh.service /etc/systemd/system/
cp /srv/long-road-cricket/current/deploy/long-road-cricket-refresh.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now long-road-cricket.service long-road-cricket-refresh.timer
sleep 2
curl -sf http://127.0.0.1:3630/healthz
echo ""

echo "==> 7. Configuring Nginx microcache + site template"
cat >/etc/nginx/conf.d/longroad_cricket_cache.conf <<'EOF'
proxy_cache_path /var/cache/nginx/longroad_cricket levels=1:2 keys_zone=longroad_cricket_cache:64m max_size=1g inactive=60m use_temp_path=off;
limit_req_zone $binary_remote_addr zone=longroad_cricket_rl:10m rate=20r/s;
EOF
sed "s/__DOMAIN__/${DOMAIN}/g" /srv/long-road-cricket/current/deploy/nginx-cricket.conf.template > "/etc/nginx/sites-available/${DOMAIN}"
ln -sf "/etc/nginx/sites-available/${DOMAIN}" "/etc/nginx/sites-enabled/${DOMAIN}"

echo "==> Next step: Issue TLS cert and reload Nginx:"
echo "    sudo certbot --nginx -d ${DOMAIN} -d www.${DOMAIN}"
echo "    sudo nginx -t && sudo systemctl reload nginx"
echo "    SITE_URL=https://${DOMAIN} REQUIRE_CACHE_HIT=1 node /srv/long-road-cricket/current/scripts/verify-live.mjs"
