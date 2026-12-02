"""FastAPI application: lifespan, middlewares, error handlers, routers and static files.

Run locally with `make run` (uvicorn with reload) or `uv run uvicorn app.main:app`.
"""

import importlib.util
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app import domain
from app.config import get_settings
from app.errors import register_error_handlers
from app.logging import request_id_var, setup_logging
from app.routes import health, llm

STATIC_DIR = Path(__file__).parent / "static"
# A imagem pode ser gerada sem o extra `ml`; nesse caso as rotas de dados/ML ficam de fora.
ML_AVAILABLE = all(importlib.util.find_spec(m) for m in ("sklearn", "pandas", "joblib"))
logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown hook (replaces Flask's `before_first_request` / atexit).

    Code before `yield` runs once when the server starts; code after it runs on
    shutdown. Long-lived resources (e.g. the Telegram bot) are started and stopped here.
    """
    settings = get_settings()
    if not settings.app_api_key:
        if settings.is_dev:
            logger.warning("APP_API_KEY is empty: protected routes are OPEN (dev mode only).")
        else:
            logger.error("APP_API_KEY is empty: protected routes will answer 503.")
    logger.info(
        "Starting %s (env=%s, llm=%s/%s)",
        settings.app_name,
        settings.app_env,
        settings.llm_provider,
        settings.llm_model,
    )

    bot = None
    if settings.telegram_bot_token:
        try:
            from app.bots.telegram import start_bot

            bot = await start_bot(settings)
        except Exception:
            # Token inválido ou extra `bot` ausente não podem derrubar a API.
            logger.exception("Telegram bot failed to start; continuing without it")

    yield  # aqui a aplicação atende as requisições

    if bot is not None:
        from app.bots.telegram import stop_bot

        await stop_bot(bot)
    logger.info("Shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level, json_logs=not settings.is_dev)

    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        """Assign a request id (or reuse the caller's), log one line per request."""
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        start = time.perf_counter()
        # Exceções não tratadas sobem até o handler global (ver app/errors.py).
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        response.headers["X-Request-ID"] = rid
        logger.info(
            "%s %s -> %s (%sms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            extra={"status": response.status_code, "duration_ms": elapsed_ms},
        )
        request_id_var.reset(token)
        return response

    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(llm.router)
    if ML_AVAILABLE:
        from app.routes import data, ml

        app.include_router(data.router)
        app.include_router(ml.router)
    else:
        logger.info("ML extra not installed: /data and /ml routes are disabled.")
    for router in domain.routers:
        app.include_router(router)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
