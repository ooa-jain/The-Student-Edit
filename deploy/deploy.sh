#!/usr/bin/env bash
# Install or update The Student Edit on a Hostinger VPS (Ubuntu/Debian).
#
# First time:
#   sudo git clone https://github.com/ooa-jain/The-Student-Edit.git /var/www/the-student-edit
#   cd /var/www/the-student-edit && sudo cp .env.example .env && sudo nano .env
#   sudo DOMAIN=your.domain.com EMAIL=you@jainuniversity.ac.in bash deploy/deploy.sh
# Updates later:
#   cd /var/www/the-student-edit && sudo bash deploy/deploy.sh
set -euo pipefail

APP_DIR=/var/www/the-student-edit
SERVICE=the-student-edit
PORT=8111
DOMAIN="${DOMAIN:-}"
EMAIL="${EMAIL:-}"

cd "$APP_DIR"

if [ ! -f .env ]; then
  echo "!! $APP_DIR/.env is missing. Run: cp .env.example .env && nano .env  (set MONGO_URI, SECRET_KEY, ADMIN_PASSWORD)"
  exit 1
fi
chmod 600 .env
grep -q '^SECRET_KEY=.\+' .env || { echo "!! Set SECRET_KEY in .env"; exit 1; }
grep -q '^MONGO_URI=.\+' .env  || { echo "!! Set MONGO_URI in .env"; exit 1; }

echo "→ system packages"
NEED=""
command -v python3 >/dev/null || NEED="$NEED python3"
python3 -c "import venv, ensurepip" 2>/dev/null || NEED="$NEED python3-venv"
command -v nginx   >/dev/null || NEED="$NEED nginx"
command -v certbot >/dev/null || NEED="$NEED certbot python3-certbot-nginx"
command -v git     >/dev/null || NEED="$NEED git"
if [ -n "$NEED" ]; then apt-get update -qq && apt-get install -y -qq $NEED; fi

if [ -d .git ]; then
  echo "→ pulling latest code"
  git config --global --add safe.directory "$APP_DIR" || true
  git pull --ff-only
fi

echo "→ python packages"
[ -d venv ] || python3 -m venv venv
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q -r requirements.txt

echo "→ permissions"
mkdir -p /var/log/$SERVICE
chown -R www-data:www-data /var/log/$SERVICE "$APP_DIR"

echo "→ app service"
cp deploy/$SERVICE.service /etc/systemd/system/$SERVICE.service
systemctl daemon-reload
systemctl enable $SERVICE >/dev/null
systemctl restart $SERVICE
sleep 3
systemctl --no-pager status $SERVICE | head -8 || true

if [ -n "$DOMAIN" ]; then
  echo "→ nginx site for $DOMAIN"
  sed "s/DOMAIN/$DOMAIN/g" deploy/nginx.conf > /etc/nginx/sites-available/$DOMAIN
  ln -sf /etc/nginx/sites-available/$DOMAIN /etc/nginx/sites-enabled/$DOMAIN
  nginx -t && systemctl reload nginx
  if [ ! -d /etc/letsencrypt/live/$DOMAIN ]; then
    echo "→ HTTPS certificate (Let's Encrypt)"
    if [ -n "$EMAIL" ]; then MAILOPT=(-m "$EMAIL"); else MAILOPT=(--register-unsafely-without-email); fi
    certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --redirect "${MAILOPT[@]}" \
      || echo "!! certbot failed. In Cloudflare, set this DNS record to 'DNS only' (grey cloud), run deploy.sh again, then turn the orange cloud back on."
  fi
fi

echo "→ health"
curl -fsS http://127.0.0.1:$PORT/healthz && echo || echo "  app not responding: see /var/log/$SERVICE/error.log"
ADMIN_PATH=$(grep '^ADMIN_PATH=' .env | cut -d= -f2-); ADMIN_PATH=${ADMIN_PATH:-/admin/adminjainooa}
[ -n "$DOMAIN" ] && echo "Site:  https://$DOMAIN    Admin: https://$DOMAIN$ADMIN_PATH"
echo "done"
