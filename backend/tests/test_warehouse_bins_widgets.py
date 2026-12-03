"""Warehouse bins (location layer) and personal dashboard widgets."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app.security import hash_password, permissions_for_role
from tests.conftest import auth_headers

B = "/api/v1/inventory/bins"


async def _setup(ac, seed, db_session, qty=10):
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    wh = (await ac.post("/api/v1/warehouses", headers=h, json={"code": "MAIN", "name": "Main warehouse"}))
    assert wh.status_code == 200, wh.text
    wid = wh.json()["data"]["id"]
    pid = seed["p1"].id
    db_session.add(m.WarehouseStock(tenant_id=seed["t1"].id, warehouse_id=wid, product_id=pid, quantity=qty))
    await db_session.commit()
    return h, wid, pid


@pytest.mark.asyncio
async def test_bin_crud_and_validation(client, db_session):
    ac, seed = client
    h, wid, _ = await _setup(ac, seed, db_session)
    ok = await ac.post(B, headers=h, json={"warehouse_id": wid, "code": "a-01", "name": "Aisle A shelf 1"})
    assert ok.status_code == 200 and ok.json()["data"]["code"] == "A-01"
    assert (await ac.post(B, headers=h, json={"warehouse_id": wid, "code": "A-01"})).status_code == 409
    assert (await ac.post(B, headers=h, json={"warehouse_id": wid, "code": "a b"})).status_code == 422
    assert (await ac.post(B, headers=h, json={"warehouse_id": "junk", "code": "X"})).status_code == 422
    assert (await ac.post(B, headers=h, json={"warehouse_id": "00000000-0000-4000-8000-000000000000", "code": "X"})).status_code == 404
    assert (await ac.post(B, headers=h, json={"warehouse_id": wid, "code": "X", "extra": 1})).status_code == 422
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.post(B, headers=cashier, json={"warehouse_id": wid, "code": "Z"})).status_code == 403


@pytest.mark.asyncio
async def test_put_away_move_take_out_and_reconcile(client, db_session):
    ac, seed = client
    h, wid, pid = await _setup(ac, seed, db_session, qty=10)
    a = (await ac.post(B, headers=h, json={"warehouse_id": wid, "code": "A1"})).json()["data"]["id"]
    b = (await ac.post(B, headers=h, json={"warehouse_id": wid, "code": "B1"})).json()["data"]["id"]

    assert (await ac.post(f"{B}/put-away", headers=h, json={"bin_id": a, "product_id": pid, "quantity": 6})).status_code == 200
    over = await ac.post(f"{B}/put-away", headers=h, json={"bin_id": b, "product_id": pid, "quantity": 5})
    assert over.status_code == 409 and over.json()["detail"]["unlocated"] == 4          # only 4 left to locate
    assert (await ac.post(f"{B}/put-away", headers=h, json={"bin_id": b, "product_id": pid, "quantity": 0})).status_code == 422
    assert (await ac.post(f"{B}/put-away", headers=h, json={"bin_id": b, "product_id": pid, "quantity": 4})).status_code == 200

    un = (await ac.get(f"{B}/unlocated?warehouse_id={wid}", headers=h)).json()["data"]["items"]
    assert un == []                                                                         # fully located

    mv = await ac.post(f"{B}/move", headers=h, json={"from_bin_id": a, "to_bin_id": b, "product_id": pid, "quantity": 2})
    assert mv.status_code == 200 and mv.json()["data"] == {"from_quantity": 4, "to_quantity": 6}
    assert (await ac.post(f"{B}/move", headers=h, json={"from_bin_id": a, "to_bin_id": b, "product_id": pid, "quantity": 9})).status_code == 409
    assert (await ac.post(f"{B}/move", headers=h, json={"from_bin_id": a, "to_bin_id": a, "product_id": pid, "quantity": 1})).status_code == 422

    sug = (await ac.get(f"{B}/pick-suggestion?warehouse_id={wid}&product_id={pid}&quantity=5", headers=h)).json()["data"]
    assert [p["bin_code"] for p in sug["picks"]] == ["A1", "B1"] and sug["picks"][0]["take"] == 4 and sug["picks"][1]["take"] == 1 and sug["short"] == 0
    assert (await ac.get(f"{B}/pick-suggestion?warehouse_id={wid}&product_id={pid}&quantity=50", headers=h)).json()["data"]["short"] == 40

    assert (await ac.post(f"{B}/take-out", headers=h, json={"bin_id": a, "product_id": pid, "quantity": 1, "reason": "picked"})).status_code == 200
    assert (await ac.post(f"{B}/take-out", headers=h, json={"bin_id": a, "product_id": pid, "quantity": 1, "reason": "whim"})).status_code == 422
    un = (await ac.get(f"{B}/unlocated?warehouse_id={wid}", headers=h)).json()["data"]["items"]
    assert un[0]["difference"] == 1 and un[0]["located"] == 9                               # 1 left the bin, still on hand

    # Warehouse stock was never changed by any of this.
    ws = (await db_session.execute(select(m.WarehouseStock.quantity).where(m.WarehouseStock.warehouse_id == wid))).scalar_one()
    assert float(ws) == 10

    # A bin holding stock cannot be switched off; an emptied one can, and then refuses put-away.
    assert (await ac.patch(f"{B}/{a}", headers=h, json={"is_active": False})).status_code == 409
    await ac.post(f"{B}/take-out", headers=h, json={"bin_id": a, "product_id": pid, "quantity": 3, "reason": "moved_out"})
    assert (await ac.patch(f"{B}/{a}", headers=h, json={"is_active": False})).status_code == 200
    assert (await ac.post(f"{B}/put-away", headers=h, json={"bin_id": a, "product_id": pid, "quantity": 1})).status_code == 409
    items = (await ac.get(f"{B}/{b}/stock", headers=h)).json()["data"]["items"]
    assert items[0]["quantity"] == 6


@pytest.mark.asyncio
async def test_bins_are_company_scoped(client, db_session):
    ac, seed = client
    h, wid, pid = await _setup(ac, seed, db_session)
    a = (await ac.post(B, headers=h, json={"warehouse_id": wid, "code": "A1"})).json()["data"]["id"]
    db_session.add(m.User(tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
                          password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
                          permissions=permissions_for_role("company_admin"), totp_enabled=False))
    await db_session.commit()
    other = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")
    assert (await ac.get(B, headers=other)).json()["data"] == []
    assert (await ac.post(f"{B}/put-away", headers=other, json={"bin_id": a, "product_id": pid, "quantity": 1})).status_code == 404
    assert (await ac.patch(f"{B}/{a}", headers=other, json={"name": "mine"})).status_code == 404
    assert (await ac.get(f"{B}/{a}/stock", headers=other)).status_code == 404
    assert (await ac.get(f"{B}/unlocated?warehouse_id={wid}", headers=other)).status_code == 404
    assert (await ac.post(B, headers=other, json={"warehouse_id": wid, "code": "Z"})).status_code == 404


@pytest.mark.asyncio
async def test_dashboard_widgets_are_personal(client):
    ac, seed = client
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    d = (await ac.get("/api/v1/me/dashboard-widgets", headers=h)).json()["data"]
    assert d["widgets"] == [] and d["customised"] is False and "low_stock" in d["available"]
    assert (await ac.put("/api/v1/me/dashboard-widgets", headers=h, json={"widgets": ["low_stock", "sales_today"]})).status_code == 200
    assert (await ac.get("/api/v1/me/dashboard-widgets", headers=h)).json()["data"]["widgets"] == ["low_stock", "sales_today"]
    assert (await ac.put("/api/v1/me/dashboard-widgets", headers=h, json={"widgets": ["nope"]})).status_code == 422
    assert (await ac.put("/api/v1/me/dashboard-widgets", headers=h, json={"widgets": ["low_stock", "low_stock"]})).status_code == 422
    # Another person in the same company is unaffected.
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/me/dashboard-widgets", headers=cashier)).json()["data"]["customised"] is False
    assert (await ac.delete("/api/v1/me/dashboard-widgets", headers=h)).status_code == 200
    assert (await ac.get("/api/v1/me/dashboard-widgets", headers=h)).json()["data"]["customised"] is False
