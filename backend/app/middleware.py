"""Security middleware: headers, rate limiting, and HTTP metrics."""

from __future__ import annotations

import ipaddress
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import settings
from app.rate_limit import rate_limiter


_TRUSTED_NETS_CACHE: tuple[str, tuple] = ("", ())


def _trusted_proxy_nets() -> tuple:
    """TRUSTED_PROXY_IPS parsed once per value: single addresses and CIDR ranges (Docker networks)."""
    global _TRUSTED_NETS_CACHE
    raw = settings.TRUSTED_PROXY_IPS or ""
    if _TRUSTED_NETS_CACHE[0] == raw:
        return _TRUSTED_NETS_CACHE[1]
    nets = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            continue
    _TRUSTED_NETS_CACHE = (raw, tuple(nets))
    return _TRUSTED_NETS_CACHE[1]


def _is_trusted_proxy(hop: str, nets: tuple) -> bool:
    try:
        addr = ipaddress.ip_address(hop)
    except ValueError:
        return False
    return any(addr in net for net in nets)


def client_ip_from_request(request: Request) -> str:
    """Rate-limit IP: rightmost XFF hop, or the trusted-proxy walk when configured.

    Proxies append to X-Forwarded-For, so only the right-hand end is written by our own proxies;
    anything to the left came from the caller and is never used while a nearer hop exists.
    """
    peer = request.client.host if request.client else ""
    hops = [part.strip() for part in (request.headers.get("x-forwarded-for") or "").split(",") if part.strip()]
    nets = _trusted_proxy_nets()
    # X-Forwarded-For is only believed when the connection itself came from a proxy. A caller that
    # reached us directly (a public peer, or with TRUSTED_PROXY_IPS set any peer not listed) is
    # judged by its own address, whatever header it sends. Behind uvicorn's proxy-header handling
    # (FORWARDED_ALLOW_IPS = the Docker network) the peer is already the real visitor here.
    if peer and not (nets and _is_trusted_proxy(peer, nets)):
        try:
            peer_addr = ipaddress.ip_address(peer)
        except ValueError:
            peer_addr = None
        if peer_addr is not None and (nets or peer_addr.is_global):
            return peer
    if nets:
        for hop in reversed(hops):
            if not _is_trusted_proxy(hop, nets):
                return hop
        return peer or (hops[-1] if hops else "unknown")
    if hops:
        # Without a configured proxy list, skip private/loopback hops (Docker-network proxies such as
        # Traefik and the Next.js /api proxy) and use the nearest public address. Anything to its left
        # was written by the caller and is ignored.
        for hop in reversed(hops):
            try:
                if ipaddress.ip_address(hop).is_global:
                    return hop
            except ValueError:
                continue
        return hops[-1]
    return peer or "unknown"

STOREFRONT_WRITE_PREFIXES = (
    "/api/v1/storefront/cart",
    "/api/v1/storefront/checkout",
    "/api/v1/storefront/payments/webhook",
)

STOREFRONT_PUBLIC_PREFIXES = (
    "/api/v1/storefront/bootstrap",
    "/api/v1/storefront/orders",
    "/api/v1/storefront/account",
    # Restaurant website (menu, online orders, bookings): guests get their own bucket too.
    "/api/v1/public/restaurant-site",
    "/api/v1/public/menu",
    # Hotel booking page: same reasoning, guests on their own bucket away from staff.
    "/api/v1/public/hotel-booking",
)

AUTH_PATH_PREFIXES = (
    "/api/v1/auth/login",
    "/api/v1/auth/staff-login",
    "/api/v1/auth/refresh",
    "/api/v1/auth/2fa/verify",
    "/api/v1/auth/webauthn/login",
    "/api/v1/auth/password-reset",
    "/api/v1/auth/password-reset-request",
    "/api/v1/auth/verify-email",
    "/api/v1/auth/resend-verification",
    "/api/v1/tenants",
    "/api/v1/storefront/account/login",
    "/api/v1/storefront/account/register",
)


# Till print agents poll about once a second. One shop address can hold several, so they get
# their own bucket (room for about 20) instead of using up the shop's other requests.
PRINT_AGENT_PREFIX = "/api/v1/printers/agent/"
PRINT_AGENT_PER_MINUTE = 1500


