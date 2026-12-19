#!/bin/sh
# Daily backup loop: database dump + media archive, kept for BACKUP_KEEP_DAYS days.
# Runs inside the "backup" container. Copy /backups off the server regularly (see DEPLOYMENT.md).
set -eu
mkdir -p /backups
while true; do
  stamp=$(date +%Y-%m-%d_%H%M)
  echo "[backup] start $stamp"
  pg_dump --format=custom --file="/backups/db_$stamp.dump"
  tar -czf "/backups/media_$stamp.tar.gz" -C /data media
  find /backups -type f -mtime +"${BACKUP_KEEP_DAYS:-14}" -delete
  echo "[backup] done $stamp"
  sleep 86400
done
