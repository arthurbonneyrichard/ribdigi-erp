"""Pharmacy medicine master data, substitutes and the controlled-medicine register."""

from __future__ import annotations

import pytest

from tests.conftest import auth_headers, set_tenant_industry


async def _rx(ac, admin, product_id, prescriber):
    body = {"items": [{"product_id": product_id, "quantity": 2}]}
    if prescriber:
        body["prescriber_name"] = prescriber
    created = await ac.post("/api/v1/pharmacy/prescriptions", headers=admin, json=body)
    assert created.status_code == 200, created.text
    rx_id = created.json()["data"]["id"]
    for status in ("review", "approved"):
        r = await ac.patch(f"/api/v1/pharmacy/prescriptions/{rx_id}", headers=admin, json={"status": status})
        assert r.status_code == 200, r.text
    return rx_id


@pytest.mark.asyncio
async def test_profile_substitutes_and_controlled_register(client, db_session):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "pharmacy")
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    p1 = seed["p1"].id

    saved = await ac.put(
        f"/api/v1/pharmacy/medicines/{p1}",
        headers=admin,
        json={
            "generic_name": "Paracetamol",
            "brand_name": "Panadol",
            "active_ingredient": "Paracetamol",
            "dosage_form": "Tablet",
            "strength": "500mg",
            "storage_requirements": "Below 25C",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["control_class"] == "none"

    # Junk text is refused, unknown keys are refused.
    assert (await ac.put(f"/api/v1/pharmacy/medicines/{p1}", headers=admin, json={"strength": "!!!"})).status_code == 400
    assert (await ac.put(f"/api/v1/pharmacy/medicines/{p1}", headers=admin, json={"nope": 1})).status_code == 422
    assert (await ac.put(f"/api/v1/pharmacy/medicines/{p1}", headers=cashier, json={"strength": "1mg"})).status_code == 403

    # A second brand with the same ingredient/strength/form is offered as a substitute.
    other = await ac.post(
        "/api/v1/products",
        headers=admin,
        json={"name": "Generic Paracetamol 500", "sku": "PCM-500", "cost_price": 1, "selling_price": 2},
    )
    assert other.status_code == 200, other.text
    p_other = other.json()["data"]["id"]
    for pid, form in ((p_other, "tablet"),):
        r = await ac.put(
            f"/api/v1/pharmacy/medicines/{pid}",
            headers=admin,
            json={"active_ingredient": "paracetamol", "strength": "500MG", "dosage_form": form},
        )
        assert r.status_code == 200, r.text
    subs = await ac.get(f"/api/v1/pharmacy/medicines/{p1}/substitutes", headers=admin)
    assert subs.status_code == 200, subs.text
    data = subs.json()["data"]
    assert data["requires_pharmacist"] is True
    assert [i["product_id"] for i in data["items"]] == [p_other]

    # Controlled: forces Rx-only; dispensing needs a named prescriber and is registered.
    ctrl = await ac.put(f"/api/v1/pharmacy/medicines/{p1}", headers=admin, json={"control_class": "controlled"})
    assert ctrl.status_code == 200, ctrl.text
    prod = await ac.get(f"/api/v1/products/{p1}", headers=admin)
    assert prod.json()["data"]["rx_only"] is True

    no_doc = await _rx(ac, admin, p1, None)
    blocked = await ac.post(
        f"/api/v1/pharmacy/prescriptions/{no_doc}/dispense",
        headers=admin,
        json={"items": [{"product_id": p1, "quantity": 1}]},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "CONTROLLED_NEEDS_PRESCRIBER"

    ok_rx = await _rx(ac, admin, p1, "Dr Mensah")
    done = await ac.post(
        f"/api/v1/pharmacy/prescriptions/{ok_rx}/dispense",
        headers=admin,
        json={"items": [{"product_id": p1, "quantity": 1}]},
    )
    assert done.status_code == 200, done.text

    reg = await ac.get("/api/v1/pharmacy/controlled-register", headers=admin)
    assert reg.status_code == 200, reg.text
    body = reg.json()["data"]
    assert body["count"] == 1
    assert body["total_quantity"] == 1
    assert body["items"][0]["prescriber_name"] == "Dr Mensah"

    # Another tenant's product is invisible.
    assert (await ac.get(f"/api/v1/pharmacy/medicines/{seed['p2'].id}", headers=admin)).status_code == 404


@pytest.mark.asyncio
async def test_pharmacy_endpoints_refuse_other_industries(client, db_session):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "retail")
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    r = await ac.get(f"/api/v1/pharmacy/medicines/{seed['p1'].id}", headers=admin)
    assert r.status_code == 403
    assert (await ac.get("/api/v1/pharmacy/controlled-register", headers=admin)).status_code == 403


@pytest.mark.asyncio
async def test_refills_and_expiry_report(client, db_session):
    from datetime import datetime, timedelta

    from app import models as m

    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "pharmacy")
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    p1 = seed["p1"].id

    created = await ac.post(
        "/api/v1/pharmacy/prescriptions", headers=admin,
        json={"prescriber_name": "Dr Ofori", "refills_allowed": 1, "items": [{"product_id": p1, "quantity": 2}]},
    )
    assert created.status_code == 200, created.text
    rx = created.json()["data"]
    assert rx["refills_allowed"] == 1 and rx["refills_used"] == 0
    for status in ("review", "approved"):
        assert (await ac.patch(f"/api/v1/pharmacy/prescriptions/{rx['id']}", headers=admin, json={"status": status})).status_code == 200

    # Cannot refill before the first fill is complete.
    early = await ac.post(f"/api/v1/pharmacy/prescriptions/{rx['id']}/refill", headers=admin)
    assert early.status_code == 409 and early.json()["detail"]["code"] == "RX_NOT_FULLY_DISPENSED"

    fill = {"items": [{"product_id": p1, "quantity": 2}]}
    assert (await ac.post(f"/api/v1/pharmacy/prescriptions/{rx['id']}/dispense", headers=admin, json=fill)).status_code == 200
    opened = await ac.post(f"/api/v1/pharmacy/prescriptions/{rx['id']}/refill", headers=admin)
    assert opened.status_code == 200, opened.text
    data = opened.json()["data"]
    assert data["status"] == "approved" and data["refills_used"] == 1
    assert data["items"][0]["qty_dispensed"] == 0
    assert (await ac.post(f"/api/v1/pharmacy/prescriptions/{rx['id']}/dispense", headers=admin, json=fill)).status_code == 200
    none_left = await ac.post(f"/api/v1/pharmacy/prescriptions/{rx['id']}/refill", headers=admin)
    assert none_left.status_code == 409 and none_left.json()["detail"]["code"] == "NO_REFILLS_LEFT"

    # Controlled medicines are never refilled.
    await ac.put(f"/api/v1/pharmacy/medicines/{p1}", headers=admin, json={"control_class": "controlled"})
    c = await ac.post(
        "/api/v1/pharmacy/prescriptions", headers=admin,
        json={"prescriber_name": "Dr Ofori", "refills_allowed": 2, "items": [{"product_id": p1, "quantity": 1}]},
    )
    cid = c.json()["data"]["id"]
    for status in ("review", "approved"):
        await ac.patch(f"/api/v1/pharmacy/prescriptions/{cid}", headers=admin, json={"status": status})
    await ac.post(f"/api/v1/pharmacy/prescriptions/{cid}/dispense", headers=admin, json={"items": [{"product_id": p1, "quantity": 1}]})
    nr = await ac.post(f"/api/v1/pharmacy/prescriptions/{cid}/refill", headers=admin)
    assert nr.status_code == 409 and nr.json()["detail"]["code"] == "CONTROLLED_NO_REFILL"

    # Expiry report: one expired lot, one expiring, one far off (excluded), one empty (excluded).
    now = datetime.utcnow()
    for num, delta, qty in (("EXP-1", -5, 4), ("SOON-1", 20, 3), ("FAR-1", 400, 9), ("EMPTY-1", -2, 0)):
        db_session.add(m.ProductBatch(tenant_id=seed["t1"].id, product_id=p1, batch_number=num,
                                      expiry_date=now + timedelta(days=delta), quantity=qty))
    await db_session.commit()
    rep = await ac.get("/api/v1/pharmacy/expiry-report?days=90", headers=admin)
    assert rep.status_code == 200, rep.text
    body = rep.json()["data"]
    assert [i["batch_number"] for i in body["items"]] == ["EXP-1", "SOON-1"]
    assert body["expired_count"] == 1 and body["expiring_count"] == 1
    assert body["expired_cost"] == 4.0  # 4 units at cost 1
    assert (await ac.get("/api/v1/pharmacy/expiry-report?days=0", headers=admin)).status_code == 422
