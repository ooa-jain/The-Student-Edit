#!/usr/bin/env bash
# Nightly MongoDB backup, keeps 14 days.  Add to root's crontab (sudo crontab -e):
#   30 2 * * * bash /var/www/the-student-edit/deploy/backup.sh >> /var/log/the-student-edit/backup.log 2>&1
set -euo pipefail
APP_DIR=/var/www/the-student-edit
OUT=/var/backups/the-student-edit
set -a; . "$APP_DIR/.env"; set +a
mkdir -p "$OUT"; chmod 700 "$OUT"
STAMP=$(date +%Y%m%d-%H%M)
mongodump --uri="$MONGO_URI" --db="$MONGO_DB" --archive="$OUT/pulse-$STAMP.archive.gz" --gzip --quiet
find "$OUT" -name 'pulse-*.archive.gz' -mtime +14 -delete
echo "$(date -Is) backup ok: pulse-$STAMP.archive.gz"
# Restore:  mongorestore --uri="$MONGO_URI" --gzip --archive=/var/backups/the-student-edit/pulse-YYYYMMDD-HHMM.archive.gz
