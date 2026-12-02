"""Database engine, session factory and the `get_db` FastAPI dependency.

The app uses *synchronous* SQLAlchemy on purpose: it is simpler to read (closest to
Flask-SQLAlchemy) and FastAPI runs plain `def` endpoints in a thread pool, so blocking
DB calls do not block the event loop.
"""

from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    settings = get_settings()
    kwargs: dict = {"pool_pre_ping": True}
    if settings.is_sqlite:
        # Por padrão a conexão SQLite fica presa à thread que a criou; o thread pool
        # do FastAPI precisa compartilhá-la.
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(settings.database_url, **kwargs)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards.

    Usage in a route: `def handler(db: Session = Depends(get_db)): ...`
    FastAPI calls this generator, injects the yielded session and runs the code after
    `yield` once the response is sent (similar to Flask's teardown_request).
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db() -> None:
    """Raise if the database is unreachable. Used by `/ready`."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
