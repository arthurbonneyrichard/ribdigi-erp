"""Online booking with food ordered ahead, and what happens to tables when bills are moved, merged and paid."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import models as m
from app import restaurant_alerts as alerts
from app import restaurant_site as site_svc
from tests.conftest import auth_headers, set_tenant_industry
from tests.test_restaurant_site import _menu_item, _open_site

pytestmark = pytest.mark.asyncio

R = "/api/v1/restaurant"
SITE = "/api/v1/public/restaurant-site/alpha"


async def _setup(ac, seed, db_session):
    await set_tenant_industry(db_session, seed["t1"], "restaurant")
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    jollof = await _menu_item(ac, h, "Jollof", 40)
    sobolo = await _menu_item(ac, h, "Sobolo", 10, station="bar")
    await _open_site(ac, h)
    return h, jollof, sobolo


async def _table(ac, h, code, seats=4):
    res = await ac.post(f"{R}/tables", headers=h, json={"code": code, "name": f"Table {code}", "seats": seats})
    assert res.status_code == 200, res.text
    return res.json()["data"]


async def _statuses(ac, h):
    return {t["code"]: t["status"] for t in (await ac.get(f"{R}/tables", headers=h)).json()["data"]}


async def _orders(ac, h):
    return (await ac.get(f"{R}/orders", headers=h)).json()["data"]


async def _booking(ac, h, booking_id):
    return next(b for b in (await ac.get(f"{R}/bookings", headers=h)).json()["data"] if b["id"] == booking_id)


async def _book(ac, *, pre_order=None, notes="Window seat", party=2):
    when = (datetime.utcnow() + timedelta(hours=2)).replace(microsecond=0).isoformat()
    body = {"guest_name": "Kojo", "phone": "+233241112233", "party_size": party, "booked_for": when, "notes": notes}
    if pre_order:
        body["pre_order"] = pre_order
    res = await ac.post(f"{SITE}/book", json=body)
    assert res.status_code == 200, res.text
    return res.json()["data"]


async def _seat(ac, h, booking, table):
    res = await ac.post(f"{R}/bookings/{booking['id']}/seat", headers=h, json={"table_id": table["id"]})
    assert res.status_code == 200, res.text
    return res.json()["data"]


async def _dine_in(ac, h, table, dish, qty=1, **extra):
    body = {"service_mode": "dine_in", "table_id": table["id"], "lines": [{"product_id": dish["id"], "quantity": str(qty)}], **extra}
    res = await ac.post(f"{R}/orders", headers=h, json=body)
    assert res.status_code == 200, res.text
    return res.json()["data"]


async def test_seating_a_booking_opens_a_bill_with_the_food_ordered_ahead(client, db_session):
    ac, seed = client
    h, jollof, sobolo = await _setup(ac, seed, db_session)
    t1 = await _table(ac, h, "T1")
    booking = await _book(ac, pre_order=[{"product_id": jollof["id"], "quantity": 2}, {"product_id": sobolo["id"], "quantity": 2}])
    await _seat(ac, h, booking, t1)
    bills = [o for o in await _orders(ac, h) if o["table_id"] == t1["id"]]
    assert len(bills) == 1, bills
    assert bills[0]["status"] == "open" and bills[0]["subtotal"] == 100
    assert {(i["name"], i["quantity"]) for i in bills[0]["items"]} == {("Jollof", 2), ("Sobolo", 2)}


async def test_a_changed_booking_note_keeps_the_food_ordered_ahead(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    t1 = await _table(ac, h, "T1")
    booking = await _book(ac, pre_order=[{"product_id": jollof["id"], "quantity": 3}])
    changed = await ac.patch(f"{R}/bookings/{booking['id']}", headers=h, json={"notes": "Birthday"})
    assert changed.status_code == 200, changed.text
    await _seat(ac, h, booking, t1)
    bills = [o for o in await _orders(ac, h) if o["table_id"] == t1["id"]]
    assert len(bills) == 1 and bills[0]["subtotal"] == 120, bills


async def test_a_seated_party_that_moves_leaves_its_old_table_free(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    t1, t2 = await _table(ac, h, "T1"), await _table(ac, h, "T2")
    booking = await _book(ac)
    await _seat(ac, h, booking, t1)
    bill = await _dine_in(ac, h, t1, jollof)
    moved = await ac.post(f"{R}/orders/{bill['id']}/move-table", headers=h, json={"table_id": t2["id"]})
    assert moved.status_code == 200, moved.text
    assert await _statuses(ac, h) == {"T1": "available", "T2": "occupied"}
    assert (await _booking(ac, h, booking["id"]))["table_id"] == t2["id"]


async def test_merging_a_seated_partys_bill_frees_its_old_table(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    t1, t2 = await _table(ac, h, "T1"), await _table(ac, h, "T2")
    booking = await _book(ac)
    await _seat(ac, h, booking, t1)
    a, b = await _dine_in(ac, h, t1, jollof), await _dine_in(ac, h, t2, jollof)
    merged = await ac.post(f"{R}/orders/{a['id']}/merge", headers=h, json={"into_order_id": b["id"]})
    assert merged.status_code == 200, merged.text
    assert await _statuses(ac, h) == {"T1": "available", "T2": "occupied"}
    assert (await _booking(ac, h, booking["id"]))["table_id"] == t2["id"]


async def test_merge_keeps_allergy_and_adds_up_the_guests(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    t1, t2 = await _table(ac, h, "T1"), await _table(ac, h, "T2")
    a = await _dine_in(ac, h, t1, jollof, allergy="No peanuts", covers=2)
    b = await _dine_in(ac, h, t2, jollof, covers=3)
    merged = await ac.post(f"{R}/orders/{a['id']}/merge", headers=h, json={"into_order_id": b["id"]})
    assert merged.status_code == 200, merged.text
    row = next(o for o in await _orders(ac, h) if o["id"] == b["id"])
    assert row["allergy"] == "No peanuts", row
    assert row["covers"] == 5, row


async def test_a_guest_can_still_follow_an_order_after_staff_merge_it(client, db_session):
    ac, seed = client
    h, jollof, sobolo = await _setup(ac, seed, db_session)
    t1 = await _table(ac, h, "T1")
    token = site_svc.table_token(seed["t1"].id, t1["id"])
    placed = []
    for dish in (jollof, sobolo):
        res = await ac.post(f"{SITE}/order", json={"service": "table", "table": token, "lines": [{"product_id": dish["id"], "quantity": 1}]})
        assert res.status_code == 200, res.text
        placed.append(res.json()["data"])
    merged = await ac.post(f"{R}/orders/{placed[0]['id']}/merge", headers=h, json={"into_order_id": placed[1]["id"]})
    assert merged.status_code == 200, merged.text
    for order in placed:
        tracked = await ac.get(f"{SITE}/order/{order['id']}")
        assert tracked.status_code == 200, tracked.text
        assert tracked.json()["data"]["total_amount"] == 50
    # The tags that make this work are never shown to anyone.
    assert not [o["notes"] for o in await _orders(ac, h) if "[[" in (o["notes"] or "")]


async def test_merge_does_not_silently_drop_a_discount(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    t1, t2 = await _table(ac, h, "T1"), await _table(ac, h, "T2")
    a, b = await _dine_in(ac, h, t1, jollof), await _dine_in(ac, h, t2, jollof)
    cut = await ac.post(f"{R}/orders/{a['id']}/discount", headers=h, json={"kind": "amount", "value": 15, "reason": "Late food"})
    assert cut.status_code == 200, cut.text
    merged = await ac.post(f"{R}/orders/{a['id']}/merge", headers=h, json={"into_order_id": b["id"]})
    # Either the discount comes across, or the merge is refused with a reason. Never silently lost.
    if merged.status_code == 200:
        assert merged.json()["data"]["total_amount"] == b["total_amount"] + a["total_amount"] - 15, merged.json()["data"]
    else:
        assert merged.status_code == 409 and "discount" in merged.text.lower(), merged.text
    # The way out the message gives: remove the discount, merge, add it to the joined bill.
    cleared = await ac.post(f"{R}/orders/{a['id']}/discount", headers=h, json={"kind": "clear"})
    assert cleared.status_code == 200, cleared.text
    merged = await ac.post(f"{R}/orders/{a['id']}/merge", headers=h, json={"into_order_id": b["id"]})
    assert merged.status_code == 200, merged.text
    again = await ac.post(f"{R}/orders/{b['id']}/discount", headers=h, json={"kind": "amount", "value": 15, "reason": "Late food"})
    assert again.status_code == 200, again.text
    assert again.json()["data"]["total_amount"] == a["total_amount"] + b["total_amount"] - 15


async def test_seating_reports_a_dish_that_sold_out_and_staff_never_see_the_tags(client, db_session):
    ac, seed = client
    h, jollof, sobolo = await _setup(ac, seed, db_session)
    t1 = await _table(ac, h, "T1")
    booking = await _book(ac, pre_order=[{"product_id": jollof["id"], "quantity": 1}, {"product_id": sobolo["id"], "quantity": 1}])
    assert "[[" not in booking["notes"]
    marked = await ac.put(f"{R}/sold-out", headers=h, json={"product_ids": [sobolo["id"]]})
    assert marked.status_code == 200, marked.text
    res = await ac.post(f"{R}/bookings/{booking['id']}/seat", headers=h, json={"table_id": t1["id"]})
    assert res.status_code == 200, res.text
    assert "Sobolo" in res.json()["message"] and "opened with the food ordered ahead" in res.json()["message"]
    assert "[[" not in res.json()["data"]["notes"]
    row = await db_session.get(m.RestaurantBooking, booking["id"])
    assert "[[" not in alerts.booking_info(row)["notes"]
    bill = next(o for o in await _orders(ac, h) if o["table_id"] == t1["id"])
    assert [i["name"] for i in bill["items"]] == ["Jollof"]


async def test_a_bill_with_no_store_can_move_to_a_table_that_has_one(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    store = await ac.post("/api/v1/stores", headers=h, json={"name": "Osu", "code": "OSU"})
    assert store.status_code == 200, store.text
    sid = store.json()["data"]["id"]
    table = await ac.post(f"{R}/tables", headers=h, json={"code": "T9", "name": "Table T9", "seats": 4, "store_id": sid})
    assert table.status_code == 200, table.text
    takeaway = await ac.post(f"{R}/orders", headers=h, json={"service_mode": "takeaway", "lines": [{"product_id": jollof["id"], "quantity": "1"}]})
    assert takeaway.status_code == 200, takeaway.text
    moved = await ac.post(f"{R}/orders/{takeaway.json()['data']['id']}/move-table", headers=h, json={"table_id": table.json()["data"]["id"]})
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"]["store_id"] == sid


async def test_seating_without_a_table_says_the_food_is_not_on_a_bill(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    booking = await _book(ac, pre_order=[{"product_id": jollof["id"], "quantity": 1}])
    res = await ac.post(f"{R}/bookings/{booking['id']}/seat", headers=h, json={})
    assert res.status_code == 200, res.text
    assert "not on a bill yet" in res.json()["message"]


async def test_paying_the_last_bill_ends_the_visit_and_frees_the_table(client, db_session):
    ac, seed = client
    h, jollof, _ = await _setup(ac, seed, db_session)
    t1 = await _table(ac, h, "T1")
    booking = await _book(ac)
    await _seat(ac, h, booking, t1)
    first, second = await _dine_in(ac, h, t1, jollof), await _dine_in(ac, h, t1, jollof)

    paid = await ac.post(f"{R}/orders/{first['id']}/complete", headers=h, json={})
    assert paid.status_code == 200, paid.text
    assert await _statuses(ac, h) == {"T1": "occupied"}
    assert (await _booking(ac, h, booking["id"]))["status"] == "seated"

    paid = await ac.post(f"{R}/orders/{second['id']}/complete", headers=h, json={})
    assert paid.status_code == 200, paid.text
    assert await _statuses(ac, h) == {"T1": "available"}
    assert (await _booking(ac, h, booking["id"]))["status"] == "finished"
