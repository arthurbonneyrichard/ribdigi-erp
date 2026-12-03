"""Set meals: real dishes on the bill at one price, kept together, cooked and stocked as usual."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app.rbac import permissions_for_role
from app.restaurant_combos import share_price
from app.security import hash_password
from tests.conftest import auth_headers, set_tenant_industry

pytestmark = pytest.mark.asyncio

R = "/api/v1/restaurant"


async def test_price_shares_always_add_up_to_the_set_price():
    cases = [
        (1000, [("a", 1, 800), ("b", 1, 400)]),
        (1001, [("a", 2, 500), ("b", 1, 300)]),
        (100, [("a", 3, 700)]),
        (999, [("a", 3, 0), ("b", 4, 0)]),
        (5000, [("a", 1, 2500), ("b", 2, 900), ("c", 3, 100)]),
    ]
    for price, dishes in cases:
        rows = share_price(price, dishes)
        assert sum(count * cents for _, count, cents in rows) == price, (price, rows)
        for product, count, _ in dishes:
            assert sum(c for p, c, _ in rows if p == product) == count


async def _desk(ac, seed, db_session):
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    dishes = {}
    for name, price, station in (("Jollof rice", 40, "kitchen"), ("Grilled chicken", 35, "kitchen"), ("Sobolo", 10, "bar")):
        row = m.Product(
            tenant_id=seed["t1"].id, name=name, sku=name[:4].upper(), selling_price=price, cost_price=price / 2,
            stock_qty=20, prep_station=station, is_active=True,
        )
        db_session.add(row)
        await db_session.flush()
        dishes[name] = row.id
    await db_session.commit()
    saved = await ac.put(
        f"{R}/combos",
        headers=h,
        json={"combos": [{"name": "Lunch deal", "price": 70, "items": [{"product_id": pid} for pid in dishes.values()]}]},
    )
    assert saved.status_code == 200, saved.text
    combo = saved.json()["data"]["combos"][0]
    assert combo["separate_price"] == 85 and combo["available"] is True
    return h, dishes, combo


async def _order(ac, h, lines):
    res = await ac.post(f"{R}/orders", headers=h, json={"service_mode": "takeaway", "lines": lines})
    assert res.status_code == 200, res.text
    return res.json()["data"]["id"]


async def _bill(ac, h, order_id):
    rows = (await ac.get(f"{R}/orders", headers=h)).json()["data"]
    return next(r for r in rows if r["id"] == order_id)


async def _stock(db_session, product_id):
    db_session.expire_all()
    return float((await db_session.execute(select(m.Product.stock_qty).where(m.Product.id == product_id))).scalar_one())


async def test_two_sets_become_dishes_at_the_set_price_and_are_stocked(client, db_session):
    ac, seed = client
    h, dishes, combo = await _desk(ac, seed, db_session)
    order_id = await _order(ac, h, [{"product_id": combo["id"], "quantity": 2}])
    bill = await _bill(ac, h, order_id)
    assert sorted(i["name"] for i in bill["items"]) == ["Grilled chicken", "Jollof rice", "Sobolo"]
    assert all(i["combo"] == "Lunch deal" and i["quantity"] == 2 for i in bill["items"]), bill["items"]
    assert round(sum(i["line_total"] for i in bill["items"]), 2) == 140
    assert bill["subtotal"] == 140
    assert {i["station"] for i in bill["items"]} == {"kitchen", "bar"}
    assert bill["notes"] is None

    paid = await ac.post(f"{R}/orders/{order_id}/complete", headers=h, json={})
    assert paid.status_code in (200, 409), paid.text
    if paid.status_code == 409:  # a cash bill needs an open till shift
        opened = await ac.post(f"{R}/till/shift/open", headers=h, json={"opening_float": 0})
        assert opened.status_code == 200, opened.text
        paid = await ac.post(f"{R}/orders/{order_id}/complete", headers=h, json={})
        assert paid.status_code == 200, paid.text
    for product_id in dishes.values():
        assert await _stock(db_session, product_id) == 18
    trial = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert round(trial["total_debit"], 2) == round(trial["total_credit"], 2)


async def test_a_set_is_removed_and_split_as_one(client, db_session):
    ac, seed = client
    h, dishes, combo = await _desk(ac, seed, db_session)
    order_id = await _order(
        ac, h, [{"product_id": combo["id"], "quantity": 1}, {"product_id": dishes["Sobolo"], "quantity": 1}]
    )
    bill = await _bill(ac, h, order_id)
    in_set = [i for i in bill["items"] if i["combo"]]
    alone = next(i for i in bill["items"] if not i["combo"])
    one = in_set[0]["id"]

    for change in ({"line_quantities": [{"line_id": one, "quantity": 3}]}, {"line_prices": [{"line_id": one, "unit_price": 1}]}):
        refused = await ac.patch(f"{R}/orders/{order_id}", headers=h, json=change)
        assert refused.status_code == 409, (change, refused.text)

    # An item note survives a change to the bill's own note.
    noted = await ac.patch(f"{R}/orders/{order_id}", headers=h, json={"notes": "Window seat"})
    assert noted.status_code == 200, noted.text
    assert sum(1 for i in (await _bill(ac, h, order_id))["items"] if i["combo"]) == 3

    split = await ac.post(f"{R}/orders/{order_id}/split", headers=h, json={"line_ids": [one]})
    assert split.status_code == 200, split.text
    new_id = split.json()["data"]["new_order"]["id"]
    moved = await _bill(ac, h, new_id)
    assert len(moved["items"]) == 3 and moved["subtotal"] == 70
    assert [i["id"] for i in (await _bill(ac, h, order_id))["items"]] == [alone["id"]]

    merged = await ac.post(f"{R}/orders/{new_id}/merge", headers=h, json={"into_order_id": order_id})
    assert merged.status_code == 200, merged.text
    back = await _bill(ac, h, order_id)
    assert sum(1 for i in back["items"] if i["combo"] == "Lunch deal") == 3 and back["subtotal"] == 80

    removed = await ac.patch(f"{R}/orders/{order_id}", headers=h, json={"remove_line_ids": [one]})
    assert removed.status_code == 200, removed.text
    left = await _bill(ac, h, order_id)
    assert [i["id"] for i in left["items"]] == [alone["id"]] and left["subtotal"] == 10


async def test_item_notes_move_with_the_dish_when_bills_are_merged(client, db_session):
    ac, seed = client
    h, dishes, _ = await _desk(ac, seed, db_session)
    first = await _order(ac, h, [{"product_id": dishes["Jollof rice"], "quantity": 1, "note": "No pepper", "seat": 2}])
    second = await _order(ac, h, [{"product_id": dishes["Sobolo"], "quantity": 1}])
    merged = await ac.post(f"{R}/orders/{first}/merge", headers=h, json={"into_order_id": second})
    assert merged.status_code == 200, merged.text
    rice = next(i for i in (await _bill(ac, h, second))["items"] if i["name"] == "Jollof rice")
    assert rice["note"] == "No pepper" and rice["seat"] == 2


async def test_set_rules(client, db_session):
    ac, seed = client
    h, dishes, combo = await _desk(ac, seed, db_session)
    half = await ac.post(
        f"{R}/orders", headers=h, json={"service_mode": "takeaway", "lines": [{"product_id": combo["id"], "quantity": 1.5}]}
    )
    assert half.status_code == 422, half.text
    sold_out = await ac.put(f"{R}/sold-out", headers=h, json={"product_ids": [dishes["Sobolo"]]})
    assert sold_out.status_code == 200, sold_out.text
    listed = (await ac.get(f"{R}/combos", headers=h)).json()["data"]["combos"][0]
    assert listed["available"] is False
    refused = await ac.post(
        f"{R}/orders", headers=h, json={"service_mode": "takeaway", "lines": [{"product_id": combo["id"], "quantity": 1}]}
    )
    assert refused.status_code == 422, refused.text

    bad = [
        [{"name": "Solo", "price": 5, "items": [{"product_id": dishes["Sobolo"]}]}],
        [{"name": "Ghost", "price": 5, "items": [{"product_id": "11111111-1111-4111-8111-111111111111", "quantity": 2}]}],
        [{"name": "Free", "price": 0, "items": [{"product_id": dishes["Sobolo"], "quantity": 2}]}],
    ]
    for combos in bad:
        res = await ac.put(f"{R}/combos", headers=h, json={"combos": combos})
        assert res.status_code == 422, (combos, res.text)

    db_session.add(
        m.User(
            tenant_id=seed["t1"].id, email="waiter@alpha.example.com", full_name="Floor Waiter",
            password_hash=hash_password("SecurePass123!"), role="restaurant_waiter", email_verified=True,
            permissions=permissions_for_role("restaurant_waiter"), totp_enabled=False,
        )
    )
    await db_session.commit()
    waiter = await auth_headers(ac, email="waiter@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(f"{R}/combos", headers=waiter)).status_code == 200
    assert (await ac.put(f"{R}/combos", headers=waiter, json={"combos": []})).status_code == 403
