import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db import check_db

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


@router.get("/health")
def health() -> dict:
    """Liveness: the process is up. Does not touch the database."""
    return {"status": "ok"}


@router.get("/ready")
def ready():
    """Readiness: the database answers. Used by Docker and Railway health checks."""
    try:
        check_db()
    except Exception as exc:
        logger.warning("Readiness check failed: %s", type(exc).__name__)
        return JSONResponse(
            {"error": {"code": "db_unavailable", "message": "Database is not reachable."}},
            status_code=503,
        )
    return {"status": "ready", "database": "ok"}
