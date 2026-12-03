"""Roles that buy stock can also record what they paid the supplier."""

from __future__ import annotations

import pytest

from app import models as m
from app.rbac import has_explicit_permission, permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers, set_tenant_industry

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("role", ["inventory_officer", "gym_manager"])
async def test_role_that_buys_can_record_the_supplier_payment(client, db_session, role):
    ac, seed = client
    if role == "gym_manager":
        await set_tenant_industry(db_session, seed["t1"], "gym")
    # Existing accounts carry a stored copy of the old role map, with no "credit" in it.
    stored = {k: v for k, v in permissions_for_role(role).items() if k != "credit"}
    db_session.add(
        m.User(
            tenant_id=seed["t1"].id, email="buys@alpha.example.com", full_name="Alpha Buyer",
            password_hash=hash_password("SecurePass123!"), role=role, email_verified=True, permissions=stored,
        )
    )
    supplier = m.Party(tenant_id=seed["t1"].id, name="Alpha Market", kind="supplier", credit_limit=0, balance=20)
    db_session.add(supplier)
    await db_session.commit()
    h = await auth_headers(ac, email="buys@alpha.example.com", tenant_slug="alpha")

    paid = await ac.post(
        f"/api/v1/suppliers/{supplier.id}/payments",
        headers=h,
        json={"supplier_id": supplier.id, "amount": 20, "payment_method": "cash"},
    )
    assert paid.status_code == 200, paid.text
    # Changing a customer's credit limit still needs approval rights these roles do not have.
    limit = await ac.patch(f"/api/v1/customers/{seed['party1'].id}/credit-limit", headers=h, json={"credit_limit": 999})
    assert limit.status_code == 403, limit.text


def test_roles_have_explicit_credit_read_and_write():
    for role in ("inventory_officer", "gym_manager"):
        assert has_explicit_permission(role, "credit", "read") and has_explicit_permission(role, "credit", "write")
        assert not has_explicit_permission(role, "credit", "approve")
