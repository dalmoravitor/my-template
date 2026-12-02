#!/bin/sh
# Entrypoint do container: aplica as migrations e inicia o servidor.
# O mesmo comando roda no docker compose, num `docker run` e na Railway.
set -e

if [ "${APP_ENV:-prod}" = "prod" ] && [ -z "${DATABASE_URL:-}" ]; then
    echo "ERROR: DATABASE_URL is not set (required when APP_ENV=prod)." >&2
    exit 1
fi

echo "Applying database migrations..."
alembic upgrade head

# Um processo. Aumente com WEB_CONCURRENCY só se o bot do Telegram estiver desligado
# (o Telegram aceita um único poller por token). Ver docs/DECISIONS.md.
echo "Starting server on 0.0.0.0:${PORT:-8000}"
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-1}" \
    --proxy-headers \
    --forwarded-allow-ips "*"
