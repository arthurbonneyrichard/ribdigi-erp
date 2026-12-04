"""The Stores screen lists branches and departments: stores:read may see them, not change them."""

from __future__ import annotations

import pytest

from app import models as m
from app.rbac import permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers, set_tenant_industry

pytestmark = pytest.mark.asyncio


async def test_restaurant_manager_reads_branches_but_cannot_add_one(client, db_session):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    db_session.add(
        m.User(
            tenant_id=seed["t1"].id,
            email="rmgr@alpha.example.com",
            full_name="Restaurant Manager",
            password_hash=hash_password("SecurePass123!"),
            role="restaurant_manager",
            email_verified=True,
            permissions=permissions_for_role("restaurant_manager"),
            totp_enabled=False,
        )
    )
    await db_session.commit()
    manager = await auth_headers(ac, email="rmgr@alpha.example.com", tenant_slug="alpha")
    for path in ("/api/v1/branches", "/api/v1/departments"):
        res = await ac.get(path, headers=manager)
        assert res.status_code == 200, (path, res.text)
    refused = await ac.post("/api/v1/branches", headers=manager, json={"code": "NEW", "name": "New branch"})
    assert refused.status_code == 403, refused.text


async def test_roles_with_neither_permission_are_still_refused(client):
    ac, _ = client
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    for path in ("/api/v1/branches", "/api/v1/departments"):
        assert (await ac.get(path, headers=cashier)).status_code == 403
