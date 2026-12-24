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
if ! grep -q '^SECRET_KEY=.\+' .env; then
  echo "→ creating SECRET_KEY in .env"
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')|" .env
fi
grep -q '^ADMIN_PASSWORD=.\+' .env || echo "   note: ADMIN_PASSWORD is empty in .env, so no admin account will be created"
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

# Another app on this server must not already use our port
if ss -ltnp 2>/dev/null | grep -q ":$PORT " && ! systemctl is-active --quiet $SERVICE; then
  echo "!! Port $PORT is already used by another program:"; ss -ltnp | grep ":$PORT "
  echo "   Pick a free port: change 8111 in deploy/$SERVICE.service, deploy/nginx.conf and PORT in .env"
  exit 1
fi

echo "→ app service"
cp deploy/$SERVICE.service /etc/systemd/system/$SERVICE.service
systemctl daemon-reload
systemctl enable $SERVICE >/dev/null
systemctl restart $SERVICE
sleep 3
systemctl --no-pager status $SERVICE | head -8 || true

if [ -n "$DOMAIN" ]; then
  echo "→ nginx site for $DOMAIN"
  SITE=/etc/nginx/sites-available/$DOMAIN
  LINK=/etc/nginx/sites-enabled/$DOMAIN

  # Newest certificate for this domain (certbot may add -0001 to the name)
  find_cert() { ls -td /etc/letsencrypt/live/"$DOMAIN" /etc/letsencrypt/live/"$DOMAIN"-[0-9]* 2>/dev/null | head -1 || true; }

  # With a certificate, HTTPS is always written here, so an update can never leave the
  # domain without it. Without HTTPS, nginx would answer with another site on this server.
  write_site() {
    local cert="$1"
    sed "s/DOMAIN/$DOMAIN/g" deploy/nginx.conf > "$SITE"
    # Another site on this server may already read Cloudflare IPs; then drop our copy of that setting
    if grep -Rqs "real_ip_header" /etc/nginx/nginx.conf /etc/nginx/conf.d /etc/nginx/sites-enabled --exclude="$DOMAIN"; then
      sed -i '/set_real_ip_from\|real_ip_header/d' "$SITE"
    fi
    if [ -n "$cert" ]; then
      sed -i "s|^    listen 80;|    listen 443 ssl;|; s|^    listen \[::\]:80;|    listen [::]:443 ssl;\n    ssl_certificate     $cert/fullchain.pem;\n    ssl_certificate_key $cert/privkey.pem;|" "$SITE"
      printf '\nserver {\n    listen 80;\n    listen [::]:80;\n    server_name %s;\n    return 301 https://$host$request_uri;\n}\n' "$DOMAIN" >> "$SITE"
    fi
    ln -sfn "$SITE" "$LINK"
  }

  # Apply the new file; if nginx refuses it, put the previous one back so the site stays up.
  apply_site() {
    local had=0
    if [ -f "$SITE" ]; then cp "$SITE" "/tmp/$SERVICE.nginx.bak"; had=1; fi
    write_site "$1"
    if nginx -t; then systemctl reload nginx; return; fi
    if [ $had = 1 ]; then cp "/tmp/$SERVICE.nginx.bak" "$SITE"; else rm -f "$LINK" "$SITE"; fi
    echo "!! nginx did not accept the new setup, so the previous one was put back. The error is just above."
    exit 1
  }

  CERT=$(find_cert)
  apply_site "$CERT"
  if [ -z "$CERT" ]; then
    echo "→ HTTPS certificate (Let's Encrypt)"
    if [ -n "$EMAIL" ]; then MAILOPT=(-m "$EMAIL"); else MAILOPT=(--register-unsafely-without-email); fi
    if certbot certonly --nginx -d "$DOMAIN" --non-interactive --agree-tos "${MAILOPT[@]}"; then
      apply_site "$(find_cert)"
    else
      echo "!! certbot failed. In Cloudflare, set this DNS record to 'DNS only' (grey cloud), run deploy.sh again, then turn the orange cloud back on."
    fi
  fi
fi

echo "→ health"
curl -fsS http://127.0.0.1:$PORT/healthz && echo || echo "  app not responding: see /var/log/$SERVICE/error.log"
ADMIN_PATH=$(grep '^ADMIN_PATH=' .env | cut -d= -f2-); ADMIN_PATH=${ADMIN_PATH:-/admin/adminjainooa}
if [ -n "$DOMAIN" ]; then
  # Does the domain really reach this app, and not another site on the server?
  sleep 1
  if curl -ksS -m 15 --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/healthz" | grep -q '"ok"'; then
    echo "  OK: https://$DOMAIN opens The Student Edit"
  else
    echo "!! https://$DOMAIN does NOT open The Student Edit. nginx files that mention this domain:"
    grep -Rl "$DOMAIN" /etc/nginx/sites-enabled /etc/nginx/conf.d 2>/dev/null || true
    grep -Rn "listen.*443" /etc/nginx/sites-enabled 2>/dev/null | grep -E "default_server|[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+:443" || true
    exit 1
  fi
  echo "Site:  https://$DOMAIN    Admin: https://$DOMAIN$ADMIN_PATH"
fi
echo "done"
