"""Till offers: buy-and-get-free and bundles, priced by the server and refunded at what was paid."""

from __future__ import annotations

import pytest

from app import models as m
from app.retail_offers import work_out
from tests.conftest import auth_headers, set_tenant_industry

pytestmark = pytest.mark.asyncio

OFFERS = "/api/v1/pos/offers"


def _line(product, quantity, price, locked=False):
    return {"product_id": product, "quantity": quantity, "unit_price": price, "locked": locked}


def _buy(product="a", buy=2, free=1, name="3 for 2"):
    return {"id": name, "name": name, "type": "buy_get", "product_id": product, "buy": buy, "free": free}


def _bundle(items, price, name="Pair"):
    return {"id": name, "name": name, "type": "bundle", "price": price, "items": [{"product_id": p, "quantity": n} for p, n in items]}


async def test_the_arithmetic():
    assert work_out([_buy()], [_line("a", 2, 10)]) == {}
    assert work_out([_buy()], [_line("a", 3, 10)]) == {0: (10.0, "3 for 2")}
    assert work_out([_buy()], [_line("a", 7, 10)]) == {0: (20.0, "3 for 2")}
    # The cheaper units are the free ones when one product is on two lines at two prices.
    assert work_out([_buy()], [_line("a", 2, 10), _line("a", 1, 8)]) == {1: (8.0, "3 for 2")}
    # A hand discount keeps its line out, and part units (weighed goods) do not count.
    assert work_out([_buy()], [_line("a", 3, 10, locked=True)]) == {}
    assert work_out([_buy()], [_line("a", 3.5, 10)]) == {}
    pair = _bundle([("a", 1), ("b", 1)], 12)
    found = work_out([pair], [_line("a", 2, 10), _line("b", 2, 5)])
    assert round(sum(v[0] for v in found.values()), 2) == 6.0 and set(found) == {0, 1}
    thirds = work_out([_bundle([("a", 1), ("b", 1), ("c", 1)], 9)], [_line("a", 1, 3.33), _line("b", 1, 3.33), _line("c", 1, 3.35)])
    assert round(sum(v[0] for v in thirds.values()), 2) == 1.01
    # One line, one offer: the bigger saving wins.
    best = work_out([_buy(), _bundle([("a", 3)], 15, name="3 for 15")], [_line("a", 3, 10)])
    assert best == {0: (15.0, "3 for 15")}


async def _shop(ac, seed, db_session):
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    product = seed["p1"]
    product.stock_qty = 30
    product.selling_price = 10
    await db_session.commit()
    product_id = product.id
    saved = await ac.put(
        OFFERS, headers=h,
        json={"offers": [{"name": "Buy 2 get 1", "type": "buy_get", "product_id": product_id, "buy": 2, "free": 1}]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["offers"][0]["running"] is True
    current = (await ac.get("/api/v1/pos/sessions/current", headers=h)).json()["data"]
    if not current:
        opened = await ac.post("/api/v1/pos/sessions/open", headers=h, json={"opening_cash": 0})
        assert opened.status_code == 200, opened.text
    return h, product_id


async def test_quote_sale_and_return_agree(client, db_session):
    ac, seed = client
    h, product_id = await _shop(ac, seed, db_session)
    items = [{"product_id": product_id, "quantity": 3}]
    quote = await ac.post(f"{OFFERS}/quote", headers=h, json={"items": items})
    assert quote.status_code == 200, quote.text
    assert quote.json()["data"]["saved"] == 10

    # What the till would charge without the offer is refused, so nobody is overcharged silently.
    plain = await ac.post("/api/v1/pos/sales", headers=h, json={"items": items, "payments": [{"payment_method": "cash", "amount": 33}]})
    sale = await ac.post("/api/v1/pos/sales", headers=h, json={"items": items})
    assert sale.status_code == 200, sale.text
    data = sale.json()["data"]
    assert data["line_discounts"] == 10 and data["subtotal"] == 20, data
    assert plain.status_code == 400, plain.text

    back = await ac.get(f"/api/v1/pos/sales/{data['id']}/returnable", headers=h)
    assert back.status_code == 200, back.text
    line = back.json()["data"]["lines" if "lines" in back.json()["data"] else "items"][0]
    refund = next(v for k, v in line.items() if "refund" in k and isinstance(v, (int, float)))
    assert round(refund * 3, 1) == round(data["total"], 1), line
    trial = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert round(trial["total_debit"], 2) == round(trial["total_credit"], 2)


async def test_finished_offers_and_rules(client, db_session):
    ac, seed = client
    h, product_id = await _shop(ac, seed, db_session)
    base = {"name": "Old offer", "type": "buy_get", "product_id": product_id, "buy": 1, "free": 1}
    assert (await ac.put(OFFERS, headers=h, json={"offers": [{**base, "ends": "2020-01-01"}]})).status_code == 200
    quote = await ac.post(f"{OFFERS}/quote", headers=h, json={"items": [{"product_id": product_id, "quantity": 4}]})
    assert quote.json()["data"] == {"lines": [], "saved": 0}
    for bad in (
        {**base, "buy": None},
        {**base, "starts": "2026-02-01", "ends": "2026-01-01"},
        {"name": "Dear bundle", "type": "bundle", "price": 25, "items": [{"product_id": product_id, "quantity": 2}]},
        {"name": "Single", "type": "bundle", "price": 5, "items": [{"product_id": product_id, "quantity": 1}]},
    ):
        res = await ac.put(OFFERS, headers=h, json={"offers": [bad]})
        assert res.status_code == 422, (bad, res.text)
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(OFFERS, headers=cashier)).status_code == 200
    assert (await ac.put(OFFERS, headers=cashier, json={"offers": []})).status_code == 403
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(OFFERS, headers=h)).status_code == 403
