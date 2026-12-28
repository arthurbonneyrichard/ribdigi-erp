from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncEngine, AsyncSession
from sqlalchemy.orm import Session

from app.config import settings
from app.desks import desk_urls
from app.schema_compat import install_live_schema_guard

def _engine_kwargs(url: str) -> dict:
    """Pool sizing and server-side timeouts. SQLite (tests) takes neither.

    hide_parameters keeps the typed values (names, tokens, figures) out of logged database errors.
    """
    if "sqlite" in (url or "").lower():
        return {"pool_pre_ping": True, "hide_parameters": True}
    kwargs: dict = {
        "pool_pre_ping": True,
        "hide_parameters": True,
        "pool_size": max(1, int(settings.DB_POOL_SIZE)),
        "max_overflow": max(0, int(settings.DB_MAX_OVERFLOW)),
        "pool_timeout": max(1, int(settings.DB_POOL_TIMEOUT_SECONDS)),
        "pool_recycle": max(60, int(settings.DB_POOL_RECYCLE_SECONDS)),
    }
    opts = []
    # Celery workers run backups, payroll and exports that may legitimately exceed a request budget.
    import sys

    is_worker = "celery" in (sys.argv[0] if sys.argv else "").lower()
    if int(settings.DB_STATEMENT_TIMEOUT_MS) > 0 and not is_worker:
        opts.append(f"-c statement_timeout={int(settings.DB_STATEMENT_TIMEOUT_MS)}")
    if int(settings.DB_LOCK_TIMEOUT_MS) > 0:
        opts.append(f"-c lock_timeout={int(settings.DB_LOCK_TIMEOUT_MS)}")
    if opts and "asyncpg" in (url or "").lower():
        kwargs["connect_args"] = {"server_settings": {
            k.split("=")[0].replace("-c ", ""): k.split("=")[1] for k in opts
        }}
    return kwargs


engine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs(settings.DATABASE_URL))
_desk_engines: dict[str, AsyncEngine] = {}
_current_desk: ContextVar[str | None] = ContextVar("ribdigi_desk", default=None)


def engine_for(desk: str | None) -> AsyncEngine:
    """The engine for a desk. A desk without its own database uses the main one."""
    url = desk_urls().get(desk or "")
    if not url:
        return engine
    if url not in _desk_engines:
        _desk_engines[url] = create_async_engine(url, **_engine_kwargs(url))
    return _desk_engines[url]


def current_desk() -> str | None:
    return _current_desk.get()


def set_desk(desk: str | None) -> None:
    """Send this request's queries to a desk from here on."""
    _current_desk.set(desk)


@contextmanager
def on_desk(desk: str | None) -> Iterator[None]:
    """Run a block against one desk, then go back."""
    token = _current_desk.set(desk)
    try:
        yield
    finally:
        _current_desk.reset(token)


class DeskSession(Session):
    """Chooses the database at each query, so the 900 routes using a session need no change."""

    def get_bind(self, mapper=None, clause=None, **kw):
        return engine_for(_current_desk.get()).sync_engine


SessionLocal = async_sessionmaker(
    engine, expire_on_commit=False, class_=AsyncSession, sync_session_class=DeskSession
)
install_live_schema_guard()


async def get_db():
    async with SessionLocal() as db:
        yield db
