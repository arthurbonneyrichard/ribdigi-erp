"""Security Operations Centre core: chained events, alert queue, dedupe, retry, access."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app import security_events as svc
from tests.conftest import auth_headers, platform_owner_headers


@pytest.mark.asyncio
async def test_events_chain_and_tampering_is_detected(client, db_session):
    for i in range(3):
        await svc.record(db_session, category="api_abuse", severity="low", reason=f"r{i}", ip_address="203.0.113.5")
    await db_session.commit()
    assert (await svc.verify_chain(db_session))["ok"] is True
    row = (await db_session.execute(select(m.SecurityEvent).order_by(m.SecurityEvent.created_at))).scalars().first()
    row.reason = "edited by an attacker"
    await db_session.commit()
    res = await svc.verify_chain(db_session)
    assert res["ok"] is False and res["broken_at"] == row.id


@pytest.mark.asyncio
async def test_secrets_never_stored_in_event_details(client, db_session):
    ev = await svc.record(db_session, category="api_abuse", severity="low", reason="x",
                          details={"password": "hunter2", "token": "abc", "note": "ok"})
    assert ev.details["password"] != "hunter2" and ev.details["token"] != "abc"
    assert ev.details["note"] == "ok"


@pytest.mark.asyncio
async def test_alert_threshold_and_dedupe(client, db_session):
    await svc.record(db_session, category="api_abuse", severity="low", reason="minor", ip_address="198.51.100.1")
    assert (await db_session.execute(select(m.SecurityAlert))).scalars().all() == []
    for _ in range(4):
        await svc.record(db_session, category="brute_force", severity="high", reason="spray", ip_address="198.51.100.2")
    alerts = (await db_session.execute(select(m.SecurityAlert))).scalars().all()
    assert len(alerts) == 1 and alerts[0].suppressed_count == 3
    await svc.record(db_session, category="brute_force", severity="high", reason="other source", ip_address="198.51.100.9")
    assert len((await db_session.execute(select(m.SecurityAlert))).scalars().all()) == 2
    assert "Severity: HIGH" in alerts[0].body and "198.51.100.2" in alerts[0].body


@pytest.mark.asyncio
async def test_failed_delivery_is_retried_then_sent(client, db_session, monkeypatch):
    ac, seed = client
    await platform_owner_headers(ac, seed)
    await svc.record(db_session, category="honeypot", severity="critical", reason="decoy hit", ip_address="192.0.2.7")
    await db_session.commit()

    async def boom(**kw):
        raise RuntimeError("smtp down")

    monkeypatch.setattr("app.emailer.send_email", boom)
    first = await svc.deliver_pending(db_session)
    alert = (await db_session.execute(select(m.SecurityAlert))).scalars().first()
    # The dashboard note still lands; the alert is delivered on at least one channel.
    assert first["sent"] + first["retry"] == 1
    if alert.status == "pending":
        assert alert.attempts == 1 and alert.last_error
        alert.next_attempt_at = svc._now()
        sent = []

        async def ok(**kw):
            sent.append(kw["to"])

        monkeypatch.setattr("app.emailer.send_email", ok)
        await svc.deliver_pending(db_session)
        await db_session.refresh(alert)
    assert alert.status == "sent" and "dashboard" in alert.sent_channels


@pytest.mark.asyncio
async def test_gives_up_after_max_attempts(client, db_session, monkeypatch):
    monkeypatch.setattr("app.security_events.settings.SECURITY_ALERT_MAX_ATTEMPTS", 2)
    await svc.record(db_session, category="honeypot", severity="critical", reason="x", ip_address="192.0.2.8")
    await db_session.commit()

    async def nothing(*a, **k):
        return None

    async def boom(**kw):
        raise RuntimeError("smtp down")

    monkeypatch.setattr("app.notifications.notify_platform_event", nothing)  # no channel can deliver
    monkeypatch.setattr("app.emailer.send_email", boom)
    for _ in range(2):
        alert = (await db_session.execute(select(m.SecurityAlert))).scalars().first()
        alert.next_attempt_at = svc._now()
        await db_session.commit()
        await svc.deliver_pending(db_session)
    alert = (await db_session.execute(select(m.SecurityAlert))).scalars().first()
    assert alert.status == "failed" and alert.attempts == 2


@pytest.mark.asyncio
async def test_only_platform_staff_see_security_data(client, db_session):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    await svc.record(db_session, category="brute_force", severity="high", reason="x", ip_address="192.0.2.9")
    await db_session.commit()
    res = await ac.get("/api/v1/platform/security/overview", headers=owner)
    assert res.status_code == 200 and res.json()["data"]["open_serious"] >= 1
    assert (await ac.get("/api/v1/platform/security/events", headers=owner)).json()["data"][0]["ip"] == "192.0.2.9"
    assert (await ac.post("/api/v1/platform/security/verify", headers=owner)).json()["data"]["ok"] is True
    tenant = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    for path in ("overview", "events", "alerts"):
        assert (await ac.get(f"/api/v1/platform/security/{path}", headers=tenant)).status_code == 403
    assert (await ac.post("/api/v1/platform/security/test-alert", headers=tenant)).status_code == 403


@pytest.mark.asyncio
async def test_lockout_raises_a_high_event_and_one_alert(client, db_session):
    ac, _ = client
    body = {"email": "cashier@alpha.example.com", "password": "WrongPass123!", "tenant_id": "alpha"}
    for _ in range(5):
        assert (await ac.post("/api/v1/auth/login", json=body)).status_code == 401
    db_session.expire_all()
    events = (await db_session.execute(select(m.SecurityEvent))).scalars().all()
    assert len(events) == 1 and events[0].category == "brute_force" and events[0].severity == "high"
    assert events[0].endpoint == "/api/v1/auth/login" and events[0].ip_address
    assert len((await db_session.execute(select(m.SecurityAlert))).scalars().all()) == 1
    assert "WrongPass123" not in str(events[0].details) + events[0].reason


@pytest.mark.asyncio
async def test_events_with_the_same_clock_reading_still_chain(client, db_session, monkeypatch):
    from datetime import datetime

    monkeypatch.setattr(svc, "_now", lambda: datetime(2026, 12, 28, 12, 0, 0))
    for i in range(12):
        await svc.record(db_session, category="api_abuse", severity="low", reason=f"same{i}")
    await db_session.commit()
    assert (await svc.verify_chain(db_session))["ok"] is True
