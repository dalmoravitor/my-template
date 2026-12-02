#!/bin/sh
# Container entrypoint: apply migrations, then start the server.
# Same command locally (`make docker-run`), in docker compose and on Railway.
set -e

if [ "${APP_ENV:-prod}" = "prod" ] && [ -z "${DATABASE_URL:-}" ]; then
    echo "ERROR: DATABASE_URL is not set (required when APP_ENV=prod)." >&2
    exit 1
fi

echo "Applying database migrations..."
alembic upgrade head

# One process. Increase with WEB_CONCURRENCY only if the Telegram bot is disabled
# (Telegram allows a single poller per token). See docs/DECISIONS.md.
echo "Starting server on 0.0.0.0:${PORT:-8000}"
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-1}" \
    --proxy-headers \
    --forwarded-allow-ips "*"
