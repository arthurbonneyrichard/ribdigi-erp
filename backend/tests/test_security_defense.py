"""Attack detection and automatic IP blocking."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app import security_defense as defense
from tests.conftest import auth_headers, platform_owner_headers, stepped_up

ATTACKS = [
    "/api/v1/products?q=1' OR '1'='1",
    "/api/v1/products?q=1 UNION SELECT password FROM users",
    "/api/v1/products?q=x;DROP TABLE users",
    "/api/v1/products?q=<script>alert(1)</script>",
    "/api/v1/files/../../etc/passwd",
    "/api/v1/products?f=%252e%252e%252fsecret",
    "/api/v1/products?x=;cat /etc/passwd",
]
HARMLESS = [
    "/api/v1/products?q=select",
    "/api/v1/products?q=O'Brien's shop",
    "/api/v1/products?q=union jack flag",
    "/api/v1/products?q=drop shipping",
    "/api/v1/products?q=Fish & chips",
    "/api/v1/customers?name=Dr. Id Cat",
    "/api/v1/products?q=1 or 2 items",
]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    defense.reset_cache()
    monkeypatch.setattr("app.security_defense.never_block", lambda ip: False)
    yield
    defense.reset_cache()


@pytest.mark.parametrize("url", ATTACKS)
def test_attacks_are_recognised(url):
    path, _, query = url.partition("?")
    assert defense.scan(path, query) is not None, url


@pytest.mark.parametrize("url", HARMLESS)
def test_ordinary_text_is_not_an_attack(url):
    path, _, query = url.partition("?")
    assert defense.scan(path, query) is None, url


@pytest.mark.asyncio
async def test_attack_is_refused_recorded_then_ip_is_blocked(client, db_session, monkeypatch):
    ac, _ = client
    monkeypatch.setattr("app.security_defense.settings.SECURITY_BLOCK_THRESHOLD", 3)
    for i in range(3):
        r = await ac.get(ATTACKS[0])
        assert r.status_code == 403 and r.json() == {"detail": "Forbidden"}
    db_session.expire_all()
    events = (await db_session.execute(select(m.SecurityEvent))).scalars().all()
    assert {e.category for e in events} >= {"sql_injection", "ip_blocked"}
    block = (await db_session.execute(select(m.IpBlock))).scalars().one()
    assert block.source == "auto" and block.expires_at is not None  # automatic blocks always expire
    # Now even a harmless request from that address is refused.
    assert (await ac.get("/api/v1/health")).status_code == 403


@pytest.mark.asyncio
async def test_single_odd_request_does_not_block(client, db_session):
    ac, _ = client
    assert (await ac.get(ATTACKS[3])).status_code == 403
    assert (await ac.get("/api/v1/health")).status_code == 200
    assert (await db_session.execute(select(m.IpBlock))).scalars().all() == []


@pytest.mark.asyncio
async def test_expired_block_lets_traffic_through_and_ladder_escalates(client, db_session, monkeypatch):
    ac, _ = client
    monkeypatch.setattr("app.security_defense.settings.SECURITY_BLOCK_THRESHOLD", 1)
    await ac.get(ATTACKS[0])
    first = (await db_session.execute(select(m.IpBlock))).scalars().one()
    hours1 = (first.expires_at - first.created_at).total_seconds() / 3600
    assert round(hours1) == 1
    from datetime import datetime, timedelta

    first.expires_at = datetime.utcnow() - timedelta(minutes=1)
    await db_session.commit()
    defense.reset_cache()
    assert (await ac.get("/api/v1/health")).status_code == 200  # expired by itself
    await ac.get(ATTACKS[1])
    blocks = (await db_session.execute(select(m.IpBlock).order_by(m.IpBlock.created_at))).scalars().all()
    assert len(blocks) == 2
    assert round((blocks[1].expires_at - blocks[1].created_at).total_seconds() / 3600) == 24


@pytest.mark.asyncio
async def test_loopback_and_allowlist_are_never_blocked(client, db_session, monkeypatch):
    ac, _ = client
    monkeypatch.undo()  # restore the real never_block
    monkeypatch.setattr("app.security_defense.settings.SECURITY_BLOCK_THRESHOLD", 1)
    monkeypatch.setattr("app.security_defense.settings.SECURITY_IP_ALLOWLIST", "10.0.0.0/8")
    assert defense.never_block("127.0.0.1") and defense.never_block("10.1.2.3")
    assert not defense.never_block("203.0.113.9")
    await ac.get(ATTACKS[0])
    assert (await db_session.execute(select(m.IpBlock))).scalars().all() == []


@pytest.mark.asyncio
async def test_owner_can_block_and_lift_and_tenants_cannot(client, db_session):
    ac, seed = client
    owner = await stepped_up(ac, seed, await platform_owner_headers(ac, seed))
    r = await ac.post("/api/v1/platform/security/blocks", headers=owner,
                      json={"ip": "203.0.113.50", "reason": "Scanner seen in logs", "hours": 2})
    assert r.status_code == 200, r.text
    bid = r.json()["data"]["id"]
    assert (await ac.get("/api/v1/platform/security/blocks", headers=owner)).json()["data"][0]["ip"] == "203.0.113.50"
    assert (await ac.post("/api/v1/platform/security/blocks", headers=owner,
                          json={"ip": "not-an-ip", "reason": "bad input"})).status_code == 422
    assert (await ac.post(f"/api/v1/platform/security/blocks/{bid}/lift", headers=owner)).json()["data"]["status"] == "lifted"
    assert (await ac.get("/api/v1/platform/security/blocks", headers=owner)).json()["data"] == []
    tenant = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/platform/security/blocks", headers=tenant)).status_code == 403
    assert (await ac.post("/api/v1/platform/security/blocks", headers=tenant,
                          json={"ip": "203.0.113.51", "reason": "should not work"})).status_code == 403


def test_private_network_addresses_are_never_blocked():
    import ipaddress

    from app import security_defense as d

    for ip in ("10.0.0.5", "172.18.0.4", "192.168.1.130", "169.254.1.1", "100.64.0.9", "fd00::1", "fe80::1"):
        assert d.is_internal(ipaddress.ip_address(ip)), ip
    for ip in ("203.0.113.7", "198.51.100.23", "8.8.8.8"):
        assert not d.is_internal(ipaddress.ip_address(ip)), ip
