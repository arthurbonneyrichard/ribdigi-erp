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
from app.log_redaction import redact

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


async def _latest_link(db: AsyncSession) -> tuple[str, datetime | None]:
    row = (
        await db.execute(
            select(m.SecurityEvent.integrity_hash, m.SecurityEvent.created_at)
            .where(m.SecurityEvent.integrity_hash.is_not(None))
            .order_by(m.SecurityEvent.created_at.desc(), m.SecurityEvent.id.desc())
            .limit(1)
        )
    ).first()
    return (row[0], row[1]) if row else (GENESIS, None)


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
        "endpoint": redact(request.url.path)[:300],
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
            event.prev_hash, latest = await _latest_link(db)
            # The chain is read back in time order, so each event must be later than the one before it:
            # two with the same clock reading would sort by their random ids and look like tampering.
            if latest is not None:
                latest = latest.replace(tzinfo=None)
                if event.created_at <= latest:
                    event.created_at = latest + timedelta(microseconds=1)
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


DEFAULT_SETTINGS: dict[str, Any] = {
    "email": {"enabled": True},
    "whatsapp": {"enabled": False, "min_severity": "high", "to": []},
    "sms": {"enabled": False, "min_severity": "critical", "to": []},
}


async def get_settings(db: AsyncSession) -> dict[str, Any]:
    row = await db.get(m.SecuritySetting, "alerts")
    out = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    for key, val in ((row.value if row else None) or {}).items():
        if key in out and isinstance(val, dict):
            out[key].update(val)
    return out


async def save_settings(db: AsyncSession, value: dict[str, Any], *, by: str | None) -> dict[str, Any]:
    row = await db.get(m.SecuritySetting, "alerts")
    if row is None:
        row = m.SecuritySetting(key="alerts", value=value)
        db.add(row)
    row.value, row.updated_by, row.updated_at = value, by, _now()
    await db.flush()
    return await get_settings(db)


def _short(subject: str, body: str) -> str:
    """One compact message for phones (SMS and WhatsApp): no repeated heading."""
    lines = [ln for ln in body.splitlines() if ln and not ln.startswith("RIBDIGI ERP SECURITY ALERT")]
    return (subject + "\n" + "\n".join(lines))[:900]


async def _send_whatsapp(text: str, to_list: list[str]) -> str | None:
    """None on success, else a short error. Needs the business number's id and token in the environment."""
    from app import house_whatsapp

    pid, token = (settings.SECURITY_WHATSAPP_PHONE_NUMBER_ID or "").strip(), (settings.SECURITY_WHATSAPP_TOKEN or "").strip()
    if not (pid and token):
        return "WhatsApp is not set up on the server"
    template = (settings.SECURITY_WHATSAPP_TEMPLATE or "").strip()
    content = (
        {"type": "template", "template": {"name": template, "language": {"code": settings.SECURITY_WHATSAPP_LANGUAGE or "en"},
                                           "components": [{"type": "body", "parameters": [{"type": "text", "text": text[:900]}]}]}}
        if template else {"type": "text", "text": {"body": text[:900]}}
    )
    failed = 0
    for to in to_list:
        try:
            await house_whatsapp.send_message(pid, token, to.lstrip("+"), content)
        except Exception as exc:
            failed += 1
            logger.warning("security WhatsApp to %s failed: %s", to[-4:], type(exc).__name__)
    return None if not failed else f"WhatsApp failed for {failed} of {len(to_list)}"


async def _send_sms(text: str, to_list: list[str]) -> str | None:
    from app import sms

    failed = 0
    for to in to_list:
        try:
            res = await sms.send_sms(to=to, body=text[:300])
            if not res.sent and res.mode != "dev":
                failed += 1
        except Exception:
            failed += 1
    return None if not failed else f"SMS failed for {failed} of {len(to_list)}"


