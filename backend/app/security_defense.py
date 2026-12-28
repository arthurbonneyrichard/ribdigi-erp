"""Attack detection and automatic IP blocking (security phases 2 and 3).

scan() recognises strong attack signatures in the URL path and query string. It is deliberately
narrow: a lone word such as "select" or a stray quote is NOT an attack, so shoppers and cashiers
typing odd search text are never flagged. Request bodies are not scanned here (parameterised
queries and schema validation cover them); that stays a documented limit.

react() records the finding and, when one IP repeats attack requests inside the window, blocks it
for a while. Automatic blocks always expire (ladder 1h, 24h, 72h); only the owner can make a block
last until lifted. Loopback and allow-listed addresses are never blocked.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import re
import time
from datetime import datetime, timedelta
from urllib.parse import unquote_plus

import jwt
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import security_events
from app.config import settings
from app.log_redaction import redact
from app.rate_limit import rate_limiter

logger = logging.getLogger(__name__)

INDUCED_EVENTS_PER_MINUTE = 10

_RULES: list[tuple[str, str, re.Pattern[str], str]] = [
    ("path_traversal", "medium", re.compile(r"(\.\./|\.\.\\|%2e%2e)", re.I), "Path traversal sequence in the URL"),
    ("path_traversal", "high", re.compile(r"/etc/(passwd|shadow)|boot\.ini|win\.ini|/proc/self", re.I),
     "Request for a system file"),
    ("sql_injection", "high",
     re.compile(r"(\bunion\b[\s/*+]+(all[\s/*+]+)?select\b|'\s*(or|and)\s+'?\d+'?\s*=\s*'?\d+|;\s*(drop|truncate|delete)\s+"
                r"(table|from|database)|\bpg_sleep\s*\(|\bsleep\s*\(\s*\d+|information_schema|\bxp_cmdshell\b|--\s*$)", re.I),
     "SQL injection pattern in the URL"),
    ("xss", "high", re.compile(r"<\s*script\b|javascript\s*:|\bon(error|load|click|mouseover)\s*=|<\s*(img|svg|iframe)[^>]+\bon\w+\s*=", re.I),
     "Script injection pattern in the URL"),
    ("command_injection", "high",
     re.compile(r"(;|\||&&|`|\$\()\s*(cat|ls|id|whoami|wget|curl|nc|bash|sh|powershell|cmd)\b", re.I),
     "Shell command pattern in the URL"),
]


def scan(path: str, query: str) -> tuple[str, str, str] | None:
    """(category, severity, reason) of the first strong match, else None."""
    text = f"{path}?{query}" if query else path
    decoded = text
    for _ in range(2):  # catches double-encoded payloads
        decoded = unquote_plus(decoded)
    for category, severity, pattern, reason in _RULES:
        if pattern.search(decoded) or (category == "path_traversal" and pattern.search(text)):
            return category, severity, reason
    return None


def _allowlist() -> list:
    out = []
    for raw in (settings.SECURITY_IP_ALLOWLIST or "").split(","):
        raw = raw.strip()
        if raw:
            try:
                out.append(ipaddress.ip_network(raw, strict=False))
            except ValueError:
                logger.warning("SECURITY_IP_ALLOWLIST entry ignored: %r", raw)
    return out


_INTERNAL = tuple(
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "fc00::/7", "fe80::/10")
)


def is_internal(addr) -> bool:
    return any(addr in net for net in _INTERNAL)


def never_block(ip: str | None) -> bool:
    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return True  # unknown or malformed: cannot be blocked meaningfully
    # Never block the server's own network. If a proxy hides the visitor's address, one block on the proxy's
    # internal address would lock out every user. (Documentation ranges such as 203.0.113.0/24 stay blockable.)
    return addr.is_loopback or is_internal(addr) or any(addr in net for net in _allowlist())


# --- fast check on every request: a short in-process cache in front of the table -------------
_cache: dict[str, tuple[bool, float]] = {}
_CACHE_SECONDS = 10.0


def reset_cache() -> None:
    _cache.clear()


async def is_blocked(db: AsyncSession, ip: str | None) -> bool:
    if not ip or never_block(ip):
        return False
    hit = _cache.get(ip)
    if hit and hit[1] > time.monotonic():
        return hit[0]
    now = datetime.utcnow()
    row = (
        await db.execute(
            select(m.IpBlock.id).where(
                m.IpBlock.ip_address == ip, m.IpBlock.status == "active",
                or_(m.IpBlock.expires_at.is_(None), m.IpBlock.expires_at > now),
            ).limit(1)
        )
    ).scalar()
    _cache[ip] = (row is not None, time.monotonic() + _CACHE_SECONDS)
    return row is not None


def _ladder() -> list[int]:
    try:
        hours = [int(x) for x in settings.SECURITY_BLOCK_HOURS.split(",") if x.strip()]
    except ValueError:
        hours = []
    return hours or [1, 24, 72]


async def block(
    db: AsyncSession, ip: str, *, reason: str, hours: int | None, source: str = "auto", by: str | None = None
) -> m.IpBlock:
    row = m.IpBlock(
        id=m.uid(), ip_address=ip, reason=reason[:300], source=source, status="active", created_by=by,
        created_at=datetime.utcnow(), expires_at=None if hours is None else datetime.utcnow() + timedelta(hours=hours),
    )
    db.add(row)
    await db.flush()
    _cache.pop(ip, None)
    return row


async def lift(db: AsyncSession, row: m.IpBlock, *, by: str | None) -> None:
    row.status, row.lifted_at, row.lifted_by = "lifted", datetime.utcnow(), by
    _cache.pop(row.ip_address, None)
    await db.flush()


def from_another_website(request) -> bool:
    """A browser says another web page sent this request (an image tag, a link, a script).

    The visitor did not choose the address, so blocking it would let any website lock our customers
    out. Scanners and scripts send no such header. One that fakes it escapes the block: it is still
    refused, and react() records only the first few a minute so it cannot flood the event log.
    """
    return (request.headers.get("sec-fetch-site") or "").strip().lower() in {"cross-site", "same-site"}


async def react(
    db: AsyncSession, request, finding: tuple[str, str, str], *, force_block: bool = False,
    response: str = "Request refused (403)", block_reason: str = "Touched a decoy endpoint",
) -> bool:
    """Record the finding; block the IP when it keeps attacking. Returns True when newly blocked.

    `response` is what the caller actually answers: it goes into the event and the alert.
    """
    category, severity, reason = finding
    induced = from_another_website(request)
    ip = security_events.client_ip(request)
    if induced:
        # No block to stop the repeats, so cap what one address can write.
        allowed, _, _ = await rate_limiter.allow(f"{ip}:defense-induced", INDUCED_EVENTS_PER_MINUTE)
        if not allowed:
            return False
        response += "; not blocked (sent by a browser from another web page)"
    event = await security_events.record(
        db, category=category, severity=severity, reason=reason, request=request,
        response=response, details={"query": redact(f"{request.url.path}?{request.url.query}").split("?", 1)[1][:200]},
        alert=severity == "high",
    )
    blocked = False
    if event is not None and ip and not induced and not never_block(ip) and not await is_blocked(db, ip):
        since = datetime.utcnow() - timedelta(minutes=max(int(settings.SECURITY_BLOCK_WINDOW_MINUTES), 1))
        recent = (
            await db.execute(
                select(func.count()).select_from(m.SecurityEvent).where(
                    m.SecurityEvent.ip_address == ip, m.SecurityEvent.created_at >= since,
                    m.SecurityEvent.category.in_(["path_traversal", "sql_injection", "xss", "command_injection", "honeypot"]),
                )
            )
        ).scalar() or 0
        if force_block or recent >= max(int(settings.SECURITY_BLOCK_THRESHOLD), 1):
            earlier = (
                await db.execute(select(func.count()).select_from(m.IpBlock).where(m.IpBlock.ip_address == ip))
            ).scalar() or 0
            ladder = _ladder()
            hours = ladder[min(earlier, len(ladder) - 1)]
            await block(db, ip, reason=block_reason if force_block else f"{recent} attack requests in {settings.SECURITY_BLOCK_WINDOW_MINUTES} minutes",
                        hours=hours)
            await security_events.record(
                db, category="ip_blocked", severity="high", ip_address=ip, endpoint=redact(request.url.path)[:300],
                reason=block_reason if force_block else f"{recent} attack requests from this address in {settings.SECURITY_BLOCK_WINDOW_MINUTES} minutes",
                response=f"Address blocked for {hours} hours (expires on its own)",
            )
            blocked = True
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("security reaction not saved")
    return blocked


PROBE_WINDOW_SECONDS = 600


def _has_api_key(request) -> bool:
    """A shop's own integration calling an old address must not lock its shop out. The key is not checked here:
    a made-up one only avoids this count, and the decoys and attack rules still apply to it."""
    auth = (request.headers.get("authorization") or "").lower()
    return (request.headers.get("x-api-key") or "").startswith("rdk_") or auth.startswith("bearer rdk_")
_RECORD_ID = re.compile(r"/(?:\d+|[0-9a-fA-F]{8}-[0-9a-fA-F-]{27})(?=/|$)")


def _our_token(request) -> bool:
    """True for a token signed by this server, expired or not: it cannot be made up by a scanner."""
    auth = request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        return False
    try:
        jwt.decode(auth[7:].strip(), settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM],
                   options={"verify_exp": False})
    except jwt.PyJWTError:
        return False
    return True


async def is_scanning(request) -> bool:
    """Call for a request that matched no route. True when this address has now asked for
    SECURITY_PROBE_THRESHOLD different addresses that do not exist, without a valid sign-in.

    Repeats of one address count once, and so does one address asked with different record ids, so a
    stale page or an old integration is not a scan. A sign-in we issued counts even after it expired.
    """
    threshold = int(settings.SECURITY_PROBE_THRESHOLD)
    ip = security_events.client_ip(request)
    if threshold < 1 or not ip or never_block(ip) or from_another_website(request) or _our_token(request) or _has_api_key(request):
        return False
    shape = _RECORD_ID.sub("/:id", request.url.path.rstrip("/"))
    path = hashlib.sha256(shape.encode()).hexdigest()[:16]
    new, _, _ = await rate_limiter.allow(f"{ip}:probe:{path}", 1, PROBE_WINDOW_SECONDS)
    if not new:
        return False
    below, _, _ = await rate_limiter.allow(f"{ip}:probe-count", threshold - 1, PROBE_WINDOW_SECONDS)
    return not below
