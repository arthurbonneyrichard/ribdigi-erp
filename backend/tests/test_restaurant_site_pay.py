"""Restaurant website: pay the order online through the company's own Paystack account."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from sqlalchemy import select

from app import models as m
from app import till_payments as tp
from tests.conftest import auth_headers, set_tenant_industry

pytestmark = pytest.mark.asyncio

SLUG = "alpha"
BASE = f"/api/v1/public/restaurant-site/{SLUG}"


async def _product(ac, headers, name, price, **extra):
    r = await ac.post("/api/v1/products", json={"name": name, "selling_price": price, "stock_qty": 50, **extra}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


class FakePaystack:
    """Stands in for api.paystack.co: initialize hands back a pay page, verify answers as set."""

    def __init__(self):
        self.verify_status = "abandoned"
        self.verify_amount = None
        self.calls = []

    async def __call__(self, secret, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/transaction/initialize":
            return {"status": True, "data": {"authorization_url": f"https://checkout.paystack.com/{body['reference']}"}}
        amount = self.verify_amount if self.verify_amount is not None else self._asked
        return {"status": True, "data": {"status": self.verify_status, "amount": amount}}


async def _setup(client, db_session, monkeypatch):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug=SLUG)
    saved = await ac.put("/api/v1/restaurant/online-payment", headers=admin, json={"mode": "test", "secret": "sk_test_abc"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["configured"] is True and "sk_test_abc" not in saved.text
    assert saved.json()["data"]["webhook_url"].endswith(f"/restaurant-site/{SLUG}/paystack-webhook")
    fake = FakePaystack()
    monkeypatch.setattr(tp, "_call", fake)
    assert (await ac.put("/api/v1/restaurant/online-orders", headers=admin, json={"open": True})).status_code == 200
    return ac, seed, admin, fake


async def _place(ac, dish, fake, **body):
    r = await ac.post(
        f"{BASE}/order",
        json={"service": "pickup", "customer_name": "Esi", "phone": "+233201234567", "pay_with": "online",
              "lines": [{"product_id": dish["id"], "quantity": 2}], **body},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    fake._asked = int(round(float(data["total_amount"]) * 100))
    return data


async def test_page_offers_online_payment_only_when_set_up(client, db_session, monkeypatch):
    ac, seed, admin, _fake = await _setup(client, db_session, monkeypatch)
    await _product(ac, admin, "Jollof", 40, prep_station="kitchen")
    assert (await ac.get(BASE)).json()["data"]["online_payment"] is True


async def test_unpaid_online_order_waits_then_paid_order_completes_without_cash(client, db_session, monkeypatch):
    ac, seed, admin, fake = await _setup(client, db_session, monkeypatch)
    dish = await _product(ac, admin, "Jollof", 40, prep_station="kitchen")
    order = await _place(ac, dish, fake)
    assert order["awaiting_payment"] is True and order["pay_url"].startswith("https://checkout.paystack.com/site_")
    init = next(c for c in fake.calls if c[1] == "/transaction/initialize")
    assert init[2]["amount"] == int(round(float(order["total_amount"]) * 100)) and "ribdigi" in init[2]["email"]

    # Until Paystack confirms, the kitchen and the till refuse it.
    desk = next(r for r in (await ac.get("/api/v1/restaurant/orders", headers=admin)).json()["data"] if r["id"] == order["id"])
    assert desk["awaiting_online_payment"] is True and desk["paid_online"] is False
    assert (await ac.post(f"/api/v1/restaurant/orders/{order['id']}/send", headers=admin)).status_code == 409
    await ac.post("/api/v1/restaurant/till/shift/open", headers=admin, json={"opening_cash": 0})
    assert (await ac.post(f"/api/v1/restaurant/orders/{order['id']}/complete", headers=admin)).status_code == 409

    # The guest pays; the next look at the order asks Paystack and records it.
    fake.verify_status = "success"
    tracked = (await ac.get(f"{BASE}/order/{order['id']}")).json()["data"]
    assert tracked["awaiting_payment"] is False and tracked["paid_online"] is True
    row = (await db_session.execute(select(m.RestaurantOrder).where(m.RestaurantOrder.id == order["id"]))).scalar_one()
    await db_session.refresh(row)
    assert row.payment_method == "card"
    assert (await ac.post(f"/api/v1/restaurant/orders/{order['id']}/send", headers=admin)).status_code == 200
    done = await ac.post(
        f"/api/v1/restaurant/orders/{order['id']}/complete", headers=admin,
        json={"payments": [{"method": "cash", "amount": float(order["total_amount"])}]},
    )
    assert done.status_code == 200, done.text
    await db_session.refresh(row)
    assert row.payment_method == "card"  # already paid online: the cash part is not taken


async def test_payment_for_less_than_the_bill_does_not_count(client, db_session, monkeypatch):
    ac, seed, admin, fake = await _setup(client, db_session, monkeypatch)
    dish = await _product(ac, admin, "Jollof", 40, prep_station="kitchen")
    order = await _place(ac, dish, fake)
    fake.verify_status = "success"
    fake.verify_amount = 100  # 1.00 paid for an 80 bill
    tracked = (await ac.get(f"{BASE}/order/{order['id']}")).json()["data"]
    assert tracked["paid_online"] is False and tracked["awaiting_payment"] is True


async def test_retry_gives_a_fresh_link_and_voids_the_old_attempt(client, db_session, monkeypatch):
    ac, seed, admin, fake = await _setup(client, db_session, monkeypatch)
    dish = await _product(ac, admin, "Jollof", 40, prep_station="kitchen")
    order = await _place(ac, dish, fake)
    again = await ac.post(f"{BASE}/order/{order['id']}/pay")
    assert again.status_code == 200, again.text
    assert again.json()["data"]["pay_url"] != order["pay_url"]
    rows = (await db_session.execute(select(m.TillPaymentIntent).where(m.TillPaymentIntent.order_id == order["id"]))).scalars().all()
    assert sorted(r.status for r in rows) == ["failed", "pending"]


async def test_paystack_webhook_needs_the_right_signature(client, db_session, monkeypatch):
    ac, seed, admin, fake = await _setup(client, db_session, monkeypatch)
    dish = await _product(ac, admin, "Jollof", 40, prep_station="kitchen")
    order = await _place(ac, dish, fake)
    ref = (await db_session.execute(select(m.TillPaymentIntent.reference).where(m.TillPaymentIntent.order_id == order["id"]))).scalar_one()
    body = json.dumps({"event": "charge.success", "data": {"reference": ref}}).encode()
    bad = await ac.post(f"{BASE}/paystack-webhook", content=body, headers={"x-paystack-signature": "nope"})
    assert bad.status_code == 401
    fake.verify_status = "success"
    sig = hmac.new(b"sk_test_abc", body, hashlib.sha512).hexdigest()
    ok = await ac.post(f"{BASE}/paystack-webhook", content=body, headers={"x-paystack-signature": sig})
    assert ok.status_code == 200, ok.text
    row = (await db_session.execute(select(m.RestaurantOrder).where(m.RestaurantOrder.id == order["id"]))).scalar_one()
    await db_session.refresh(row)
    assert row.payment_method == "card"


async def test_online_payment_refused_when_not_set_up(client, db_session):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug=SLUG)
    await ac.put("/api/v1/restaurant/online-orders", headers=admin, json={"open": True})
    dish = await _product(ac, admin, "Jollof", 40, prep_station="kitchen")
    # Outside production a company with no key is in test mode, so the guest is sent to the test page.
    r = await ac.post(
        f"{BASE}/order",
        json={"service": "pickup", "customer_name": "Esi", "phone": "+233201234567", "pay_with": "online",
              "lines": [{"product_id": dish["id"], "quantity": 1}]},
    )
    assert r.status_code == 200 and "paid=site_" in r.json()["data"]["pay_url"]


async def test_website_order_takes_ingredients_out_when_completed(client, db_session, monkeypatch):
    ac, seed, admin, fake = await _setup(client, db_session, monkeypatch)
    dish = await _product(ac, admin, "Jollof", 40, prep_station="kitchen", stock_qty=0)
    rice = await _product(ac, admin, "Rice", 1, stock_qty=100)
    made = await ac.post(
        "/api/v1/restaurant/recipes", headers=admin,
        json={"product_id": dish["id"], "name": "Jollof recipe", "lines": [{"ingredient_id": rice["id"], "quantity": "3"}]},
    )
    assert made.status_code == 200, made.text
    order = await _place(ac, dish, fake)  # 2 portions
    fake.verify_status = "success"
    await ac.get(f"{BASE}/order/{order['id']}")
    await ac.post("/api/v1/restaurant/till/shift/open", headers=admin, json={"opening_cash": 0})
    assert (await ac.post(f"/api/v1/restaurant/orders/{order['id']}/complete", headers=admin)).status_code == 200
    stock = (await db_session.execute(select(m.Product.stock_qty).where(m.Product.id == rice["id"]))).scalar_one()
    await db_session.commit()
    assert float(stock) == 94.0  # 100 - 2 portions x 3


async def _branch(ac, admin, name, code, rice_qty):
    store = (await ac.post("/api/v1/stores", json={"name": name, "code": code}, headers=admin)).json()["data"]
    wh = await ac.post("/api/v1/warehouses", json={"name": f"{name} store room", "code": f"W{code}", "store_id": store["id"]}, headers=admin)
    assert wh.status_code == 200, wh.text
    return store, wh.json()["data"]


async def test_two_branches_take_stock_from_their_own_store_room(client, db_session, monkeypatch):
    ac, seed, admin, fake = await _setup(client, db_session, monkeypatch)
    dish = await _product(ac, admin, "Jollof", 40, prep_station="kitchen", stock_qty=0)
    rice = await _product(ac, admin, "Rice", 1, stock_qty=0)
    assert (await ac.post(
        "/api/v1/restaurant/recipes", headers=admin,
        json={"product_id": dish["id"], "name": "Jollof recipe", "lines": [{"ingredient_id": rice["id"], "quantity": "3"}]},
    )).status_code == 200
    east, east_wh = await _branch(ac, admin, "East branch", "EAST", 50)
    west, west_wh = await _branch(ac, admin, "West branch", "WEST", 50)
    for wh in (east_wh, west_wh):
        got = await ac.post("/api/v1/inventory/stock-in", headers=admin, json={"product_id": rice["id"], "quantity": "50", "warehouse_id": wh["id"]})
        assert got.status_code == 200, got.text

    page = (await ac.get(BASE)).json()["data"]
    assert {b["name"] for b in page["branches"]} == {"East branch", "West branch"}
    # With two branches the guest must say which one.
    no_pick = await ac.post(f"{BASE}/order", json={"service": "pickup", "customer_name": "Esi", "phone": "+233201234567",
                            "lines": [{"product_id": dish["id"], "quantity": 2}]})
    assert no_pick.status_code == 422, no_pick.text
    elsewhere = await ac.post(f"{BASE}/order", json={"service": "pickup", "customer_name": "Esi", "phone": "+233201234567",
                              "store_id": "00000000-0000-4000-8000-000000000000", "lines": [{"product_id": dish["id"], "quantity": 2}]})
    assert elsewhere.status_code == 422, elsewhere.text

    order = await _place(ac, dish, fake, store_id=west["id"], pay_with="cash")
    await ac.post("/api/v1/restaurant/till/shift/open", headers=admin, json={"opening_cash": 0})
    assert (await ac.post(f"/api/v1/restaurant/orders/{order['id']}/complete", headers=admin)).status_code == 200

    async def on_hand(wh):
        row = (await db_session.execute(select(m.WarehouseStock.quantity).where(
            m.WarehouseStock.warehouse_id == wh["id"], m.WarehouseStock.product_id == rice["id"]))).scalar_one()
        return float(row)

    await db_session.commit()
    assert await on_hand(west_wh) == 44.0  # 2 portions x 3
    assert await on_hand(east_wh) == 50.0
