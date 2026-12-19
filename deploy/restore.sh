#!/bin/sh
# Restore a database dump and optionally a media archive from the backups volume.
# Usage (on the server, in the project folder):
#   ./deploy/restore.sh db_2027-01-20_0300.dump [media_2027-01-20_0300.tar.gz]
# List available backups: docker compose exec backup ls -lh /backups
set -eu
DUMP="$1"
MEDIA="${2:-}"
docker compose stop web
docker compose exec -T backup sh -c "pg_restore --clean --if-exists --no-owner --dbname=\"\$PGDATABASE\" /backups/$DUMP"
if [ -n "$MEDIA" ]; then
  docker run --rm -v geburtstag_media:/data/media -v geburtstag_backups:/backups alpine \
    sh -c "rm -rf /data/media/* && tar -xzf /backups/$MEDIA -C /data"
fi
docker compose start web
echo "Wiederherstellung abgeschlossen."
