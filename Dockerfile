# syntax=docker/dockerfile:1
#
# Multi-stage build:
#   builder -> installs dependencies with uv into /app/.venv (cached by uv.lock)
#   runtime -> slim image with the venv + source code, non-root user
#
# Build a leaner image (e.g. without ML/Telegram):
#   docker build --build-arg EXTRAS="llm" -t app .
# Routes whose extra is missing are disabled at startup (see app/main.py).

ARG PYTHON_IMAGE=python:3.12-slim

FROM ${PYTHON_IMAGE} AS builder
ARG EXTRAS="ml llm bot"
ARG UV_VERSION=0.11.32
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
# uv from PyPI (pinned): works anywhere pip works, no extra registry needed.
RUN pip install --no-cache-dir --root-user-action=ignore "uv==${UV_VERSION}"
WORKDIR /app
# Only the dependency manifests first, so this layer is reused until they change.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev $(for e in $EXTRAS; do printf -- '--extra %s ' "$e"; done)

FROM ${PYTHON_IMAGE} AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_ENV=prod \
    PORT=8000
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
COPY scripts/entrypoint.sh ./scripts/entrypoint.sh
COPY app ./app
USER app
EXPOSE 8000
# Liveness only (no DB): a DB outage should not get the container killed.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=4)" || exit 1
CMD ["./scripts/entrypoint.sh"]
