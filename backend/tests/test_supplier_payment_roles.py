"""Inventory officers buy stock, so they can also record what they paid the supplier."""

from __future__ import annotations

import pytest

from app import models as m
from app.rbac import has_explicit_permission, permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers

@pytest.mark.asyncio
async def test_inventory_officer_can_record_the_supplier_payment(client, db_session):
    ac, seed = client
    role = "inventory_officer"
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
    # Changing a customer's credit limit still needs approval rights this role does not have.
    limit = await ac.patch(f"/api/v1/customers/{seed['party1'].id}/credit-limit", headers=h, json={"credit_limit": 999})
    assert limit.status_code == 403, limit.text


def test_inventory_officer_has_explicit_credit_read_and_write_but_not_approve():
    assert has_explicit_permission("inventory_officer", "credit", "read")
    assert has_explicit_permission("inventory_officer", "credit", "write")
    assert not has_explicit_permission("inventory_officer", "credit", "approve")
