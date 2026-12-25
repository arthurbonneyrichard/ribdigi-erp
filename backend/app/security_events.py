"""Security Operations Centre core: append-only security events and a durable alert queue.

record() writes one hash-chained event and, when its severity reaches the configured floor,
queues one alert. Repeats of the same threat from the same source inside the cooldown are
counted on the earlier alert instead of sending again (no alert flooding).
deliver_pending() sends queued alerts (dashboard note + email to platform staff), retries with
backoff, and gives up only after SECURITY_ALERT_MAX_ATTEMPTS. Recording never raises into the
caller: a security feature must not take a sign-in down.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.audit import redact_audit_details
from app.config import settings

logger = logging.getLogger(__name__)

GENESIS = "0" * 64
SEVERITIES = ("low", "medium", "high", "critical")
_RANK = {s: i for i, s in enumerate(SEVERITIES)}
CATEGORY_LABEL = {
    "brute_force": "Brute-force sign-in attack",
    "account_locked": "Account locked after repeated failures",
    "sql_injection": "SQL injection indicators",
    "xss": "Cross-site scripting attempt",
    "path_traversal": "Path traversal attempt",
    "command_injection": "Command injection indicators",
    "cross_tenant": "Cross-company data access attempt",
    "privilege_escalation": "Privilege escalation attempt",
    "unauthorized_admin": "Unauthorised administrative access",
    "honeypot": "Decoy endpoint touched",
    "api_abuse": "API abuse",
    "malicious_upload": "Suspicious file upload",
    "control_tampering": "Security control tampering",
    "new_device": "New device sign-in",
    "test": "Test alert",
}


def normalize_severity(value: str | None) -> str:
    v = (value or "").strip().lower()
    return v if v in _RANK else "medium"


def _now() -> datetime:
    return datetime.utcnow()


def canonical(row: dict[str, Any]) -> str:
    return json.dumps(row, sort_keys=True, default=str, separators=(",", ":"))


def _hash_fields(event: m.SecurityEvent) -> dict[str, Any]:
    return {
        "id": event.id,
        "created_at": event.created_at.isoformat(),
        "category": event.category,
        "severity": event.severity,
        "reason": event.reason,
        "response": event.response,
        "ip": event.ip_address,
        "tenant_id": event.tenant_id,
        "user_id": event.user_id,
        "endpoint": event.endpoint,
        "details": event.details or {},
    }


def link_hash(prev: str, event: m.SecurityEvent) -> str:
    return hashlib.sha256(f"{prev}|{canonical(_hash_fields(event))}".encode()).hexdigest()


async def _latest_hash(db: AsyncSession) -> str:
    value = (
        await db.execute(
            select(m.SecurityEvent.integrity_hash)
            .where(m.SecurityEvent.integrity_hash.is_not(None))
            .order_by(m.SecurityEvent.created_at.desc(), m.SecurityEvent.id.desc())
            .limit(1)
        )
    ).scalar()
    return value or GENESIS


def client_ip(request: Any) -> str | None:
    if request is None:
        return None
    from app.auth_guard import client_ip_from_request

    return client_ip_from_request(request)


def _request_bits(request: Any) -> dict[str, Any]:
    if request is None:
        return {}
    from app.auth_guard import client_ip_from_request

    return {
        "ip_address": client_ip_from_request(request),
        "endpoint": request.url.path[:300],
        "method": request.method[:10],
        "user_agent": (request.headers.get("user-agent") or "")[:255] or None,
    }


async def record(
    db: AsyncSession,
    *,
    category: str,
    severity: str,
    reason: str,
    response: str | None = None,
    request: Any = None,
    ip_address: str | None = None,
    endpoint: str | None = None,
    tenant_id: str | None = None,
    user_id: str | None = None,
    details: dict | None = None,
    alert: bool = True,
) -> m.SecurityEvent | None:
    """Append one event (and queue an alert when it is serious enough). Never raises."""
    try:
        async with db.begin_nested():
            if db.get_bind().dialect.name == "postgresql":
                await db.execute(text("SELECT pg_advisory_xact_lock(hashtext('security-events-chain'))"))
            bits = _request_bits(request)
            event = m.SecurityEvent(
                created_at=_now(),
                category=category[:60],
                severity=normalize_severity(severity),
                reason=reason[:500],
                response=(response or None) and response[:300],
                ip_address=ip_address or bits.get("ip_address"),
                tenant_id=tenant_id,
                user_id=user_id,
                endpoint=endpoint or bits.get("endpoint"),
                method=bits.get("method"),
                user_agent=bits.get("user_agent"),
                details=redact_audit_details(details),
            )
            event.id = m.uid()
            event.prev_hash = await _latest_hash(db)
            event.integrity_hash = link_hash(event.prev_hash, event)
            db.add(event)
            await db.flush()
            if alert and _RANK[event.severity] >= _RANK[normalize_severity(settings.SECURITY_ALERT_MIN_SEVERITY)]:
                await _queue_alert(db, event)
        return event
    except Exception:
        logger.exception("security event not recorded category=%s", category)
        return None


def _dedupe_key(event: m.SecurityEvent) -> str:
    return f"{event.category}:{event.severity}:{event.ip_address or event.user_id or event.tenant_id or '-'}"[:200]


def alert_text(event: m.SecurityEvent, response: str | None = None) -> tuple[str, str]:
    label = CATEGORY_LABEL.get(event.category, event.category.replace("_", " ").capitalize())
    sev = event.severity.upper()
    status = "INVESTIGATION REQUIRED" if event.severity in ("high", "critical") else "FOR YOUR INFORMATION"
    body = "\n".join(
        [
            "RIBDIGI ERP SECURITY ALERT",
            "",
            f"Severity: {sev}",
            f"Threat: {label}.",
            f"Source IP: {event.ip_address or 'unknown'}",
            f"Target: {event.endpoint or 'n/a'}",
            f"Time: {event.created_at.isoformat(timespec='seconds')} UTC",
            f"Detection: {event.reason}",
            f"Automated response: {response or event.response or 'None taken'}",
            f"Status: {status}.",
        ]
    )
    return f"[{sev}] Ribdigi security: {label}", body


async def _queue_alert(db: AsyncSession, event: m.SecurityEvent) -> None:
    key = _dedupe_key(event)
    since = _now() - timedelta(minutes=max(int(settings.SECURITY_ALERT_COOLDOWN_MINUTES), 0))
    recent = (
        await db.execute(
            select(m.SecurityAlert)
            .where(m.SecurityAlert.dedupe_key == key, m.SecurityAlert.created_at >= since)
            .order_by(m.SecurityAlert.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if recent is not None:
        recent.suppressed_count = (recent.suppressed_count or 0) + 1
        return
    subject, body = alert_text(event)
    db.add(
        m.SecurityAlert(
            id=m.uid(), event_id=event.id, dedupe_key=key, severity=event.severity,
            subject=subject[:200], body=body, status="pending", attempts=0,
            next_attempt_at=_now(), sent_channels=[], created_at=_now(),
        )
    )


async def _recipients(db: AsyncSession, tenant_id: str) -> list[str]:
    from app import notifications as notes
    from app.rbac import PLATFORM_ROLES

    out: set[str] = set()
    for user in await notes.users_for_roles(db, tenant_id, sorted(PLATFORM_ROLES)):
        if user.email and await notes.channel_enabled(
            db, tenant_id=tenant_id, user_id=user.id, category="platform_security", channel="email"
        ):
            out.add(user.email)
    return sorted(out)


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(60 * (2 ** max(attempts - 1, 0)), 3600))


async def deliver_pending(db: AsyncSession, *, limit: int = 20) -> dict[str, int]:
    """Send due alerts. A failed send is retried with backoff; nothing is silently dropped."""
    from app import emailer
    from app import notifications as notes
    from app.server_monitor import platform_tenant_id

    sent = failed = retry = 0
    tenant_id = await platform_tenant_id(db)
    due = (
        await db.execute(
            select(m.SecurityAlert)
            .where(m.SecurityAlert.status == "pending", m.SecurityAlert.next_attempt_at <= _now())
            .order_by(m.SecurityAlert.created_at)
            .limit(limit)
        )
    ).scalars().all()
    for alert in due:
        channels: list[str] = []
        error: str | None = None
        try:
            if not tenant_id:
                raise RuntimeError("no platform company to alert")
            note = await notes.notify_platform_event(
                db, tenant_id=tenant_id, category="platform_security", title=alert.subject,
                message=alert.body, entity_type="security_event", entity_id=alert.event_id,
                send_email=False,
            )
            if note is not None:
                channels.append("dashboard")
            to_list = await _recipients(db, tenant_id)
            mail_ok = 0
            for to in to_list:
                try:
                    await emailer.send_email(to=to, subject=alert.subject, text_body=alert.body, html_body=None)
                    mail_ok += 1
                except Exception as exc:  # one bad mailbox must not block the rest
                    error = f"email: {type(exc).__name__}"
            if mail_ok:
                channels.append("email")
            if to_list and not mail_ok:
                raise RuntimeError(error or "email failed")
            if not channels:
                raise RuntimeError("no channel delivered")
        except Exception as exc:
            error = (str(exc) or type(exc).__name__)[:300]
        alert.attempts = (alert.attempts or 0) + 1
        if channels:
            alert.status, alert.sent_at, alert.sent_channels = "sent", _now(), channels
            alert.last_error = error
            sent += 1
        elif alert.attempts >= int(settings.SECURITY_ALERT_MAX_ATTEMPTS):
            alert.status, alert.last_error = "failed", error
            failed += 1
        else:
            alert.next_attempt_at = _now() + _backoff(alert.attempts)
            alert.last_error = error
            retry += 1
    await db.commit()
    return {"sent": sent, "retry": retry, "failed": failed}


async def verify_chain(db: AsyncSession, *, limit: int = 100000) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(m.SecurityEvent).order_by(m.SecurityEvent.created_at, m.SecurityEvent.id).limit(limit)
        )
    ).scalars().all()
    prev = GENESIS
    for i, row in enumerate(rows):
        if row.prev_hash != prev or row.integrity_hash != link_hash(prev, row):
            return {"ok": False, "checked": i + 1, "broken_at": row.id}
        prev = row.integrity_hash
    return {"ok": True, "checked": len(rows), "broken_at": None}


def serialize(e: m.SecurityEvent) -> dict[str, Any]:
    return {
        "id": e.id, "at": e.created_at.isoformat(), "category": e.category, "severity": e.severity,
        "reason": e.reason, "response": e.response, "ip": e.ip_address, "tenant_id": e.tenant_id,
        "user_id": e.user_id, "endpoint": e.endpoint, "method": e.method,
        "user_agent": e.user_agent, "status": e.status, "details": e.details or {},
    }


async def overview(db: AsyncSession, *, hours: int = 24) -> dict[str, Any]:
    since = _now() - timedelta(hours=hours)
    by_sev = dict(
        (await db.execute(
            select(m.SecurityEvent.severity, func.count())
            .where(m.SecurityEvent.created_at >= since).group_by(m.SecurityEvent.severity)
        )).all()
    )
    top_ips = (await db.execute(
        select(m.SecurityEvent.ip_address, func.count().label("n"))
        .where(m.SecurityEvent.created_at >= since, m.SecurityEvent.ip_address.is_not(None))
        .group_by(m.SecurityEvent.ip_address).order_by(func.count().desc()).limit(10)
    )).all()
    alerts = dict(
        (await db.execute(select(m.SecurityAlert.status, func.count()).group_by(m.SecurityAlert.status))).all()
    )
    open_serious = (await db.execute(
        select(func.count()).select_from(m.SecurityEvent).where(
            m.SecurityEvent.status == "open", m.SecurityEvent.severity.in_(["high", "critical"])
        )
    )).scalar() or 0
    status = "critical" if by_sev.get("critical") else "attention" if open_serious else "normal"
    return {
        "window_hours": hours, "status": status, "events_by_severity": by_sev,
        "open_serious": open_serious, "top_ips": [{"ip": ip, "events": n} for ip, n in top_ips],
        "alerts": alerts,
    }


async def cross_tenant_attempt(db: AsyncSession, request: Any, *, token_tenant: str, asked_tenant: str, user_id: str | None) -> None:
    """A signed-in caller named a different company in X-Tenant-ID.

    One mismatch is MEDIUM, because a browser can keep an old company header after switching. Three
    or more from one address in 10 minutes is probing: CRITICAL, and it alerts. Never raises.
    """
    try:
        ip = client_ip(request)
        since = _now() - timedelta(minutes=10)
        earlier = (await db.execute(
            select(func.count()).select_from(m.SecurityEvent).where(
                m.SecurityEvent.category == "cross_tenant", m.SecurityEvent.ip_address == ip,
                m.SecurityEvent.created_at >= since)
        )).scalar() or 0
        critical = earlier >= 2
        await record(
            db, category="cross_tenant", severity="critical" if critical else "medium", request=request,
            tenant_id=token_tenant, user_id=user_id, alert=critical,
            reason=("Repeated requests naming another company" if critical else "Request named another company")
                   + f" (asked {str(asked_tenant)[:8]}…)",
            response="Request refused (403)",
        )
        await db.commit()
    except Exception:
        logger.exception("cross-tenant event not recorded")
