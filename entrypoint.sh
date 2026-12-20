#!/bin/sh
# Container entrypoint.
#
# Migrations run here for simplicity. In a multi-replica deployment they belong
# in a separate release/job step instead: several replicas starting at once
# would otherwise race to apply the same migration.
set -eu

ROLE="${CONTAINER_ROLE:-web}"

if [ "$ROLE" = "web" ]; then
    echo "Waiting for the database..."
    python manage.py wait_for_db

    echo "Applying database migrations..."
    python manage.py migrate --noinput

    echo "Collecting static files..."
    python manage.py collectstatic --noinput
fi

exec "$@"
