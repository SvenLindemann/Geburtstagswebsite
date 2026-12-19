#!/bin/sh
set -e
# Apply database migrations on every start; safe to repeat.
python manage.py migrate --noinput
exec "$@"
