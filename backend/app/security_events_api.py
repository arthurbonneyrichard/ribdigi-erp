"""Security Operations Centre routes. Platform staff only; never a company administrator."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import security_events as svc
from app import security_stepup as stepup
from app.config import settings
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


async def _critical(claims: dict = Depends(stepup.require_step_up), _who: dict = Depends(_owner_or_admin)) -> dict:
    """Owner/admin who has just confirmed their password again."""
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
    claims: dict = Depends(_critical),
):
    """Queue and deliver a LOW test alert so the owner can confirm the channels work."""
    event = await svc.record(
        db, category="test", severity="high", reason="Test alert requested from the console",
        response="None needed", user_id=claims.get("sub"), details={"by": claims.get("sub")},
    )
    await db.commit()
    result = await svc.deliver_pending(db)
    return env({"event_id": event.id if event else None, **result})


# --- IP blocks ---------------------------------------------------------------------------------
import ipaddress  # noqa: E402
from datetime import datetime  # noqa: E402

from pydantic import BaseModel, ConfigDict, Field  # noqa: E402

from app import security_defense as defense  # noqa: E402


class BlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ip: str = Field(min_length=3, max_length=64)
    reason: str = Field(min_length=3, max_length=300)
    hours: int | None = Field(24, ge=1, le=24 * 365)  # null = until lifted


def _block_json(b: m.IpBlock) -> dict:
    return {
        "id": b.id, "ip": b.ip_address, "reason": b.reason, "source": b.source, "status": b.status,
        "created_at": b.created_at.isoformat(), "expires_at": b.expires_at.isoformat() if b.expires_at else None,
        "lifted_at": b.lifted_at.isoformat() if b.lifted_at else None,
    }


@router.get("/blocks")
async def list_blocks(
    active_only: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "read")),
):
    q = select(m.IpBlock).order_by(m.IpBlock.created_at.desc()).limit(300)
    if active_only:
        q = q.where(m.IpBlock.status == "active")
    rows = (await db.execute(q)).scalars().all()
    now = datetime.utcnow()
    return env([_block_json(b) for b in rows if not active_only or b.expires_at is None or b.expires_at > now])


@router.post("/blocks")
async def add_block(
    body: BlockIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(_critical),
):
    try:
        ip = str(ipaddress.ip_address(body.ip.strip()))
    except ValueError:
        raise HTTPException(status_code=422, detail="Not a valid IP address")
    if defense.never_block(ip) or ip == svc.client_ip(request):
        raise HTTPException(status_code=409, detail="This address cannot be blocked (loopback, allow-listed or your own)")
    row = await defense.block(db, ip, reason=body.reason, hours=body.hours, source="manual", by=claims.get("sub"))
    await svc.record(db, category="ip_block", severity="medium", ip_address=ip, user_id=claims.get("sub"),
                     reason=f"Blocked by staff: {body.reason}", response="Address blocked", alert=False)
    await db.commit()
    return env(_block_json(row))


@router.post("/blocks/{block_id}/lift")
async def lift_block(
    block_id: str,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(_critical),
):
    row = await db.get(m.IpBlock, block_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Block not found")
    await defense.lift(db, row, by=claims.get("sub"))
    await svc.record(db, category="ip_unblock", severity="low", ip_address=row.ip_address,
                     user_id=claims.get("sub"), reason="Block lifted by staff", response="Address allowed again",
                     alert=False)
    await db.commit()
    return env(_block_json(row))


# --- account containment -----------------------------------------------------------------------
@router.post("/users/{user_id}/revoke-sessions")
async def revoke_user_sessions(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(_critical),
):
    user = await db.get(m.User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    n = await stepup.revoke_sessions(db, user.id)
    await svc.record(db, category="sessions_revoked", severity="medium", user_id=user.id, tenant_id=user.tenant_id,
                     reason=f"All sessions revoked by staff ({claims.get('sub')})", response=f"{n} sessions ended",
                     alert=False)
    await db.commit()
    return env({"revoked": n})


@router.post("/users/{user_id}/suspend")
async def suspend_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(_critical),
):
    """Disable a compromised account and end its sessions. Re-enable from the Users screen."""
    if user_id == claims.get("sub"):
        raise HTTPException(status_code=409, detail="You cannot suspend your own account")
    user = await db.get(m.User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = False
    n = await stepup.revoke_sessions(db, user.id)
    await svc.record(db, category="account_suspended", severity="high", user_id=user.id, tenant_id=user.tenant_id,
                     reason=f"Account suspended by staff ({claims.get('sub')})",
                     response=f"Account disabled, {n} sessions ended")
    await db.commit()
    return env({"suspended": True, "revoked": n})


# --- alert channels and recipients --------------------------------------------------------------
class ChannelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    min_severity: Severity = "high"
    to: list[str] = Field(default_factory=list, max_length=10)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email_enabled: bool = True
    whatsapp: ChannelIn = ChannelIn(min_severity="high")
    sms: ChannelIn = ChannelIn(min_severity="critical")


def _phone(raw: str) -> str:
    import re

    p = re.sub(r"[\s\-()]", "", raw or "")
    if not re.fullmatch(r"\+\d{8,15}", p):
        raise HTTPException(status_code=422, detail=f"Not a phone number with country code: {raw[:20]}")
    return p


def _public_settings(cfg: dict) -> dict:
    return {
        "email_enabled": cfg["email"].get("enabled", True),
        "whatsapp": cfg["whatsapp"], "sms": cfg["sms"],
        "whatsapp_ready": bool(settings.SECURITY_WHATSAPP_PHONE_NUMBER_ID and settings.SECURITY_WHATSAPP_TOKEN),
        "sms_ready": bool(settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_FROM_NUMBER),
    }


@router.get("/settings")
async def get_alert_settings(
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "read")),
):
    return env(_public_settings(await svc.get_settings(db)))


@router.put("/settings")
async def put_alert_settings(
    body: SettingsIn,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(_critical),
):
    value = {
        "email": {"enabled": body.email_enabled},
        "whatsapp": {"enabled": body.whatsapp.enabled, "min_severity": body.whatsapp.min_severity,
                     "to": [_phone(x) for x in body.whatsapp.to]},
        "sms": {"enabled": body.sms.enabled, "min_severity": body.sms.min_severity,
                "to": [_phone(x) for x in body.sms.to]},
    }
    cfg = await svc.save_settings(db, value, by=claims.get("sub"))
    await svc.record(db, category="control_change", severity="medium", user_id=claims.get("sub"),
                     reason="Security alert channels or recipients changed", response="Saved", alert=False,
                     details={"whatsapp": body.whatsapp.enabled, "sms": body.sms.enabled, "email": body.email_enabled})
    await db.commit()
    return env(_public_settings(cfg))


@router.get("/events/export")
async def export_events(
    hours: int = Query(168, ge=1, le=24 * 90),
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(_critical),
):
    """CSV of recent security events (needs a fresh confirmation: it lists addresses and accounts)."""
    import csv
    import io
    from datetime import timedelta

    from fastapi.responses import Response

    from app.spreadsheet import safe_text as safe_cell

    rows = (await db.execute(
        select(m.SecurityEvent).where(m.SecurityEvent.created_at >= datetime.utcnow() - timedelta(hours=hours))
        .order_by(m.SecurityEvent.created_at.desc()).limit(50000)
    )).scalars().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time_utc", "severity", "category", "reason", "response", "ip", "endpoint", "method", "user_id", "tenant_id"])
    for e in rows:
        w.writerow([safe_cell(x) for x in (e.created_at.isoformat(), e.severity, e.category, e.reason, e.response,
                                          e.ip_address, e.endpoint, e.method, e.user_id, e.tenant_id)])
    await svc.record(db, category="report_export", severity="low", user_id=claims.get("sub"),
                     reason=f"Security events exported ({len(rows)} rows)", response="Exported", alert=False)
    await db.commit()
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="security-events.csv"'})
