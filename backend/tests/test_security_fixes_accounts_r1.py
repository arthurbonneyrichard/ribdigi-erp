"""Account takeover, rate-limit bypass, outbound targets and spreadsheet formulas (25 Nov audit)."""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from starlette.requests import Request

from app import models as m
from app import report_export, sms, emailer
from app.config import settings
from app.middleware import RateLimitMiddleware
from app.outbound import assert_company_smtp_target, lan_device_address
from app.rbac import permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers

PW = "SecurePass123!"


async def _user(db, tenant, email, role, permissions=None):
    user = m.User(
        tenant_id=tenant.id,
        email=email,
        full_name=email.split("@")[0],
        password_hash=hash_password(PW),
        role=role,
        permissions=permissions or permissions_for_role(role),
        email_verified=True,
    )
    db.add(user)
    await db.commit()
    return user


@pytest.mark.asyncio
async def test_platform_admin_cannot_touch_the_owner(client, db_session):
    ac, seed = client
    tenant = seed["t1"]
    owner = await _user(db_session, tenant, "owner@alpha.example.com", "platform_owner")
    await _user(db_session, tenant, "padmin@alpha.example.com", "platform_admin")
    h = await auth_headers(ac, email="padmin@alpha.example.com", tenant_slug="alpha")
    base = f"/api/v1/users/{owner.id}"
    attempts = [
        await ac.patch(base, headers=h, json={"password": "Attacker1!Attacker"}),
        await ac.patch(base, headers=h, json={"role": "cashier"}),
        await ac.delete(base, headers=h),
        await ac.delete(f"{base}/account", headers=h),
        await ac.patch(f"/api/v1/platform/staff/{owner.id}", headers=h, json={"is_active": False}),
        await ac.patch(f"/api/v1/platform/staff/{owner.id}", headers=h, json={"full_name": "Changed"}),
        await ac.post("/api/v1/platform/staff/grant", headers=h, json={"user_id": owner.id, "role": "platform_support"}),
    ]
    assert [r.status_code for r in attempts[:3]] == [403, 403, 403], [r.text for r in attempts[:3]]
    assert all(r.status_code in (400, 403) for r in attempts), [r.text for r in attempts]
    await db_session.refresh(owner)
    assert owner.role == "platform_owner" and owner.is_active


@pytest.mark.asyncio
async def test_delegated_user_manager_stays_inside_their_own_access(client, db_session):
    ac, seed = client
    tenant, admin = seed["t1"], seed["admin1"]
    await _user(
        db_session, tenant, "clerk@alpha.example.com", "people_clerk",
        permissions={"users": ["read", "write"], "_record_scope": ["all"]},
    )
    db_session.add(m.CustomRole(
        tenant_id=tenant.id, key="people_clerk", label="People clerk",
        permissions={"users": ["read", "write"]}, record_scope="all", is_active=True,
    ))
    await db_session.commit()
    h = await auth_headers(ac, email="clerk@alpha.example.com", tenant_slug="alpha")
    for body in ({"password": "Attacker1!Attacker"}, {"is_active": False}):
        r = await ac.patch(f"/api/v1/users/{admin.id}", headers=h, json=body)
        assert r.status_code == 403, r.text
    r = await ac.post("/api/v1/users", headers=h, json={
        "email": "mule@alpha.example.com", "full_name": "Mule", "password": PW, "role": "accountant"})
    assert r.status_code == 403, r.text
    # What they do hold, they may still hand out.
    r = await ac.post("/api/v1/users", headers=h, json={
        "email": "second@alpha.example.com", "full_name": "Second", "password": PW, "role": "people_clerk"})
    assert r.status_code == 200, r.text


def _request(headers: dict, path: str = "/api/v1/public/menu/x") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "POST", "path": path, "headers": raw})


def test_rate_limit_bucket_ignores_the_tenant_header():
    scope = RateLimitMiddleware(app=None)._tenant_scope
    assert scope(_request({"X-Tenant-ID": "a"})) == scope(_request({"X-Tenant-ID": "b"})) == "anon"
    # Signed-in routes keep a bucket per company, and letter case does not make a new one.
    upper = _request({"X-Tenant-ID": "TENANT-1"}, "/api/v1/products")
    lower = _request({"X-Tenant-ID": "tenant-1"}, "/api/v1/products")
    assert scope(upper) == scope(lower) == "tenant-1"


def test_production_refuses_private_printer_and_mail_targets(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "LAN_DEVICE_ALLOWLIST", "")
    for host in ("127.0.0.1", "172.18.0.5", "10.0.0.7"):
        with pytest.raises(OSError):
            lan_device_address(host, 9100)
        with pytest.raises(OSError):
            assert_company_smtp_target(host, 587)
    monkeypatch.setattr(settings, "LAN_DEVICE_ALLOWLIST", "192.168.1.0/24")
    assert lan_device_address("192.168.1.20", 9100) == "192.168.1.20"
    for port in (6379, 5432, 5672):
        with pytest.raises(OSError):
            lan_device_address("192.168.1.20", port)


def test_exports_keep_typed_text_from_running_as_a_formula():
    bad = "=cmd|' /C calc'!A0"
    assert report_export.to_csv([{"name": bad, "n": -5}]).splitlines()[1] == "'" + bad + ",-5"
    sheet = load_workbook(io.BytesIO(report_export.to_xlsx([{"name": bad}]))).active
    assert sheet["A2"].data_type == "s"


def test_production_keeps_no_message_bodies(monkeypatch):
    emailer.clear_dev_outbox()
    sms.clear_dev_outbox()
    monkeypatch.setattr(settings, "APP_ENV", "production")
    emailer._remember({"text_body": "reset link"})
    sms._remember({"body": "code"})
    assert emailer.get_dev_outbox() == [] and sms.get_dev_outbox() == []
    monkeypatch.setattr(settings, "APP_ENV", "test")
    for i in range(500):
        emailer._remember({"n": i})
    assert len(emailer.get_dev_outbox()) == 200
    emailer.clear_dev_outbox()


@pytest.mark.asyncio
async def test_wrong_current_passwords_lock_the_account(client, db_session):
    ac, seed = client
    admin = seed["admin1"]
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    for i in range(5):
        r = await ac.post("/api/v1/auth/change-password", headers=h,
                          json={"current_password": f"Wrong{i}!password", "new_password": "Another1!password"})
        assert r.status_code == 401, r.text
    await db_session.refresh(admin)
    assert admin.locked_until is not None
    r = await ac.post("/api/v1/auth/change-password", headers=h,
                      json={"current_password": PW, "new_password": "Another1!password"})
    assert r.status_code == 401, r.text


@pytest.mark.asyncio
async def test_link_tokens_are_not_logged(client, caplog):
    ac, _seed = client
    secret = "SecretMenuToken1234567890"
    with caplog.at_level("INFO", logger="ribdigi.request"):
        await ac.get(f"/api/v1/public/menu/{secret}")
    lines = [r.getMessage() for r in caplog.records if r.name == "ribdigi.request"]
    assert lines, "no request log line"
    assert all(secret not in line for line in lines)
    assert any("/public/menu/{token}" in line for line in lines)