# Routes a caller reaches without signing in: one bucket per address, whatever header is sent.
OPEN_PATH_PREFIXES = (
    "/api/v1/auth/",
    "/api/v1/public/",
    "/api/v1/storefront/",
    "/api/v1/printers/agents/pair",
    "/api/v1/printers/agent/",
    "/api/v1/email/",
    "/api/v1/legal/",
    "/api/v1/hotel-calendar",
    "/api/v1/hrm/rfid/punch",
    "/api/v1/billing/webhooks/",
)


WHATSAPP_WEBHOOK_PATH = "/api/v1/public/whatsapp/webhook"
WHATSAPP_WEBHOOK_PER_MINUTE = 1200
# The shared inbox checks for new messages every few seconds and an office shares one address, so CRM
# reads have their own allowance (about forty people at once). Every CRM route still needs a sign-in.
CRM_PREFIX = "/api/v1/platform/crm/"
CRM_READ_PER_MINUTE = 900


import logging as _logging

logger = _logging.getLogger(__name__)

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-XSS-Protection", "0")
        response.headers.setdefault(
            "Permissions-Policy",
            "geolocation=(), microphone=(), camera=()",
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        # API responses are JSON; deny active content and framing by default.
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        if settings.APP_ENV.lower() == "production":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
            response.headers.setdefault("Cache-Control", "no-store")
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window limiter keyed by client IP + route class + tenant scope.

    Tenant scope uses ``X-Tenant-ID`` on signed-in routes so API buckets are isolated
    per tenant on shared egress IPs (BR-18.1). Plan-tier caps remain deferred.
    """

    def __init__(self, app):
        super().__init__(app)

    def _client_ip(self, request: Request) -> str:
        return client_ip_from_request(request)

    def _tenant_scope(self, request: Request) -> str:
        if any(request.url.path.startswith(p) for p in AUTH_PATH_PREFIXES):
            # The header is caller-controlled: on sign-in routes a new value per request would open
            # a fresh bucket each time, so every auth request from one IP shares one bucket.
            return "anon"
        if any(request.url.path.startswith(p) for p in OPEN_PATH_PREFIXES):
            # Nothing on these routes checks the header, so a new value must not mean a new bucket.
            return "anon"
        # Signed-in routes refuse a header that is not the token's company, but accept any letter
        # case of it, so the case is folded here.
        raw = (request.headers.get("x-tenant-id") or "").strip().lower()
        return raw or "anon"

    def _limit_for_path(self, path: str, method: str = "GET") -> int:
        if path.startswith(PRINT_AGENT_PREFIX):
            return PRINT_AGENT_PER_MINUTE
        if path == WHATSAPP_WEBHOOK_PATH:
            return WHATSAPP_WEBHOOK_PER_MINUTE
        if path.startswith(CRM_PREFIX) and method.upper() in {"GET", "HEAD"}:
            return CRM_READ_PER_MINUTE
        if any(path.startswith(p) for p in AUTH_PATH_PREFIXES):
            return settings.RATE_LIMIT_AUTH_PER_MINUTE
        if any(path.startswith(p) for p in STOREFRONT_WRITE_PREFIXES + STOREFRONT_PUBLIC_PREFIXES):
            # Shoppers browse many pages; cart and checkout changes get the tighter write limit.
            if method.upper() in {"GET", "HEAD"}:
                return settings.RATE_LIMIT_READ_PER_MINUTE
            return settings.RATE_LIMIT_PER_MINUTE
        if method.upper() in {"GET", "HEAD"}:
            return settings.RATE_LIMIT_READ_PER_MINUTE
        return settings.RATE_LIMIT_PER_MINUTE

    # Kept for unit tests that call the memory path directly
    def _allow(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        allowed, retry_after, _remaining = rate_limiter._memory_allow(key, limit, window_seconds)
        return allowed, retry_after

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)
        if not settings.RATE_LIMIT_ENABLED:
            return await call_next(request)

        path = request.url.path
        # Tills ask the liveness check to decide online/offline; a busy shop network must not make
        # them look offline. The deep readiness check (/health/ready) stays limited.
        if (
            path == "/api/v1/health"
            and request.method in {"GET", "HEAD"}
            and request.query_params.get("deep", "").lower() not in {"1", "true", "yes"}
        ):
            return await call_next(request)
        method = request.method.upper()
        limit = self._limit_for_path(path, method)
        scope = self._tenant_scope(request)
        if path.startswith(PRINT_AGENT_PREFIX):
            # The tenant header means nothing here, so it cannot be used to open more buckets.
            kind, scope = "print-agent", "anon"
        elif path == WHATSAPP_WEBHOOK_PATH:
            # Meta delivers in bursts; every request must still carry a valid signature.
            kind, scope = "whatsapp-webhook", "anon"
        elif any(path.startswith(p) for p in AUTH_PATH_PREFIXES):
            kind = "auth"
        elif any(path.startswith(p) for p in STOREFRONT_WRITE_PREFIXES + STOREFRONT_PUBLIC_PREFIXES):
            # Own bucket: shop visitors must not share a counter with staff using the ERP.
            kind = "storefront-read" if method in {"GET", "HEAD"} else "storefront-write"
        elif path.startswith(CRM_PREFIX) and method in {"GET", "HEAD"}:
            kind = "crm-read"
        elif method in {"GET", "HEAD"}:
            kind = "read"
        else:
            kind = "api"
        key = f"{self._client_ip(request)}:{kind}:{scope}"
        allowed, retry_after, remaining = await rate_limiter.allow(key, limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "success": False,
                    "data": None,
                    "message": "Rate limit exceeded. Try again shortly.",
                    "detail": "RATE_LIMIT_EXCEEDED",
                },
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
        response = await call_next(request)
        response.headers.setdefault("X-RateLimit-Limit", str(limit))
        response.headers.setdefault("X-RateLimit-Remaining", str(remaining))
        return response


class MetricsMiddleware(BaseHTTPMiddleware):
    """Record coarse HTTP counters for /api/v1/metrics."""

    async def dispatch(self, request: Request, call_next) -> Response:
        from app import metrics as metrics_svc

        if not metrics_svc.metrics_enabled():
            return await call_next(request)
        start = time.perf_counter()
        response = await call_next(request)
        metrics_svc.observe_request(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_seconds=time.perf_counter() - start,
        )
        return response


class SecurityDefenseMiddleware(BaseHTTPMiddleware):
    """First in line: refuse blocked IPs, refuse and record strong attack signatures in the URL.

    Fails open: if the security tables are unreachable the request carries on, because a broken
    defence must never take the business offline. Answers are a plain generic 403.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        if not settings.SECURITY_DEFENSE_ENABLED or request.method == "OPTIONS":
            return await call_next(request)
        from fastapi.responses import JSONResponse

        from app import db as db_mod
        from app import security_defense as defense

        forbidden = JSONResponse({"detail": "Forbidden"}, status_code=403)
        try:
            finding = defense.scan(request.url.path, request.url.query)
            ip = client_ip_from_request(request)
            from app import upload_scan

            upload_scan.request_context.set({"ip": ip, "path": request.url.path[:300]})
            # Blocks and events live in the main database, whichever desk the caller's token names.
            with db_mod.on_desk(None):
                async with db_mod.SessionLocal() as db:
                    if await defense.is_blocked(db, ip):
                        return forbidden
                    if finding is not None:
                        await defense.react(db, request, finding)
                        return forbidden
        except Exception:
            logger.exception("security defence check skipped")
        response = await call_next(request)
        # No "endpoint" in the scope means no route matched: the address does not exist at all.
        if response.status_code == 404 and request.scope.get("endpoint") is None and request.url.path.startswith("/api/"):
            try:
                if await defense.is_scanning(request):
                    with db_mod.on_desk(None):
                        async with db_mod.SessionLocal() as db:
                            await defense.react(
                                db, request, ("api_abuse", "high", "Asked for many addresses that do not exist"),
                                force_block=True, response="404 (the address does not exist)",
                                block_reason="Asked for many addresses that do not exist",
                            )
            except Exception:
                logger.exception("scan check skipped")
        return response
