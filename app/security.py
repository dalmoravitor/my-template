"""API key authentication via the `X-API-Key` header."""

import hmac
import logging

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader

from app.config import Settings, get_settings
from app.errors import AppError

logger = logging.getLogger(__name__)

# `auto_error=False` lets us return our own JSON error instead of FastAPI's default.
# Declaring it with `Security(...)` also makes the "Authorize" button appear in /docs.
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def is_valid_api_key(provided: str | None, expected: str) -> bool:
    """Constant-time comparison, so response timing does not leak the key."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())


def require_api_key(
    api_key: str | None = Security(api_key_header),
    settings: Settings = Depends(get_settings),
) -> None:
    """Dependency for routes that write data or spend money (LLM, upload, training).

    Add it to a route or router with `dependencies=[Depends(require_api_key)]`.
    """
    if not settings.app_api_key:
        if settings.is_dev:
            return  # Open in dev only; a warning is logged at startup.
        raise AppError("auth_not_configured", "APP_API_KEY is not set on the server.", 503)
    if not is_valid_api_key(api_key, settings.app_api_key):
        raise AppError("unauthorized", "Missing or invalid X-API-Key header.", 401)
