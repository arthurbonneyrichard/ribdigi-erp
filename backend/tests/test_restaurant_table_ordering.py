"""Ordering from the table: the QR code names the table, and the order waits for staff."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app import models as m
from tests.conftest import auth_headers, set_tenant_industry
from tests.test_restaurant_site import _menu_item, _open_site

pytestmark = pytest.mark.asyncio

SITE = "/api/v1/public/restaurant-site/alpha"
R = "/api/v1/restaurant"


async def _desk(ac, seed, db_session):
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    dish = await _menu_item(ac, admin, "Jollof", 40, category="Mains", description="Smoky party jollof")
    await _open_site(ac, admin)
    made = await ac.post(f"{R}/tables", headers=admin, json={"code": "T7", "name": "Window", "seats": 4})
    assert made.status_code == 200, made.text
    codes = await ac.get(f"{R}/tables/qr", headers=admin)
    assert codes.status_code == 200, codes.text
    row = next(t for t in codes.json()["data"]["tables"] if t["code"] == "T7")
    assert row["qr"].startswith("data:image/png;base64,")
    token = parse_qs(urlparse(row["url"]).query)["table"][0]
    dish_id = dish["id"] if isinstance(dish, dict) else dish
    return admin, dish_id, made.json()["data"]["id"], token


def _body(token, dish_id, **more):
    return {"service": "table", "table": token, "lines": [{"product_id": dish_id, "quantity": 2}], **more}


async def test_guest_orders_from_the_table_and_staff_send_it(client, db_session):
    ac, seed = client
    admin, dish_id, table_id, token = await _desk(ac, seed, db_session)

    named = await ac.get(f"{SITE}/table/{token}")
    assert named.status_code == 200 and named.json()["data"] == {"code": "T7"}, named.text

    placed = await ac.post(f"{SITE}/order", json=_body(token, dish_id))
    assert placed.status_code == 200, placed.text
    order = placed.json()["data"]
    assert order["service"] == "table" and order["status"] == "open" and order["total_amount"] >= 80

    db_session.expire_all()
    row = await db_session.get(m.RestaurantOrder, order["id"])
    assert (row.service_mode, row.table_id, row.customer_name, row.status) == ("dine_in", table_id, "Table T7", "open")
    # Nothing reaches the kitchen until a member of staff sends it.
    tickets = (await db_session.execute(select(m.RestaurantKitchenTicket).where(m.RestaurantKitchenTicket.order_id == row.id))).scalars().all()
    assert tickets == []
    sent = await ac.post(f"{R}/orders/{order['id']}/send", headers=admin)
    assert sent.status_code == 200, sent.text


async def test_a_made_up_or_retired_code_is_refused_and_a_table_cannot_be_flooded(client, db_session):
    ac, seed = client
    admin, dish_id, table_id, token = await _desk(ac, seed, db_session)

    forged = token[:-3] + ("000" if not token.endswith("000") else "111")
    for bad in (forged, f"{table_id}.{'a' * 20}", "11111111-1111-4111-8111-111111111111.aaaaaaaaaaaaaaaaaaaa"):
        assert (await ac.get(f"{SITE}/table/{bad}")).status_code == 404, bad
        refused = await ac.post(f"{SITE}/order", json=_body(bad, dish_id))
        assert refused.status_code == 404, (bad, refused.text)
    assert (await ac.post(f"{SITE}/order", json={"service": "table", "lines": [{"product_id": dish_id, "quantity": 1}]})).status_code == 422
    # Pickup still needs a name and a phone, even with a table code attached.
    pickup = await ac.post(f"{SITE}/order", json={**_body(token, dish_id), "service": "pickup"})
    assert pickup.status_code == 422, pickup.text

    for _ in range(5):
        assert (await ac.post(f"{SITE}/order", json=_body(token, dish_id))).status_code == 200
    full = await ac.post(f"{SITE}/order", json=_body(token, dish_id))
    assert full.status_code == 429, full.text

    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(f"{R}/tables/qr", headers=cashier)).status_code == 403
    table = await db_session.get(m.RestaurantTable, table_id)
    table.is_active = False
    await db_session.commit()
    assert (await ac.get(f"{SITE}/table/{token}")).status_code == 404
