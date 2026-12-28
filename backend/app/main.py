from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.api import api
from app import log_redaction
from app.audit_middleware import AuditMutationMiddleware
from app.config import settings
from app.db import SessionLocal
from app.desk_routing import DeskRoutingMiddleware
from app.http_errors import register_exception_handlers
from app.middleware import MetricsMiddleware, RateLimitMiddleware, SecurityDefenseMiddleware, SecurityHeadersMiddleware
from app.request_logging import RequestLoggingMiddleware
import logging

is_prod = settings.APP_ENV.lower() == "production"

_level = getattr(logging, str(settings.LOG_LEVEL or "INFO").upper(), logging.INFO)
logging.getLogger("ribdigi.request").setLevel(_level)
if not logging.getLogger().handlers:
    logging.basicConfig(level=_level)
log_redaction.install()

async def _align_hybrid_schema_on_startup() -> None:
    if settings.APP_ENV.lower() != "production":
        return
    if "sqlite" in (settings.DATABASE_URL or "").lower():
        return
    from app.db import engine
    from app.schema_align import align_async_engine

    try:
        await align_async_engine(engine)
    except Exception:
        logging.getLogger("ribdigi.schema_align").exception("startup schema align failed")


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    if is_prod and not all(
        (key or "").strip()
        for key in (settings.BACKUP_ENCRYPTION_KEY, settings.TOTP_ENCRYPTION_KEY, settings.SECRETS_ENCRYPTION_KEY)
    ):
        # Without them, stored secrets are encrypted with keys derived from JWT_SECRET_KEY.
        logging.getLogger("ribdigi.security").warning(
            "BACKUP_ENCRYPTION_KEY, TOTP_ENCRYPTION_KEY and SECRETS_ENCRYPTION_KEY should all be set in production"
        )
    if is_prod:
        from app.server_monitor import key_problems

        for problem in key_problems():
            # A malformed BACKUP_ENCRYPTION_KEY stops every backup; say so at boot, not at 02:05.
            logging.getLogger("ribdigi.security").error("Encryption key problem: %s", problem)
    await _align_hybrid_schema_on_startup()
    yield


app = FastAPI(
    lifespan=_lifespan,
    title="RIBDIGI BUSINESS ERP API",
    version="1.0.0",
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
    openapi_url=None if is_prod else "/openapi.json",
)

# Middleware order: last added runs first on request.
# Innermost: gzip JSON and text bodies of 1 KB and up when the browser accepts it. Lists and
# reports shrink 5-10x, which is most of their time on a 150-200 ms round-trip connection.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(MetricsMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(AuditMutationMiddleware)
app.add_middleware(SecurityDefenseMiddleware)  # runs before the rest

if settings.trusted_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)

cors_kwargs = {
    "allow_origins": settings.cors_origins,
    "allow_credentials": True,
    "allow_methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    "allow_headers": [
        "Authorization",
        "Content-Type",
        "X-Tenant-ID",
        "X-API-Key",
        "X-Request-ID",
        "Idempotency-Key",
        "X-Step-Up",
        "Accept",
        "Origin",
    ],
    "expose_headers": [
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-Has-More",
        "X-Result-Limit",
        "Retry-After",
        "X-Request-ID",
        "Content-Disposition",
        "Content-Type",
    ],
    "max_age": 600,
}
app.add_middleware(CORSMiddleware, **cors_kwargs)
# Outer logging so latency includes rate-limit / audit middleware and X-Request-ID is always set.
app.add_middleware(RequestLoggingMiddleware)
# Added last so it runs first: everything inside must see the company's database.
app.add_middleware(DeskRoutingMiddleware)

app.include_router(api)
from app import tracing as _tracing  # noqa: E402
from app.db import engine as _engine  # noqa: E402

_tracing.setup(app, _engine.sync_engine)
# ZKTeco terminals push punches to /iclock/* at the server root (no login; found by serial).
from app.hrm_time_api import device_router as hrm_device_router  # noqa: E402

app.include_router(hrm_device_router)
register_exception_handlers(app)
# Used by AuditMutationMiddleware (overridable in tests via app.state.session_factory).
app.state.session_factory = SessionLocal


@app.get("/")
async def root():
    return {"name": "RIBDIGI BUSINESS ERP", "version": "1.0.0", "docs": None if is_prod else "/docs"}
