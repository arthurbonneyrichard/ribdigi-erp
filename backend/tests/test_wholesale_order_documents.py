"""Wholesale order documents: pick list, proforma, delivery note, dispatch details."""

from __future__ import annotations

import pytest

from app import models as m
from app.security import hash_password, permissions_for_role
from tests.conftest import auth_headers
from tests.test_sales_order_fulfillment import _confirmed_order, _super


@pytest.mark.asyncio
async def test_documents_follow_the_order_lifecycle(client, db_session, seeded):
    ac, seed = client
    admin = await _super(ac, seed)
    oid, _ = await _confirmed_order(ac, db_session, seed, admin, qty=2, code="WD1")
    base = f"/api/v1/sales/orders/{oid}"

    # Confirmed: proforma and pick list, but no delivery note yet.
    pf = await ac.get(f"{base}/proforma", headers=admin)
    assert pf.status_code == 200, pf.text
    assert "Proforma PF-" in pf.text and "Not a tax invoice" in pf.text
    assert (await ac.get(f"{base}/proforma?format=pdf", headers=admin)).headers["content-type"] == "application/pdf"
    pl = await ac.get(f"{base}/pick-list", headers=admin)
    assert pl.status_code == 200 and "Pick list" in pl.text
    assert (await ac.get(f"{base}/delivery-note", headers=admin)).status_code == 409
    assert (await ac.get(f"{base}/proforma?format=bogus", headers=admin)).status_code == 422

    # Dispatch details: validated, then printed on the delivery note.
    assert (await ac.patch(f"{base}/dispatch", headers=admin, json={"vehicle_number": "!!"})).status_code == 400
    assert (await ac.patch(f"{base}/dispatch", headers=admin, json={"driver_name": "http://x"})).status_code == 400
    assert (await ac.patch(f"{base}/dispatch", headers=admin, json={"nope": 1})).status_code == 422
    ok = await ac.patch(
        f"{base}/dispatch", headers=admin,
        json={"driver_name": "Kwame Asare", "vehicle_number": "gr 1234-24", "dispatch_notes": "Gate B, ask for stores"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["vehicle_number"] == "GR 1234-24"

    assert (await ac.post(f"{base}/process", headers=admin)).status_code == 200
    assert (await ac.get(f"{base}/delivery-note", headers=admin)).status_code == 409  # not shipped yet
    assert (await ac.post(f"{base}/ship", headers=admin)).status_code == 200

    dn = await ac.get(f"{base}/delivery-note", headers=admin)
    assert dn.status_code == 200, dn.text
    assert "Delivery note" in dn.text and "Kwame Asare" in dn.text and "GR 1234-24" in dn.text
    assert "Received in good order" in dn.text
    assert "unit_price" not in dn.text and "Unit" not in dn.text  # no prices on a delivery note
    assert (await ac.get(f"{base}/delivery-note?format=pdf", headers=admin)).status_code == 200
    # Shipped orders no longer pick.
    assert (await ac.get(f"{base}/pick-list", headers=admin)).status_code == 409
    assert (await ac.get(f"{base}/proforma", headers=admin)).status_code == 200

    assert (await ac.post(f"{base}/deliver", headers=admin)).status_code == 200
    assert (await ac.patch(f"{base}/dispatch", headers=admin, json={"driver_name": "Late"})).status_code == 409

    # Proof of delivery: needs a name, is written once, and shows on the delivery note.
    pod = f"{base}/proof-of-delivery"
    assert (await ac.post(pod, headers=admin, json={"received_by": "!!!"})).status_code == 400
    assert (await ac.post(pod, headers=admin, json={"nope": 1})).status_code == 422
    done = await ac.post(pod, headers=admin, json={"received_by": "Ama Boateng", "notes": "Two cartons damaged"})
    assert done.status_code == 200, done.text
    assert (await ac.post(pod, headers=admin, json={"received_by": "Someone Else"})).status_code == 409
    again = await ac.get(f"{base}/delivery-note", headers=admin)
    assert "Ama Boateng" in again.text and "Two cartons damaged" in again.text


@pytest.mark.asyncio
async def test_documents_are_tenant_scoped(client, db_session, seeded):
    ac, seed = client
    admin = await _super(ac, seed)
    oid, _ = await _confirmed_order(ac, db_session, seed, admin, qty=1, code="WD2")
    db_session.add(
        m.User(
            tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
            password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
            permissions=permissions_for_role("company_admin"), totp_enabled=False,
        )
    )
    await db_session.commit()
    other = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")
    for suffix in ("proforma", "pick-list", "delivery-note"):
        assert (await ac.get(f"/api/v1/sales/orders/{oid}/{suffix}", headers=other)).status_code == 404
    assert (await ac.patch(f"/api/v1/sales/orders/{oid}/dispatch", headers=other, json={"driver_name": "X Y"})).status_code == 404
    assert (await ac.get("/api/v1/sales/orders/not-a-uuid/proforma", headers=admin)).status_code == 422
