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


# ---- fixes added after phase 5 ------------------------------------------------------------------
from app import password_breach  # noqa: E402
from app import security as sec  # noqa: E402


def test_new_passwords_are_argon2id_and_old_bcrypt_still_verify():
    import bcrypt

    new = sec.hash_password("Sup3r!Secret-pass")
    assert new.startswith("$argon2id$") and sec.verify_password("Sup3r!Secret-pass", new)
    assert not sec.verify_password("wrong", new) and not sec.password_needs_rehash(new)
    old = bcrypt.hashpw(b"Old!Passw0rd-x", bcrypt.gensalt(rounds=4)).decode()
    assert sec.verify_password("Old!Passw0rd-x", old) and not sec.verify_password("nope", old)
    assert sec.password_needs_rehash(old) and not sec.verify_password("x", "garbage")


@pytest.mark.asyncio
async def test_bcrypt_hash_is_upgraded_on_next_sign_in(client, db_session):
    import bcrypt

    ac, _ = client
    user = (await db_session.execute(select(m.User).where(m.User.email == "mgr@alpha.example.com"))).scalars().one()
    user.password_hash = bcrypt.hashpw(b"SecurePass123!", bcrypt.gensalt(rounds=4)).decode()
    await db_session.commit()
    r = await ac.post("/api/v1/auth/login", json={"email": "mgr@alpha.example.com", "password": "SecurePass123!", "tenant_id": "alpha"})
    assert r.status_code == 200
    db_session.expire_all()
    user = (await db_session.execute(select(m.User).where(m.User.email == "mgr@alpha.example.com"))).scalars().one()
    assert user.password_hash.startswith("$argon2id$")


def test_breached_password_check_sends_only_a_prefix_and_fails_open(monkeypatch):
    import hashlib

    monkeypatch.setattr("app.password_breach.settings.PASSWORD_BREACH_CHECK", "on")
    digest = hashlib.sha1(b"Password1!").hexdigest().upper()
    seen = []

    def fake_fetch(prefix):
        seen.append(prefix)
        return f"{digest[5:]}:42\r\n0000000000000000000000000000000000A:1"

    monkeypatch.setattr(password_breach, "_fetch", fake_fetch)
    with pytest.raises(Exception) as exc:
        sec.validate_password_strength("Password1!")
    assert "known data breaches" in str(exc.value.detail)
    assert seen == [digest[:5]] and len(seen[0]) == 5  # never the full hash
    monkeypatch.setattr(password_breach, "_fetch", lambda p: None)  # service down
    sec.validate_password_strength("Password1!")  # fails open
    monkeypatch.setattr("app.password_breach.settings.PASSWORD_BREACH_CHECK", "off")
    monkeypatch.setattr(password_breach, "_fetch", fake_fetch)
    sec.validate_password_strength("Password1!")


@pytest.mark.asyncio
async def test_passkey_only_person_confirms_with_an_emailed_code(client, db_session, monkeypatch):
    ac, _ = client
    mailed = []

    async def fake_send(**kw):
        mailed.append(kw)

    monkeypatch.setattr("app.emailer.send_email", fake_send)

    async def has_passkey(db, user_id):
        return True

    monkeypatch.setattr("app.webauthn_svc.user_has_webauthn", has_passkey)
    h = await auth_headers(ac, email="mgr@alpha.example.com", tenant_slug="alpha")
    pw = {"password": "SecurePass123!"}
    assert (await ac.post("/api/v1/auth/step-up", headers=h, json=pw)).status_code == 401  # password alone is not enough
    assert (await ac.post("/api/v1/auth/step-up/email-code", headers=h)).status_code == 200
    code = mailed[-1]["text_body"].split("code is ")[1][:6]
    assert (await ac.post("/api/v1/auth/step-up", headers=h, json={**pw, "code": "000000"})).status_code == 401
    ok = await ac.post("/api/v1/auth/step-up", headers=h, json={**pw, "code": code})
    assert ok.status_code == 200
    assert (await ac.post("/api/v1/auth/step-up", headers=h, json={**pw, "code": code})).status_code == 401  # one use


@pytest.mark.asyncio
async def test_new_browser_and_new_network_are_noted_and_emailed(client, db_session, monkeypatch):
    import asyncio

    ac, _ = client
    mailed = []

    async def fake_send(**kw):
        mailed.append(kw)

    monkeypatch.setattr("app.emailer.send_email", fake_send)
    body = {"email": "mgr@alpha.example.com", "password": "SecurePass123!", "tenant_id": "alpha"}
    await ac.post("/api/v1/auth/login", json=body, headers={"User-Agent": "A"})
    await ac.post("/api/v1/auth/login", json=body, headers={"User-Agent": "B"})
    await ac.post("/api/v1/auth/login", json=body, headers={"User-Agent": "A", "X-Forwarded-For": "198.51.100.4"})
    await asyncio.sleep(0.1)
    db_session.expire_all()
    cats = [e.category for e in (await db_session.execute(select(m.SecurityEvent).order_by(m.SecurityEvent.created_at))).scalars()]
    assert cats.count("new_device") == 1
    assert any("new sign-in" in x["subject"].lower() for x in mailed) and len(mailed) >= 1
    assert "password" not in str(mailed).lower().replace("change your password", "")
