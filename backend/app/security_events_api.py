"""Security Operations Centre routes. Platform staff only; never a company administrator."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import security_events as svc
from app.db import get_db
from app.rbac import is_platform_owner_role
from app.security import require_platform_permission

router = APIRouter(prefix="/platform/security", tags=["platform"])
Severity = Literal["low", "medium", "high", "critical"]


def env(data=None, message: str = "Operation completed successfully"):
    return {"success": True, "data": data, "message": message}


def _owner_or_admin(claims: dict = Depends(require_platform_permission("platform", "read"))) -> dict:
    role = claims.get("role") or ""
    if not (is_platform_owner_role(role) or role == "platform_admin"):
        raise HTTPException(status_code=403, detail="Only the software owner or a platform admin can do this")
    return claims


@router.get("/overview")
async def overview(
    hours: int = Query(24, ge=1, le=720),
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "read")),
):
    return env(await svc.overview(db, hours=hours))


@router.get("/events")
async def events(
    severity: Severity | None = Query(None),
    category: str | None = Query(None, max_length=60),
    ip: str | None = Query(None, max_length=64),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "read")),
):
    q = select(m.SecurityEvent).order_by(m.SecurityEvent.created_at.desc()).limit(limit)
    if severity:
        q = q.where(m.SecurityEvent.severity == severity)
    if category:
        q = q.where(m.SecurityEvent.category == category)
    if ip:
        q = q.where(m.SecurityEvent.ip_address == ip)
    return env([svc.serialize(e) for e in (await db.execute(q)).scalars().all()])


@router.get("/alerts")
async def alerts(
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "read")),
):
    rows = (await db.execute(
        select(m.SecurityAlert).order_by(m.SecurityAlert.created_at.desc()).limit(limit)
    )).scalars().all()
    return env([
        {"id": a.id, "event_id": a.event_id, "severity": a.severity, "subject": a.subject,
         "status": a.status, "attempts": a.attempts, "channels": a.sent_channels or [],
         "suppressed": a.suppressed_count, "last_error": a.last_error,
         "at": a.created_at.isoformat(), "sent_at": a.sent_at.isoformat() if a.sent_at else None}
        for a in rows
    ])


@router.post("/verify")
async def verify(
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "read")),
):
    return env(await svc.verify_chain(db))


@router.post("/test-alert")
async def test_alert(
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(_owner_or_admin),
):
    """Queue and deliver a LOW test alert so the owner can confirm the channels work."""
    event = await svc.record(
        db, category="test", severity="high", reason="Test alert requested from the console",
        response="None needed", user_id=claims.get("sub"), details={"by": claims.get("sub")},
    )
    await db.commit()
    result = await svc.deliver_pending(db)
    return env({"event_id": event.id if event else None, **result})
