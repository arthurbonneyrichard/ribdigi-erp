"""Decoy endpoints: recorded, alerted, contained, isolated."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app import security_defense as defense
from app import security_honeypot as hp
from tests.conftest import auth_headers


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    defense.reset_cache()
    monkeypatch.setattr("app.security_defense.never_block", lambda ip: False)
    monkeypatch.setattr("app.security_honeypot.settings.SECURITY_HONEYPOT_DELAY_SECONDS", 0.0)
    yield
    defense.reset_cache()


def test_decoys_collide_with_no_real_route():
    from fastapi.routing import iter_route_contexts

    from app.main import app

    # app.routes lists included routers, not their routes, so walk them.
    real = {
        c.path
        for c in iter_route_contexts(app.routes)
        if getattr(c, "endpoint", None) is not None and c.endpoint.__module__ != hp.__name__
    }
    assert len(real) > 500
    for p in set(hp.DECOY_GET_PATHS) | set(hp.DECOY_POST_PATHS):
        assert f"/api/v1{p}" not in real, p


@pytest.mark.asyncio
async def test_decoy_hit_is_recorded_alerted_and_blocked(client, db_session):
    ac, _ = client
    r = await ac.get("/api/v1/admin/backup.sql")
    assert r.status_code == 404 and r.json() == {"detail": "Not found"}
    db_session.expire_all()
    ev = (await db_session.execute(select(m.SecurityEvent).where(m.SecurityEvent.category == "honeypot"))).scalars().one()
    assert ev.severity == "high" and ev.endpoint == "/api/v1/admin/backup.sql" and ev.ip_address
    assert len((await db_session.execute(select(m.SecurityAlert))).scalars().all()) >= 1
    block = (await db_session.execute(select(m.IpBlock))).scalars().one()
    assert block.expires_at is not None
    assert (await ac.get("/api/v1/health")).status_code == 403  # contained


@pytest.mark.asyncio
async def test_decoy_login_never_stores_the_password(client, db_session):
    ac, _ = client
    r = await ac.post("/api/v1/admin/login", json={"email": "admin@x.com", "password": "SuperSecret99!"})
    assert r.status_code == 401
    db_session.expire_all()
    events = (await db_session.execute(select(m.SecurityEvent))).scalars().all()
    assert events and all("SuperSecret99" not in str(e.details) + e.reason for e in events)


@pytest.mark.asyncio
async def test_real_traffic_is_untouched(client, db_session):
    ac, _ = client
    headers = await auth_headers(ac, email="mgr@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/products", headers=headers)).status_code == 200
    assert (await db_session.execute(select(m.IpBlock))).scalars().all() == []


@pytest.mark.asyncio
async def test_switch_off_disables_trap(client, db_session, monkeypatch):
    ac, _ = client
    monkeypatch.setattr("app.security_honeypot.settings.SECURITY_HONEYPOT_ENABLED", False)
    assert (await ac.get("/api/v1/.env")).status_code == 404
    assert (await db_session.execute(select(m.SecurityEvent))).scalars().all() == []
