"""WhatsApp and SMS alert channels, owner-set recipients and levels."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app import security_events as svc
from tests.conftest import auth_headers, platform_owner_headers, stepped_up


async def _owner(ac, seed):
    return await stepped_up(ac, seed, await platform_owner_headers(ac, seed))


def _setup(monkeypatch):
    sent = {"wa": [], "sms": []}

    async def wa(pid, token, to, content, **kw):
        sent["wa"].append((to, content))
        return "wamid"

    async def sms(*, to, body, **kw):
        from app.sms import SmsResult

        sent["sms"].append((to, body))
        return SmsResult(sent=True, mode="twilio", recipients=[to])

    async def mail(**kw):
        return None

    monkeypatch.setattr("app.house_whatsapp.send_message", wa)
    monkeypatch.setattr("app.sms.send_sms", sms)
    monkeypatch.setattr("app.emailer.send_email", mail)
    monkeypatch.setattr("app.security_events.settings.SECURITY_WHATSAPP_PHONE_NUMBER_ID", "123")
    monkeypatch.setattr("app.security_events.settings.SECURITY_WHATSAPP_TOKEN", "tok")
    return sent


@pytest.mark.asyncio
async def test_owner_sets_channels_and_only_with_fresh_confirmation(client):
    ac, seed = client
    plain = await platform_owner_headers(ac, seed)
    body = {"email_enabled": True, "whatsapp": {"enabled": True, "min_severity": "high", "to": ["+233 24 123 4567"]},
            "sms": {"enabled": True, "min_severity": "critical", "to": ["+233241234567"]}}
    assert (await ac.put("/api/v1/platform/security/settings", headers=plain, json=body)).status_code == 403
    owner = await _owner(ac, seed)
    r = await ac.put("/api/v1/platform/security/settings", headers=owner, json=body)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["whatsapp"]["to"] == ["+233241234567"] and data["sms"]["min_severity"] == "critical"
    bad = {**body, "sms": {"enabled": True, "min_severity": "critical", "to": ["12345"]}}
    assert (await ac.put("/api/v1/platform/security/settings", headers=owner, json=bad)).status_code == 422
    tenant = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/platform/security/settings", headers=tenant)).status_code == 403
    assert "tok" not in r.text  # secrets are never returned


@pytest.mark.asyncio
async def test_levels_decide_which_channel_gets_the_alert(client, db_session, monkeypatch):
    ac, seed = client
    sent = _setup(monkeypatch)
    await svc.save_settings(db_session, {"email": {"enabled": True},
        "whatsapp": {"enabled": True, "min_severity": "high", "to": ["+233241234567"]},
        "sms": {"enabled": True, "min_severity": "critical", "to": ["+233241234568"]}}, by=None)
    await db_session.commit()
    await platform_owner_headers(ac, seed)
    await svc.record(db_session, category="brute_force", severity="high", reason="spray", ip_address="192.0.2.1")
    await db_session.commit()
    await svc.deliver_pending(db_session)
    assert len(sent["wa"]) == 1 and sent["sms"] == []  # HIGH: WhatsApp yes, SMS no
    assert "brute" in sent["wa"][0][1]["text"]["body"].lower() and "192.0.2.1" in sent["wa"][0][1]["text"]["body"]
    await svc.record(db_session, category="honeypot", severity="critical", reason="decoy", ip_address="192.0.2.2")
    await db_session.commit()
    await svc.deliver_pending(db_session)
    assert len(sent["wa"]) == 2 and len(sent["sms"]) == 1  # CRITICAL: both


@pytest.mark.asyncio
async def test_failed_text_is_retried_without_resending_what_already_went(client, db_session, monkeypatch):
    ac, seed = client
    sent = _setup(monkeypatch)
    calls = {"n": 0}

    async def flaky(pid, token, to, content, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("graph down")
        sent["wa"].append((to, content))

    monkeypatch.setattr("app.house_whatsapp.send_message", flaky)
    await svc.save_settings(db_session, {"email": {"enabled": True},
        "whatsapp": {"enabled": True, "min_severity": "low", "to": ["+233241234567"]},
        "sms": {"enabled": False, "min_severity": "critical", "to": []}}, by=None)
    await db_session.commit()
    await platform_owner_headers(ac, seed)
    await svc.record(db_session, category="honeypot", severity="high", reason="decoy", ip_address="192.0.2.3")
    await db_session.commit()
    first = await svc.deliver_pending(db_session)
    alert = (await db_session.execute(select(m.SecurityAlert))).scalars().one()
    assert first["retry"] == 1 and alert.status == "pending" and "dashboard" in alert.sent_channels
    alert.next_attempt_at = svc._now()
    await db_session.commit()
    second = await svc.deliver_pending(db_session)
    await db_session.refresh(alert)
    assert second["sent"] == 1 and alert.status == "sent" and "whatsapp" in alert.sent_channels
    assert len(sent["wa"]) == 1


@pytest.mark.asyncio
async def test_unconfigured_whatsapp_is_reported_not_silently_dropped(client, db_session, monkeypatch):
    ac, seed = client
    _setup(monkeypatch)
    monkeypatch.setattr("app.security_events.settings.SECURITY_WHATSAPP_TOKEN", "")
    monkeypatch.setattr("app.security_events.settings.SECURITY_ALERT_MAX_ATTEMPTS", 1)
    await svc.save_settings(db_session, {"email": {"enabled": True},
        "whatsapp": {"enabled": True, "min_severity": "low", "to": ["+233241234567"]},
        "sms": {"enabled": False, "min_severity": "critical", "to": []}}, by=None)
    await db_session.commit()
    await platform_owner_headers(ac, seed)
    await svc.record(db_session, category="honeypot", severity="high", reason="decoy", ip_address="192.0.2.4")
    await db_session.commit()
    await svc.deliver_pending(db_session)
    alert = (await db_session.execute(select(m.SecurityAlert))).scalars().one()
    assert alert.status == "partial" and "not set up" in alert.last_error and "whatsapp" not in alert.sent_channels


@pytest.mark.asyncio
async def test_daily_summary_is_queued_once_a_day_even_when_quiet(client, db_session):
    first = await svc.daily_summary(db_session)
    assert first is not None and "DAILY SECURITY SUMMARY" in first.body and "intact" in first.body
    assert await svc.daily_summary(db_session) is None  # not twice on the same day


@pytest.mark.asyncio
async def test_export_needs_confirmation_and_blocks_spreadsheet_formulas(client, db_session):
    ac, seed = client
    await svc.record(db_session, category="api_abuse", severity="low", reason="=HYPERLINK(\"http://x\")", ip_address="192.0.2.9")
    await db_session.commit()
    plain = await platform_owner_headers(ac, seed)
    assert (await ac.get("/api/v1/platform/security/events/export", headers=plain)).status_code == 403
    owner = await _owner(ac, seed)
    r = await ac.get("/api/v1/platform/security/events/export", headers=owner)
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    assert "192.0.2.9" in r.text and '\n=HYPERLINK' not in r.text and ',=HYPERLINK' not in r.text
