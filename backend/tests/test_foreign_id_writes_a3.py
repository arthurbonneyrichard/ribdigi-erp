"""Realistic write attempts by tenant Beta against tenant Alpha's real record ids.

The generic sweep sends empty bodies, which mostly die at validation. These requests
carry valid bodies, so only tenant scoping can stop them. None may succeed and
Alpha's data must be unchanged afterwards.
"""

from __future__ import annotations

import pyotp
import pytest

from app import models as m
from app.rbac import permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers


async def _alpha(ac, seed):
    code = pyotp.TOTP(seed["super_totp_secret"]).now()
    return await auth_headers(ac, email="super@alpha.example.com", tenant_slug="alpha", totp_code=code)


@pytest.mark.asyncio
async def test_valid_body_writes_on_foreign_ids_are_refused(client, db_session):
    ac, seed = client
    db_session.add(m.User(
        tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
        password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
        permissions=permissions_for_role("company_admin"), totp_enabled=False))
    await db_session.commit()
    alpha = await _alpha(ac, seed)
    beta = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")
    pid, cust_id = seed["p1"].id, seed["party1"].id
    stock_before = float(seed["p1"].stock_qty)

    await ac.get("/api/v1/accounting/accounts", headers=alpha)
    acct = (await ac.get("/api/v1/accounting/accounts", headers=alpha)).json()["data"][0]["id"]
    sup = (await ac.post("/api/v1/suppliers", headers=alpha, json={"name": "Alpha Sup"})).json()["data"]["id"]
    inv = (await ac.post("/api/v1/sales/invoices", headers=alpha, json={
        "customer_id": cust_id, "items": [{"product_id": pid, "quantity": 1, "unit_price": 5}]})).json()["data"]["id"]
    exp = (await ac.post("/api/v1/expenses", headers=alpha, json={
        "category": "Utilities", "description": "Alpha bill", "amount": 9, "payment_method": "cash"})).json()["data"]["id"]
    po = (await ac.post("/api/v1/purchasing/orders", headers=alpha, json={
        "supplier_id": sup, "items": [{"product_id": pid, "quantity": 2, "unit_price": 1}]})).json()["data"]
    wh = (await ac.post("/api/v1/warehouses", headers=alpha, json={"name": "Alpha WH", "code": "AWH"})).json()["data"]["id"]

    attacks = [
        ("PATCH", f"/api/v1/products/{pid}", {"name": "Hacked product"}),
        ("PATCH", f"/api/v1/customers/{cust_id}", {"name": "Hacked customer"}),
        ("PATCH", f"/api/v1/warehouses/{wh}", {"name": "Hacked warehouse"}),
        ("POST", "/api/v1/sales/invoices", {"customer_id": cust_id, "items": [{"product_id": pid, "quantity": 1, "unit_price": 1}]}),
        ("POST", f"/api/v1/sales/invoices/{inv}/post", None),
        ("POST", f"/api/v1/sales/invoices/{inv}/cancel", {"reason": "Cancelled by attacker"}),
        ("POST", "/api/v1/sales/payments", {"customer_id": cust_id, "amount": 1, "payment_method": "cash"}),
        ("POST", f"/api/v1/inventory/adjust/{pid}", {"quantity": -5, "reason": "damage"}),
        ("POST", "/api/v1/inventory/stock-in", {"product_id": pid, "quantity": 99}),
        ("POST", "/api/v1/inventory/stock-out", {"product_id": pid, "quantity": 1, "reference_type": "damage"}),
        ("POST", f"/api/v1/expenses/{exp}/approve", {}),
        ("POST", f"/api/v1/expenses/{exp}/reject", {"reason": "Rejected by attacker"}),
        ("POST", "/api/v1/purchasing/orders", {"supplier_id": sup, "items": [{"product_id": pid, "quantity": 1, "unit_price": 1}]}),
        ("POST", f"/api/v1/purchasing/orders/{po['id']}/issue", None),
        ("POST", f"/api/v1/purchasing/orders/{po['id']}/cancel", {"reason": "Cancelled by attacker"}),
        ("POST", "/api/v1/purchasing/grn", {"purchase_order_id": po["id"], "items": [
            {"po_item_id": po["items"][0]["id"], "received_qty": 1, "accepted_qty": 1}]}),
        ("POST", f"/api/v1/suppliers/{sup}/payments", {"supplier_id": sup, "amount": 1, "payment_method": "cash"}),
        ("POST", "/api/v1/accounting/journal-entries", {"description": "Foreign account entry", "lines": [
            {"account_id": acct, "debit": 5, "credit": 0}, {"account_id": acct, "debit": 0, "credit": 5}]}),
    ]
    succeeded = []
    for method, url, body in attacks:
        r = await ac.request(method, url, headers=beta, json=body) if body is not None else await ac.request(method, url, headers=beta)
        assert r.status_code < 500, (method, url, r.status_code, r.text[:150])
        if r.status_code < 300:
            succeeded.append((method, url, r.status_code))
    assert not succeeded, succeeded

    # Alpha's data is untouched
    p = (await ac.get(f"/api/v1/products/{pid}", headers=alpha)).json()["data"]
    assert p["name"] == "Alpha Widget"
    assert float(p["stock_qty"]) == stock_before
    c = (await ac.get(f"/api/v1/customers/{cust_id}", headers=alpha)).json()["data"]
    assert c["name"] == "Alpha Customer"
    assert (await ac.get(f"/api/v1/sales/invoices/{inv}", headers=alpha)).json()["data"]["status"] == "draft"
    e = (await ac.get(f"/api/v1/expenses/{exp}", headers=alpha)).json()["data"]
    assert e["status"] in {"pending", "approved"} and e["status"] != "rejected"
    assert (await ac.get(f"/api/v1/purchasing/orders/{po['id']}", headers=alpha)).json()["data"]["status"] == "draft"
    # and Beta gained nothing
    beta_inv = await ac.get("/api/v1/sales/invoices", headers=beta)
    assert all(i["id"] != inv for i in beta_inv.json()["data"])
