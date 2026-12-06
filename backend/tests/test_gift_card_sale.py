"""Selling a retail gift card for money: owed to the holder, counted in the drawer, sold once."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select

from app import models as m
from app import entitlements
from tests.conftest import auth_headers, set_tenant_industry

pytestmark = pytest.mark.asyncio

SELL = "/api/v1/gift-cards/sell"


async def _admin(ac, seed):
    return await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")


async def _balance(db_session, tenant_id: str, code: str) -> float:
    db_session.expire_all()
    row = (
        await db_session.execute(select(m.Account).where(m.Account.tenant_id == tenant_id, m.Account.code == code))
    ).scalar_one_or_none()
    return round(float(row.balance), 2) if row else 0.0


async def _open_shift(ac, headers) -> None:
    current = (await ac.get("/api/v1/pos/sessions/current", headers=headers)).json()["data"]
    if current:
        await ac.post(
            f"/api/v1/pos/sessions/{current['id']}/close",
            headers=headers,
            json={"actual_cash": current["expected_cash"], "notes": "Fresh shift for this test"},
        )
    opened = await ac.post("/api/v1/pos/sessions/open", headers=headers, json={"opening_cash": 100})
    assert opened.status_code == 200, opened.text


async def _drawer(ac, headers) -> float:
    res = await ac.get("/api/v1/pos/sessions/current", headers=headers)
    return round(float(res.json()["data"]["expected_cash"]), 2)


async def test_cashier_sells_a_card_for_cash(client, db_session):
    ac, seed = client
    tenant_id = seed["t1"].id
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    await _open_shift(ac, cashier)
    before = {code: await _balance(db_session, tenant_id, code) for code in ("1000", "2150", "6100", "4000")}

    sold = await ac.post(SELL, headers=cashier, json={"amount": 80, "method": "cash", "request_id": str(uuid4())})
    assert sold.status_code == 200, sold.text
    card = sold.json()["data"]
    assert card["balance"] == 80 and card["status"] == "active"
    assert await _drawer(ac, cashier) == 180
    assert await _balance(db_session, tenant_id, "1000") == before["1000"] + 80
    assert await _balance(db_session, tenant_id, "2150") == before["2150"] + 80
    # Not a promotion cost and not yet a sale.
    assert await _balance(db_session, tenant_id, "6100") == before["6100"]
    assert await _balance(db_session, tenant_id, "4000") == before["4000"]

    printed = await ac.post(
        "/api/v1/printers/receipts", headers=cashier, json={"source_type": "gift_card_sale", "source_id": card["id"]}
    )
    assert printed.status_code == 200, printed.text
    assert card["code"] in printed.text


async def test_a_repeated_press_sells_one_card(client, db_session):
    ac, seed = client
    h = await _admin(ac, seed)
    await _open_shift(ac, h)
    body = {"amount": 40, "method": "cash", "request_id": str(uuid4())}
    first = await ac.post(SELL, headers=h, json=body)
    again = await ac.post(SELL, headers=h, json=body)
    assert first.status_code == again.status_code == 200, again.text
    assert first.json()["data"]["code"] == again.json()["data"]["code"]
    assert await _drawer(ac, h) == 140
    cards = (await db_session.execute(select(m.GiftCard).where(m.GiftCard.tenant_id == seed["t1"].id))).scalars().all()
    assert len(cards) == 1


async def test_spending_the_sold_card_books_the_sale_once(client, db_session):
    ac, seed = client
    tenant_id = seed["t1"].id
    h = await _admin(ac, seed)
    await _open_shift(ac, h)
    product = seed["p1"]
    product.stock_qty = 5
    product.selling_price = 50
    await db_session.commit()
    product_id = product.id

    card = (await ac.post(SELL, headers=h, json={"amount": 50, "method": "card"})).json()["data"]
    assert await _drawer(ac, h) == 100  # card money is not in the drawer
    owed = await _balance(db_session, tenant_id, "2150")
    cash = await _balance(db_session, tenant_id, "1000")

    sale = await ac.post(
        "/api/v1/pos/sales",
        headers=h,
        json={
            "items": [{"product_id": product_id, "quantity": 1, "unit_price": 50}],
            "payments": [{"payment_method": "gift_card", "amount": 50, "reference": card["code"]}],
        },
    )
    assert sale.status_code == 200, sale.text
    assert await _balance(db_session, tenant_id, "2150") == owed - 50
    assert await _balance(db_session, tenant_id, "1000") == cash
    left = (await ac.get(f"/api/v1/gift-cards/{card['code']}", headers=h)).json()["data"]
    assert left["balance"] == 0 and left["status"] == "redeemed"
    trial = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert round(trial["total_debit"], 2) == round(trial["total_credit"], 2)


async def test_only_a_manager_gives_cards_away(client):
    ac, seed = client
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    free = await ac.post("/api/v1/gift-cards", headers=cashier, json={"amount": 500})
    assert free.status_code == 403, free.text
    allowed = await ac.post("/api/v1/gift-cards", headers=await _admin(ac, seed), json={"amount": 5})
    assert allowed.status_code == 200, allowed.text


async def test_other_industries_and_bad_requests_are_refused(client, db_session):
    ac, seed = client
    h = await _admin(ac, seed)
    for body in ({"amount": 0}, {"amount": -5}, {"amount": 10, "method": "gift_card"}):
        res = await ac.post(SELL, headers=h, json=body)
        assert res.status_code == 422, (body, res.text)
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    h = await _admin(ac, seed)
    refused = await ac.post(SELL, headers=h, json={"amount": 10, "method": "card"})
    assert refused.status_code == 403, refused.text


async def test_starter_plan_locks_the_sale_too():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as refused:
        entitlements.check_route({"package_code": "starter", "industry": "retail"}, "POST", "/gift-cards/sell")
    assert refused.value.detail["feature"] == "gift_loyalty"
    entitlements.check_route({"package_code": "professional", "industry": "retail"}, "POST", "/gift-cards/sell")


async def test_mobile_money_and_bank_sales_land_where_till_tenders_do(client, db_session):
    ac, seed = client
    tenant_id = seed["t1"].id
    h = await _admin(ac, seed)
    for method in ("mobile_money", "bank_transfer"):
        bank = await _balance(db_session, tenant_id, "1010")
        cash = await _balance(db_session, tenant_id, "1000")
        res = await ac.post(SELL, headers=h, json={"amount": 15, "method": method, "reference": "TXN 4471"})
        assert res.status_code == 200, (method, res.text)
        assert await _balance(db_session, tenant_id, "1010") == bank + 15
        assert await _balance(db_session, tenant_id, "1000") == cash

