#!/usr/bin/env bash
set -euo pipefail

# One-time Ubuntu 24.04 VPS provisioning script for The Long Road: Cricket.
# Run as root on the target VPS:
#   DOMAIN=thelongroadcricket.com DB_PASS='strong_password' GA4_ID='G-XXXX' bash scripts/provision-vps.sh
# Optional: pass DB_DUMP_PATH=/tmp/longroad_cricket_victory_snapshot.dump to restore the full 44,785-player snapshot immediately.

DOMAIN="${DOMAIN:?Set DOMAIN, e.g. thelongroadcricket.com}"
DB_USER="${DB_USER:-longroad_cricket}"
DB_PASS="${DB_PASS:?Set DB_PASS for PostgreSQL user}"
GA4_ID="${GA4_ID:-}"
REPO_URL="${REPO_URL:-https://github.com/FTFNAnalytics/cricket.git}"
DB_DUMP_PATH="${DB_DUMP_PATH:-}"
CERTBOT_EMAIL="${CERTBOT_EMAIL:-}"

echo "==> 1. Creating service user and directories"
id -u longroad >/dev/null 2>&1 || useradd -r -m -s /bin/bash longroad
mkdir -p /srv/long-road-cricket/releases /srv/long-road-cricket/raw_cache /etc/long-road-cricket /var/cache/nginx/longroad_cricket
chown -R longroad:longroad /srv/long-road-cricket
chown -R www-data:www-data /var/cache/nginx/longroad_cricket

echo "==> 2. Cloning/updating release into /srv/long-road-cricket/releases/initial"
if [ ! -d /srv/long-road-cricket/releases/initial ]; then
  sudo -u longroad git clone "$REPO_URL" /srv/long-road-cricket/releases/initial
else
  sudo -u longroad git -C /srv/long-road-cricket/releases/initial fetch origin main
  sudo -u longroad git -C /srv/long-road-cricket/releases/initial reset --hard origin/main
fi
cd /srv/long-road-cricket/releases/initial
sudo -u longroad HOME=/srv/long-road-cricket npm_config_cache=/srv/long-road-cricket/.npm-cache npm ci
sudo -u longroad HOME=/srv/long-road-cricket npm_config_cache=/srv/long-road-cricket/.npm-cache SITE_URL="https://${DOMAIN}" PUBLIC_SITE_URL="https://${DOMAIN}" npm run build
ln -sfn /srv/long-road-cricket/releases/initial /srv/long-road-cricket/current

echo "==> 3. Provisioning PostgreSQL database longroad_cricket (role: ${DB_USER})"
sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='${DB_USER}'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE ROLE ${DB_USER} LOGIN PASSWORD '${DB_PASS}';"
sudo -u postgres psql -c "ALTER ROLE ${DB_USER} WITH PASSWORD '${DB_PASS}';"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='longroad_cricket'" | grep -q 1 || \
  sudo -u postgres createdb -O "${DB_USER}" longroad_cricket

if [ -n "$DB_DUMP_PATH" ] && [ -f "$DB_DUMP_PATH" ]; then
  echo "==> 3b. Restoring full PostgreSQL snapshot from ${DB_DUMP_PATH}"
  sudo -u postgres psql -d longroad_cricket -c "CREATE EXTENSION IF NOT EXISTS pgcrypto; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
  sudo -u postgres pg_restore --clean --if-exists --no-owner --role="${DB_USER}" -d longroad_cricket "$DB_DUMP_PATH" || true
else
  echo "==> 3b. Applying SQL migrations 001..004"
  sudo -u postgres psql -d longroad_cricket -f /srv/long-road-cricket/current/supabase/migrations/001_core_schema.sql
  sudo -u postgres psql -d longroad_cricket -f /srv/long-road-cricket/current/supabase/migrations/002_materialized_views.sql
  sudo -u postgres psql -d longroad_cricket -f /srv/long-road-cricket/current/supabase/migrations/003_full_stats_and_archive.sql
  sudo -u postgres psql -d longroad_cricket -f /srv/long-road-cricket/current/supabase/migrations/004_expanded_honor_types.sql
fi

sudo -u postgres psql -d longroad_cricket -c "
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO ${DB_USER};
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO ${DB_USER};
ALTER MATERIALIZED VIEW mv_player_career_summary OWNER TO ${DB_USER};
ALTER MATERIALIZED VIEW mv_team_alumni OWNER TO ${DB_USER};
ALTER MATERIALIZED VIEW mv_competition_pathways OWNER TO ${DB_USER};
ALTER MATERIALIZED VIEW mv_t20_globetrotters OWNER TO ${DB_USER};
ALTER MATERIALIZED VIEW mv_all_format_players OWNER TO ${DB_USER};
ALTER MATERIALIZED VIEW mv_player_format_career OWNER TO ${DB_USER};
"

echo "==> 4. Installing Python 3.12 scraper venv"
if [ ! -d /srv/long-road-cricket/venv ]; then
  sudo -u longroad HOME=/srv/long-road-cricket python3 -m venv /srv/long-road-cricket/venv
fi
sudo -u longroad HOME=/srv/long-road-cricket PIP_CACHE_DIR=/srv/long-road-cricket/.pip-cache /srv/long-road-cricket/venv/bin/pip install -q -e /srv/long-road-cricket/current/scrapers

echo "==> 5. Writing /etc/long-road-cricket/env"
cat >/etc/long-road-cricket/env <<EOF
DATABASE_URL=postgresql://${DB_USER}:${DB_PASS}@127.0.0.1:5432/longroad_cricket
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
systemctl restart long-road-cricket.service
sleep 2
curl -sf http://127.0.0.1:3630/healthz
echo ""

echo "==> 7. Configuring Nginx microcache + TLS site config"
cat >/etc/nginx/conf.d/longroad_cricket_cache.conf <<'EOF'
proxy_cache_path /var/cache/nginx/longroad_cricket levels=1:2 keys_zone=longroad_cricket_cache:64m max_size=1g inactive=60m use_temp_path=off;
limit_req_zone $binary_remote_addr zone=longroad_cricket_rl:10m rate=20r/s;
EOF

if [ ! -f "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" ]; then
  echo "==> 7a. Installing temporary HTTP-only vhost to issue Let's Encrypt certificate"
  cat >"/etc/nginx/sites-available/${DOMAIN}" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN} www.${DOMAIN};
    location / {
        proxy_pass http://127.0.0.1:3630;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
    }
}
EOF
  ln -sf "/etc/nginx/sites-available/${DOMAIN}" "/etc/nginx/sites-enabled/${DOMAIN}"
  nginx -t && systemctl reload nginx

  EMAIL_ARG="--register-unsafely-without-email"
  if [ -n "$CERTBOT_EMAIL" ]; then
    EMAIL_ARG="--email ${CERTBOT_EMAIL}"
  fi
  certbot certonly --nginx -d "${DOMAIN}" -d "www.${DOMAIN}" --non-interactive --agree-tos ${EMAIL_ARG}
fi

echo "==> 7b. Installing hardened HTTPS + HSTS + microcache Nginx config"
sed "s/__DOMAIN__/${DOMAIN}/g" /srv/long-road-cricket/current/deploy/nginx-cricket.conf.template > "/etc/nginx/sites-available/${DOMAIN}"
ln -sf "/etc/nginx/sites-available/${DOMAIN}" "/etc/nginx/sites-enabled/${DOMAIN}"
nginx -t && systemctl reload nginx

echo "==> 8. Verifying live HTTPS deployment"
SITE_URL="https://${DOMAIN}" node /srv/long-road-cricket/current/scripts/verify-live.mjs
