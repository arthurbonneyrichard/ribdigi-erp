"""Fresh authentication for critical security actions, session containment, new-device notes."""

from __future__ import annotations

import pyotp
import pytest
from sqlalchemy import select

from app import models as m
from tests.conftest import auth_headers, platform_owner_headers, stepped_up

BLOCK = {"ip": "203.0.113.77", "reason": "Scanner seen in logs", "hours": 1}


@pytest.mark.asyncio
async def test_critical_actions_need_a_fresh_confirmation(client):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    r = await ac.post("/api/v1/platform/security/blocks", headers=owner, json=BLOCK)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "STEP_UP_REQUIRED"
    assert (await ac.post("/api/v1/platform/security/test-alert", headers=owner)).status_code == 403
    ok = await stepped_up(ac, seed, owner)
    assert (await ac.post("/api/v1/platform/security/blocks", headers=ok, json=BLOCK)).status_code == 200


@pytest.mark.asyncio
async def test_step_up_needs_password_and_authenticator_and_is_not_a_guessing_door(client, db_session):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    code = pyotp.TOTP(seed["super_totp_secret"]).now()
    assert (await ac.post("/api/v1/auth/step-up", headers=owner, json={"password": "Wrong123!x", "code": code})).status_code == 401
    assert (await ac.post("/api/v1/auth/step-up", headers=owner, json={"password": "SecurePass123!"})).status_code == 401
    assert (await ac.post("/api/v1/auth/step-up", headers=owner, json={"password": "SecurePass123!", "code": "000000"})).status_code == 401
    # Wrong answers count toward the normal lockout.
    for _ in range(3):
        await ac.post("/api/v1/auth/step-up", headers=owner, json={"password": "Nope123!xx", "code": code})
    db_session.expire_all()
    user = (await db_session.execute(select(m.User).where(m.User.email == "super@alpha.example.com"))).scalars().one()
    assert user.locked_until is not None


@pytest.mark.asyncio
async def test_step_up_token_is_bound_to_the_session_and_person(client):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    token = (await stepped_up(ac, seed, owner))["X-Step-Up"]
    other = await platform_owner_headers(ac, seed)  # a different session of the same person
    res = await ac.post("/api/v1/platform/security/blocks", headers={**other, "X-Step-Up": token}, json=BLOCK)
    assert res.status_code == 403
    res = await ac.post("/api/v1/platform/security/blocks", headers={**owner, "X-Step-Up": "garbage"}, json=BLOCK)
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_tenant_admin_cannot_use_security_actions_even_with_step_up(client):
    ac, seed = client
    tenant = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    r = await ac.post("/api/v1/auth/step-up", headers=tenant, json={"password": "SecurePass123!"})
    assert r.status_code == 200
    h = {**tenant, "X-Step-Up": r.json()["data"]["step_up_token"]}
    assert (await ac.post("/api/v1/platform/security/blocks", headers=h, json=BLOCK)).status_code == 403
    assert (await ac.post("/api/v1/platform/security/users/x/suspend", headers=h)).status_code == 403


@pytest.mark.asyncio
async def test_suspend_compromised_account_ends_its_sessions(client, db_session):
    ac, seed = client
    victim = await auth_headers(ac, email="mgr@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/products", headers=victim)).status_code == 200
    owner = await stepped_up(ac, seed, await platform_owner_headers(ac, seed))
    uid = (await db_session.execute(select(m.User.id).where(m.User.email == "mgr@alpha.example.com"))).scalar()
    r = await ac.post(f"/api/v1/platform/security/users/{uid}/suspend", headers=owner)
    assert r.status_code == 200 and r.json()["data"]["revoked"] >= 1
    assert (await ac.get("/api/v1/products", headers=victim)).status_code == 401
    db_session.expire_all()
    ev = (await db_session.execute(select(m.SecurityEvent).where(m.SecurityEvent.category == "account_suspended"))).scalars().one()
    assert ev.severity == "high" and ev.user_id == uid


@pytest.mark.asyncio
async def test_revoke_all_signs_out_this_device_too_and_new_device_is_noted(client, db_session):
    ac, _ = client
    body = {"email": "mgr@alpha.example.com", "password": "SecurePass123!", "tenant_id": "alpha"}
    first = await ac.post("/api/v1/auth/login", json=body, headers={"User-Agent": "Chrome/Laptop"})
    second = await ac.post("/api/v1/auth/login", json=body, headers={"User-Agent": "Firefox/Phone"})
    repeat = await ac.post("/api/v1/auth/login", json=body, headers={"User-Agent": "Chrome/Laptop"})
    assert all(r.status_code == 200 for r in (first, second, repeat))
    db_session.expire_all()
    notes = (await db_session.execute(select(m.SecurityEvent).where(m.SecurityEvent.category == "new_device"))).scalars().all()
    assert len(notes) == 1 and notes[0].user_agent == "Firefox/Phone"  # only the unfamiliar browser
    h = {"Authorization": f"Bearer {second.json()['data']['access_token']}"}
    assert (await ac.post("/api/v1/auth/sessions/revoke-all", headers=h)).status_code == 200
    for r in (first, second, repeat):
        assert (await ac.get("/api/v1/products", headers={"Authorization": f"Bearer {r.json()['data']['access_token']}"})).status_code == 401
