#!/usr/bin/env sh
set -e

python manage.py migrate --noinput
python manage.py collectstatic --noinput || true

# Optionally seed default roles on first boot.
if [ "${SEED_ROLES:-false}" = "true" ]; then
    python manage.py seed_roles || true
fi

exec "$@"
