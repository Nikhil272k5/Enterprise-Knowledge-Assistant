#!/bin/sh
# Applies migrations (as the owner role) and then starts the API.
# Binding 0.0.0.0 here is deliberate and only INSIDE the container network namespace: the published
# port is mapped to 127.0.0.1 on the host by docker-compose (see docs/security.md).
set -eu
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  alembic upgrade head
fi
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-server-header \
  --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}"