async def deliver_pending(db: AsyncSession, *, limit: int = 20) -> dict[str, int]:
    """Send due alerts on every channel the owner switched on; retry only what is still missing.

    Core channels are the dashboard note and email (an alert counts as delivered once either lands).
    WhatsApp and SMS are extra: when switched on for the alert's severity they are also required, so
    a failed text keeps the alert retrying. Nothing is silently dropped.
    """
    from app import emailer
    from app import notifications as notes
    from app.server_monitor import platform_tenant_id

    sent = failed = retry = 0
    tenant_id = await platform_tenant_id(db)
    cfg = await get_settings(db)
    due = (
        await db.execute(
            select(m.SecurityAlert)
            .where(m.SecurityAlert.status == "pending", m.SecurityAlert.next_attempt_at <= _now())
            .order_by(m.SecurityAlert.created_at)
            .limit(limit)
        )
    ).scalars().all()
    for alert in due:
        done = set(alert.sent_channels or [])
        errors: list[str] = []
        if not ({"dashboard", "email"} & done):
            try:
                if not tenant_id:
                    raise RuntimeError("no platform company to alert")
                note = await notes.notify_platform_event(
                    db, tenant_id=tenant_id, category="platform_security", title=alert.subject,
                    message=alert.body, entity_type="security_event", entity_id=alert.event_id, send_email=False,
                )
                if note is not None:
                    done.add("dashboard")
                to_list = await _recipients(db, tenant_id) if cfg["email"].get("enabled", True) else []
                mail_ok = 0
                for to in to_list:
                    try:
                        await emailer.send_email(to=to, subject=alert.subject, text_body=alert.body, html_body=None)
                        mail_ok += 1
                    except Exception as exc:  # one bad mailbox must not block the rest
                        errors.append(f"email: {type(exc).__name__}")
                if mail_ok:
                    done.add("email")
                if to_list and not mail_ok:
                    raise RuntimeError(errors[-1] if errors else "email failed")
                if not ({"dashboard", "email"} & done):
                    raise RuntimeError("no channel delivered")
            except Exception as exc:
                errors.append((str(exc) or type(exc).__name__)[:200])
        wanted_extra: list[str] = []
        for name, sender in (("whatsapp", _send_whatsapp), ("sms", _send_sms)):
            c = cfg[name]
            if (c.get("enabled") and c.get("to") and name not in done
                    and _RANK[alert.severity] >= _RANK[normalize_severity(c.get("min_severity"))]):
                wanted_extra.append(name)
                err = await sender(_short(alert.subject, alert.body), list(c["to"]))
                if err:
                    errors.append(err)
                else:
                    done.add(name)
        core_ok = bool({"dashboard", "email"} & done)
        extra_missing = [n for n in wanted_extra if n not in done]
        alert.attempts = (alert.attempts or 0) + 1
        alert.sent_channels = sorted(done)
        alert.last_error = "; ".join(errors)[:300] or None
        if core_ok and not extra_missing:
            alert.status, alert.sent_at = "sent", _now()
            sent += 1
        elif alert.attempts >= int(settings.SECURITY_ALERT_MAX_ATTEMPTS):
            alert.status = "partial" if done else "failed"
            alert.sent_at = _now() if done else None
            failed += 1
        else:
            alert.next_attempt_at = _now() + _backoff(alert.attempts)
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


async def daily_summary(db: AsyncSession, *, hours: int = 24) -> m.SecurityAlert | None:
    """Queue one plain-language summary of the last day (sent by the normal alert delivery).

    Always queued, even on a quiet day, so silence from this message means the monitoring is down.
    """
    key = f"daily-summary:{_now().date().isoformat()}"
    if (await db.execute(select(m.SecurityAlert.id).where(m.SecurityAlert.dedupe_key == key).limit(1))).first():
        return None
    ov = await overview(db, hours=hours)
    sev = ov["events_by_severity"]
    cats = (await db.execute(
        select(m.SecurityEvent.category, func.count()).where(m.SecurityEvent.created_at >= _now() - timedelta(hours=hours))
        .group_by(m.SecurityEvent.category).order_by(func.count().desc()).limit(6)
    )).all()
    blocks = (await db.execute(select(func.count()).select_from(m.IpBlock).where(m.IpBlock.status == "active"))).scalar() or 0
    chain = await verify_chain(db)
    lines = [
        "RIBDIGI ERP DAILY SECURITY SUMMARY", "",
        f"Last {hours} hours: critical {sev.get('critical', 0)}, high {sev.get('high', 0)}, "
        f"medium {sev.get('medium', 0)}, low {sev.get('low', 0)}.",
        "Most seen: " + (", ".join(f"{c.replace('_', ' ')} ({n})" for c, n in cats) or "nothing"),
        f"Addresses currently blocked: {blocks}.",
        "Busiest sources: " + (", ".join(f"{r['ip']} ({r['events']})" for r in ov["top_ips"][:3]) or "none"),
        f"Event log integrity: {'intact' if chain['ok'] else 'BROKEN - investigate'} ({chain['checked']} records).",
        f"Overall: {ov['status']}.",
    ]
    alert = m.SecurityAlert(
        id=m.uid(), event_id="summary", dedupe_key=key, severity="critical" if not chain["ok"] else "low",
        subject="Ribdigi security: daily summary", body="\n".join(lines), status="pending", attempts=0,
        next_attempt_at=_now(), sent_channels=[], created_at=_now(),
    )
    db.add(alert)
    await db.flush()
    return alert
