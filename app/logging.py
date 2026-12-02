"""Structured logging with a per-request id.

- `prod`: one JSON object per line (easy to search in Railway's log viewer).
- `dev`/`test`: a short human-readable line.

The request id lives in a `ContextVar`, which is the asyncio-safe equivalent of
Flask's `g`: each request (and each thread FastAPI spawns for it) sees its own value.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_RESERVED = set(logging.makeLogRecord({}).__dict__) | {"message", "request_id"}


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        # Tudo o que vier em `logger.info("...", extra={...})` entra como está.
        payload.update({k: v for k, v in record.__dict__.items() if k not in _RESERVED})
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging(level: str = "INFO", json_logs: bool = False) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    if json_logs:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s [%(request_id)s] %(name)s: %(message)s")
        )
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # O access log do Uvicorn duplicaria a nossa linha de log por requisição.
    logging.getLogger("uvicorn.access").disabled = True
    # O httpx loga cada URL em INFO; a URL do Telegram contém o token do bot.
    logging.getLogger("httpx").setLevel(logging.WARNING)
