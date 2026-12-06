# Production VPS Deployment — *The Long Road: Cricket*

## Runtime Footprint
- **App path:** `/srv/long-road-cricket/current` (atomic symlink into `/srv/long-road-cricket/releases/<release-id>`)
- **Service user:** `longroad`
- **Internal port:** `3630` (`http://127.0.0.1:3630`)
- **Env file:** `/etc/long-road-cricket/env`
- **PostgreSQL 16 DB:** `longroad_cricket`
- **Nginx microcache:** `/var/cache/nginx/longroad_cricket` (`max_size=1g`, 5-minute TTL)
- **Weekly Refresh Timer:** `Wed 06:00 UTC` (`long-road-cricket-refresh.timer`)

## One-Time Server Provisioning
```bash
sudo useradd -r -m -s /bin/bash longroad || true
sudo mkdir -p /srv/long-road-cricket/releases /srv/long-road-cricket/raw_cache /etc/long-road-cricket /var/cache/nginx/longroad_cricket
sudo chown -R longroad:longroad /srv/long-road-cricket
sudo chown -R www-data:www-data /var/cache/nginx/longroad_cricket

# Database setup
sudo -u postgres createdb longroad_cricket
sudo -u postgres psql -d longroad_cricket -f supabase/migrations/001_core_schema.sql
sudo -u postgres psql -d longroad_cricket -f supabase/migrations/002_materialized_views.sql

# Environment & systemd units
sudo cp deploy/env.example /etc/long-road-cricket/env
sudo chmod 640 /etc/long-road-cricket/env && sudo chown root:longroad /etc/long-road-cricket/env
sudo cp deploy/long-road-cricket.service deploy/long-road-cricket-refresh.service deploy/long-road-cricket-refresh.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now long-road-cricket.service long-road-cricket-refresh.timer
```

## Repeatable Atomic Deploys
```bash
VPS_HOST=root@<vps-ip> SITE_URL=https://<domain> bash scripts/deploy-vps.sh
```
The deploy script runs `npm run verify:release`, packs the standalone Astro server, swaps `/srv/long-road-cricket/current` atomically via `ln -sfn` + `mv -Tf`, flushes `/var/cache/nginx/longroad_cricket` race-safely via `find ... -type f -delete`, verifies `http://127.0.0.1:3630/healthz`, and prunes old releases keeping the 5 most recent builds.
