"""The company error log: what failed, for whom, how often, and whether it has been dealt with.

Rows come from two places. The server writes one when a request dies with an unexpected or
database error. Devices send what the server cannot see: lost connections, time-outs, crashed
screens, failed printing and failed offline sync, as well as the refusals their users were shown.

The same failure repeating adds to one open row instead of filling the list. Query strings are
never stored, ids in paths are blanked, and no stack trace or SQL is kept.

Rows live in the company's own database, next to its audit log. Writing one is always best
effort: a failure here must never change the answer to the request that failed.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app import models as m

logger = logging.getLogger(__name__)

CATEGORIES = (
    "network", "printer", "sync", "page", "authentication", "access",
    "database", "pos", "server", "validation",
)
SEVERITIES = ("critical", "error", "warning")
#: Most open problems one company can hold. Repeats of a known one are always counted.
OPEN_LIMIT = 1000
KEEP_RESOLVED_DAYS = 90
WRITE_TIMEOUT_SECONDS = 3.0

_POS_PREFIXES = ("/pos", "/restaurant/till", "/bakery/till", "/gym/shop/sales", "/hotel/shop/sales")
_MODULES = {
    "auth": "Sign-in", "pos": "Point of Sale", "sales": "Sales", "inventory": "Inventory",
    "products": "Products", "catalog": "Products", "purchasing": "Purchasing", "suppliers": "Suppliers",
    "customers": "Customers", "credit": "Credit and payments", "accounting": "Accounting",
    "expenses": "Expenses", "tax": "Tax", "reports": "Reports", "stores": "Stores", "users": "Users",
    "restaurant": "Restaurant", "hotel": "Hotel", "bakery": "Bakery", "fmcg": "Distribution",
    "gym": "Gym", "hrm": "HR", "hospital": "Pharmacy", "printers": "Printers", "backup": "Backup",
    "ecommerce": "Online store", "platform": "Platform", "settings": "Settings", "tenants": "Company",
}
_OPAQUE = re.compile(r"^(?:\d+|[0-9a-fA-F-]{32,36}|[A-Za-z0-9_\-]{25,})$")


def clean_path(path: str) -> str:
    """API path without the prefix, query string or anything that identifies one record."""
    bare = (path or "").split("?")[0].split("#")[0].strip()
    if bare.startswith("/api/v1"):
        bare = bare[len("/api/v1"):]
    parts = [":id" if _OPAQUE.match(p) else p for p in bare.split("/") if p]
    return ("/" + "/".join(parts))[:300] if parts else ""


def module_name(path: str) -> str:
    first = next((p for p in path.split("/") if p), "")
    return _MODULES.get(first, first[:40])


def categorise(kind: str, status: int | None, path: str, *, database: bool = False) -> str:
    if kind in ("network", "timeout"):
        return "network"
    if kind in ("printer", "sync", "page"):
        return kind
    if status == 401:
        return "authentication"
    if status == 403:
        return "access"
    if database:
        return "database"
    if path.startswith(_POS_PREFIXES):
        return "pos"
    if status is None or status >= 500:
        return "server"
    return "validation"


def fingerprint(category: str, method: str, path: str, status: int | None, code: str, title: str) -> str:
    # Failures with no route (a crashed screen, a printer) are told apart by their title.
    text = "|".join([category, method, path, str(status or ""), code, "" if path else title])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cut(value: str | None, size: int) -> str:
    return " ".join(str(value or "").split())[:size]


async def record(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    source: str,
    kind: str,
    severity: str,
    title: str,
    message: str,
    method: str = "",
    path: str = "",
    status_code: int | None = None,
    error_code: str | None = None,
    reference: str | None = None,
    diagnostic: str | None = None,
    device_id: str | None = None,
    database: bool = False,
) -> m.ErrorReport | None:
    """Add a failure, or count it again on its open row. The caller commits."""
    route = clean_path(path)
    verb = _cut(method, 8).upper()
    reference = _cut(reference, 64) or None
    now = datetime.utcnow()

    if reference:
        # The server and the device describe the same failed request: keep one row, counted once.
        same = (
            await db.execute(
                select(m.ErrorReport)
                .where(m.ErrorReport.tenant_id == tenant_id, m.ErrorReport.reference == reference)
                .limit(1)
            )
        ).scalar_one_or_none()
        if same is not None:
            same.device_id = same.device_id or _cut(device_id, 64) or None
            same.diagnostic = same.diagnostic or _cut(diagnostic, 200) or None
            return same

    category = categorise(kind, status_code, route, database=database)
    code = _cut(error_code, 80)
    key = fingerprint(category, verb, route, status_code, code, _cut(title, 120))
    row = (
        await db.execute(
            select(m.ErrorReport)
            .where(
                m.ErrorReport.tenant_id == tenant_id,
                m.ErrorReport.fingerprint == key,
                m.ErrorReport.resolved_at.is_(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is not None:
        row.occurrences += 1
        row.last_seen_at = now
        row.message = _cut(message, 600) or row.message
        row.reference = reference or row.reference
        row.user_id = user_id or row.user_id
        row.device_id = _cut(device_id, 64) or row.device_id
        row.diagnostic = _cut(diagnostic, 200) or row.diagnostic
        if severity == "critical":
            row.severity = severity
        return row

    await db.execute(
        delete(m.ErrorReport).where(
            m.ErrorReport.tenant_id == tenant_id,
            m.ErrorReport.resolved_at < now - timedelta(days=KEEP_RESOLVED_DAYS),
        )
    )
    held = (
        await db.execute(
            select(func.count())
            .select_from(m.ErrorReport)
            .where(m.ErrorReport.tenant_id == tenant_id, m.ErrorReport.resolved_at.is_(None))
        )
    ).scalar_one()
    if held >= OPEN_LIMIT:
        return None
    row = m.ErrorReport(
        tenant_id=tenant_id,
        user_id=user_id,
        fingerprint=key,
        reference=reference,
        source=source,
        category=category,
        severity=severity if severity in SEVERITIES else "error",
        title=_cut(title, 120) or "ERROR",
        message=_cut(message, 600),
        module=module_name(route),
        method=verb,
        path=route,
        status_code=status_code,
        error_code=code or None,
        diagnostic=_cut(diagnostic, 200) or None,
        device_id=_cut(device_id, 64) or None,
        occurrences=1,
        created_at=now,
        last_seen_at=now,
    )
    db.add(row)
    await db.flush()
    return row


async def record_server_failure(request: Request, exc: BaseException, reference: str | None) -> None:
    """Called from the error handlers. Never raises."""
    try:
        await asyncio.wait_for(_write_server_failure(request, exc, reference), WRITE_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - logging a failure must not become a second failure
        logger.warning("could not add a server failure to the error log", exc_info=True)


async def _write_server_failure(request: Request, exc: BaseException, reference: str | None) -> None:
    from app.audit_middleware import peek_access_claims
    from app.db import SessionLocal
    from app.desk_routing import route_to_company

    claims = peek_access_claims(request)
    if not claims:
        return  # Nobody signed in: there is no company to file it under. The server log has it.
    tenant_id = claims["tenant_id"]
    await route_to_company(tenant_id)
    factory = getattr(request.app.state, "session_factory", None) or SessionLocal
    database = isinstance(exc, SQLAlchemyError)
    async with factory() as db:
        await record(
            db,
            tenant_id=tenant_id,
            user_id=claims.get("sub"),
            source="server",
            kind="request",
            severity="critical" if isinstance(exc, OperationalError) else "error",
            title="DATABASE PROBLEM" if database else "SERVER PROBLEM",
            message="The server could not complete this request.",
            method=request.method,
            path=request.url.path,
            status_code=500,
            reference=reference,
            diagnostic=type(exc).__name__,
            database=database,
        )
        await db.commit()


def serialize(row: m.ErrorReport, names: dict[str, str]) -> dict:
    return {
        "id": row.id,
        "reference": row.reference,
        "source": row.source,
        "category": row.category,
        "severity": row.severity,
        "title": row.title,
        "message": row.message,
        "module": row.module,
        "method": row.method,
        "path": row.path,
        "status_code": row.status_code,
        "error_code": row.error_code,
        "diagnostic": row.diagnostic,
        "device_id": row.device_id,
        "user_id": row.user_id,
        "user_name": names.get(row.user_id or "", ""),
        "occurrences": row.occurrences,
        "first_seen_at": row.created_at.isoformat() + "Z",
        "last_seen_at": row.last_seen_at.isoformat() + "Z",
        "resolved_at": row.resolved_at.isoformat() + "Z" if row.resolved_at else None,
        "resolved_by_name": names.get(row.resolved_by or "", ""),
        "resolution_note": row.resolution_note,
    }


async def _names(db: AsyncSession, tenant_id: str, rows: list[m.ErrorReport]) -> dict[str, str]:
    ids = {i for row in rows for i in (row.user_id, row.resolved_by) if i}
    if not ids:
        return {}
    found = await db.execute(
        select(m.User.id, m.User.full_name).where(m.User.tenant_id == tenant_id, m.User.id.in_(ids))
    )
    return {uid: name for uid, name in found.all()}


async def list_reports(
    db: AsyncSession,
    tenant_id: str,
    *,
    state: str = "open",
    severity: str | None = None,
    category: str | None = None,
    reference: str | None = None,
    limit: int = 100,
) -> list[dict]:
    stmt = select(m.ErrorReport).where(m.ErrorReport.tenant_id == tenant_id)
    if state == "open":
        stmt = stmt.where(m.ErrorReport.resolved_at.is_(None))
    elif state == "resolved":
        stmt = stmt.where(m.ErrorReport.resolved_at.is_not(None))
    if severity:
        stmt = stmt.where(m.ErrorReport.severity == severity)
    if category:
        stmt = stmt.where(m.ErrorReport.category == category)
    if reference:
        stmt = stmt.where(m.ErrorReport.reference == reference)
    rows = list((await db.execute(stmt.order_by(m.ErrorReport.last_seen_at.desc()).limit(limit))).scalars())
    names = await _names(db, tenant_id, rows)
    return [serialize(row, names) for row in rows]


async def stats(db: AsyncSession, tenant_id: str) -> dict:
    mine = m.ErrorReport.tenant_id == tenant_id
    still_open = m.ErrorReport.resolved_at.is_(None)

    async def count(*where) -> int:
        return (await db.execute(select(func.count()).select_from(m.ErrorReport).where(mine, *where))).scalar_one()

    by_category = (
        await db.execute(
            select(m.ErrorReport.category, func.count()).where(mine, still_open).group_by(m.ErrorReport.category)
        )
    ).all()
    recurring = list(
        (
            await db.execute(
                select(m.ErrorReport)
                .where(mine, still_open, m.ErrorReport.occurrences >= 3)
                .order_by(m.ErrorReport.occurrences.desc())
                .limit(5)
            )
        ).scalars()
    )
    names = await _names(db, tenant_id, recurring)
    return {
        "open": await count(still_open),
        "critical_open": await count(still_open, m.ErrorReport.severity == "critical"),
        "resolved": await count(m.ErrorReport.resolved_at.is_not(None)),
        "seen_last_24h": await count(m.ErrorReport.last_seen_at >= datetime.utcnow() - timedelta(hours=24)),
        "open_by_category": {name: total for name, total in by_category},
        "recurring": [serialize(row, names) for row in recurring],
    }
