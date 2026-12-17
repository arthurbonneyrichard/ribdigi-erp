"""Supplier delivery times, punctuality and completeness, worked out from purchasing records.

Dates are fixed and passed in, so no result depends on the day the tests run.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import ai_inventory
from app import models as m
from app import supplier_performance as perf
from tests.conftest import auth_headers

DAY0 = datetime(2026, 3, 2, 12, 0)
AS_OF = datetime(2026, 5, 1, 12, 0)


def _day(n: int) -> datetime:
    return DAY0 + timedelta(days=n)


def _claims(seed):
    return {"tenant_id": seed["t1"].id, "sub": "someone", "role": "company_admin", "permissions": {"*": ["*"]}}


async def _supplier(db, tenant_id, name="Accra Wholesale"):
    party = m.Party(tenant_id=tenant_id, kind="supplier", name=name)
    db.add(party)
    await db.flush()
    return party


_n = {"v": 0}


async def _order(db, tenant_id, supplier, product, *, sent=0, expected=None, qty=10, price=5,
                 receipts=(), status=None, notes=None, warehouse_id=None, sent_at="same", created_by=None):
    """``receipts`` is [(day, received, rejected)]."""
    _n["v"] += 1
    received = sum(r[1] for r in receipts)
    if status is None:
        status = "received" if received >= qty else "partially_received" if received else "sent"
    po = m.PurchaseOrder(
        tenant_id=tenant_id, po_number=f"PO-SP-{_n['v']}", supplier_id=supplier.id, status=status,
        total_amount=qty * price, notes=notes, warehouse_id=warehouse_id, created_by=created_by,
        created_at=_day(sent - 1),
        sent_at=_day(sent) if sent_at == "same" else sent_at,
        expected_date=_day(expected).date() if expected is not None else None,
    )
    db.add(po)
    await db.flush()
    item = m.PurchaseOrderItem(
        tenant_id=tenant_id, purchase_order_id=po.id, product_id=product.id, quantity=qty,
        received_qty=received, unit_price=price, line_total=qty * price,
    )
    db.add(item)
    await db.flush()
    for index, (day, got, refused) in enumerate(receipts):
        grn = m.GoodsReceipt(
            tenant_id=tenant_id, grn_number=f"GRN-SP-{_n['v']}-{index}", purchase_order_id=po.id,
            supplier_id=supplier.id, warehouse_id=warehouse_id, status="posted", created_at=_day(day),
        )
        db.add(grn)
        await db.flush()
        db.add(m.GoodsReceiptItem(
            tenant_id=tenant_id, goods_receipt_id=grn.id, po_item_id=item.id, product_id=product.id,
            received_qty=got, accepted_qty=got - refused, rejected_qty=refused,
            rejection_reason="Broken" if refused else None,
        ))
        await db.flush()
    return po


@pytest.mark.asyncio
async def test_measures_come_from_orders_receipts_and_returns(client, db_session):
    _ac, seed = client
    tid, product = seed["t1"].id, seed["p1"]
    s = await _supplier(db_session, tid)
    on_time = await _order(db_session, tid, s, product, sent=0, expected=5, receipts=[(3, 10, 0)])
    # Two deliveries: first after 2 days, the rest on day 10 against a day-7 promise.
    await _order(db_session, tid, s, product, sent=10, expected=17, receipts=[(12, 4, 0), (20, 6, 2)])
    await _order(db_session, tid, s, product, sent=21, expected=25, receipts=[(26, 10, 0)])
    await _order(db_session, tid, s, product, sent=27, receipts=[(31, 10, 0)], price=6)
    overdue = await _order(db_session, tid, s, product, sent=32, expected=35, price=6)
    db_session.add(m.PurchaseReturn(
        tenant_id=tid, return_number="PR-SP-1", supplier_id=s.id, purchase_order_id=on_time.id,
        goods_receipt_id=(await db_session.execute(
            select(m.GoodsReceipt.id).where(m.GoodsReceipt.purchase_order_id == on_time.id))).scalar_one(),
        status="posted", reason="expiry", total_amount=15,
    ))
    await db_session.commit()

    data = await perf.report(db_session, _claims(seed), as_of=AS_OF)
    (row,) = data["suppliers"]
    assert row["orders_sent"] == 5
    assert row["first_delivery"] == {"orders": 4, "typical_days": 3.5, "shortest_days": 2, "longest_days": 5}
    assert row["complete_delivery"]["typical_days"] == 4.5  # 3, 10, 5, 4
    assert row["on_time"] == {
        "judged": 4, "on_time": 1, "late": 3, "not_due_yet": 0, "no_expected_date": 1, "percent": 25.0,
    }
    # Accepted of ordered: 10, 8, 10, 10, and nothing yet on the overdue order.
    assert row["filled_percent"] == 76.0 and row["filled_lines"] == 5
    assert row["rejected_percent"] == 5.0 and row["received_lines"] == 4  # 2 of 10 on one of four lines
    assert row["returns"] == {"count": 1, "value": 15.0, "by_reason": {"expiry": 1}}
    assert [o["po_number"] for o in row["overdue"]] == [overdue.po_number]
    assert row["overdue"][0]["days_late"] == (AS_OF.date() - _day(35).date()).days
    assert row["price_changes"] == []  # the last two orders were both at the new price
    assert row["recent_orders"][0]["po_number"] == overdue.po_number


@pytest.mark.asyncio
async def test_price_change_and_a_later_return_does_not_make_a_delivery_late(client, db_session):
    _ac, seed = client
    tid, product = seed["t1"].id, seed["p1"]
    s = await _supplier(db_session, tid)
    for start, price in ((0, 5), (10, 5), (20, 6)):
        await _order(db_session, tid, s, product, sent=start, expected=start + 4, price=price,
                     receipts=[(start + 2, 10, 0)])
    # Goods sent back later reopen the order in purchasing.
    first = (await db_session.execute(
        select(m.PurchaseOrder).where(m.PurchaseOrder.supplier_id == s.id).order_by(m.PurchaseOrder.sent_at)
    )).scalars().first()
    first.status = "partially_received"
    await db_session.commit()
    (row,) = (await perf.report(db_session, _claims(seed), as_of=AS_OF))["suppliers"]
    assert row["on_time"]["on_time"] == 3 and row["on_time"]["late"] == 0
    assert row["complete_delivery"]["typical_days"] == 2
    (change,) = row["price_changes"]
    assert (change["before"], change["after"], change["change_pct"]) == (5.0, 6.0, 20.0)


@pytest.mark.asyncio
async def test_what_is_left_out_and_small_samples(client, db_session):
    _ac, seed = client
    tid, product = seed["t1"].id, seed["p1"]
    s = await _supplier(db_session, tid)
    await _order(db_session, tid, s, product, sent=0, expected=5, receipts=[(3, 10, 0)])
    await _order(db_session, tid, s, product, sent=1, receipts=[(2, 10, 0)])
    await _order(db_session, tid, s, product, sent=2, receipts=[(2, 10, 0)], notes="Market list: Saturday")
    await _order(db_session, tid, s, product, sent=3, status="draft", sent_at=None)
    await _order(db_session, tid, s, product, sent=4, status="cancelled")
    other = await _supplier(db_session, seed["t2"].id, "Beta only")
    await _order(db_session, seed["t2"].id, other, seed["p2"], sent=0, receipts=[(1, 10, 0)])
    await db_session.commit()
    data = await perf.report(db_session, _claims(seed), as_of=AS_OF)
    (row,) = data["suppliers"]
    assert row["orders_sent"] == 2
    # Two orders are not enough to call anything typical.
    assert row["first_delivery"]["typical_days"] is None and row["first_delivery"]["longest_days"] == 3
    assert row["on_time"]["percent"] is None and row["filled_percent"] is None and row["rejected_percent"] is None
    outside = await perf.report(db_session, _claims(seed), from_date=date(2027, 1, 1), to_date=date(2027, 2, 1),
                                as_of=AS_OF)
    assert outside["suppliers"] == []


@pytest.mark.asyncio
async def test_older_orders_use_the_best_date_available(client, db_session):
    _ac, seed = client
    tid, product = seed["t1"].id, seed["p1"]
    s = await _supplier(db_session, tid)
    from_history = await _order(db_session, tid, s, product, sent=5, sent_at=None, receipts=[(9, 10, 0)])
    by_email = await _order(db_session, tid, s, product, sent=6, sent_at=None, receipts=[(9, 10, 0)])
    unknown = await _order(db_session, tid, s, product, sent=7, sent_at=None, receipts=[(9, 10, 0)])
    by_email.emailed_at = _day(6)
    db_session.add(m.AuditLog(tenant_id=tid, action="po_issue", entity="purchase_order",
                              entity_id=from_history.id, created_at=_day(5)))
    await db_session.commit()
    (row,) = (await perf.report(db_session, _claims(seed), as_of=AS_OF))["suppliers"]
    sources = {o["po_number"]: (o["sent_date_from"], o["days_to_first_delivery"]) for o in row["recent_orders"]}
    assert sources == {from_history.po_number: ("history", 4), by_email.po_number: ("email", 3),
                       unknown.po_number: ("order date", 3)}
    assert row["estimated_dates"] == 1
    # An order whose sending date is a guess is not used to plan stock: only two measured here.
    assert await perf.product_lead_days(db_session, tid, as_of=AS_OF) == {}


@pytest.mark.asyncio
async def test_stock_planning_uses_the_usual_suppliers_measured_time(client, db_session, monkeypatch):
    _ac, seed = client
    tid, product = seed["t1"].id, seed["p1"]
    now = datetime.utcnow()
    monkeypatch.setattr(f"{__name__}.DAY0", now - timedelta(days=90))

    def lead(rows):
        row = next(r for r in rows if r["product_id"] == product.id)
        return row["lead_time_days"], row.get("lead_time_source")

    default = float(ai_inventory.default_lead_days())
    assert lead(await ai_inventory.build_product_forecasts(db_session, tenant_id=tid)) == (default, None)
    usual = await _supplier(db_session, tid, "Usual")
    rare = await _supplier(db_session, tid, "Rare")
    await _order(db_session, tid, rare, product, sent=0, receipts=[(30, 10, 0)])
    for start in (10, 20):
        await _order(db_session, tid, usual, product, sent=start, receipts=[(start + 12, 10, 0)])
    await db_session.commit()
    assert lead(await ai_inventory.build_product_forecasts(db_session, tenant_id=tid)) == (default, None)
    await _order(db_session, tid, usual, product, sent=30, receipts=[(44, 10, 0)])
    await db_session.commit()
    assert lead(await ai_inventory.build_product_forecasts(db_session, tenant_id=tid)) == (12.0, "supplier deliveries")
    seed["t1"].industry = "hotel"
    await db_session.merge(seed["t1"])
    await db_session.commit()
    assert lead(await ai_inventory.build_product_forecasts(db_session, tenant_id=tid)) == (default, None)


@pytest.mark.asyncio
async def test_sending_stamps_the_order_and_moving_the_date_does_not_hide_lateness(client, db_session):
    ac, seed = client
    tid = seed["t1"].id
    s = await _supplier(db_session, tid)
    await db_session.commit()
    headers = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    body = {"supplier_id": s.id, "expected_date": "2020-01-10",
            "items": [{"product_id": seed["p1"].id, "quantity": 4, "unit_price": 3}]}
    created = await ac.post("/api/v1/purchasing/orders", json=body, headers=headers)
    assert created.status_code == 200, created.text
    po = created.json()["data"]
    assert po["expected_date"] == "2020-01-10" and po["sent_at"] is None and po["due_date"] is None
    issued = (await ac.post(f"/api/v1/purchasing/orders/{po['id']}/issue", headers=headers)).json()["data"]
    assert issued["sent_at"] and issued["expected_date"] == "2020-01-10"
    again = (await ac.post(f"/api/v1/purchasing/orders/{po['id']}/issue", headers=headers)).json()["data"]
    assert again["sent_at"] == issued["sent_at"]
    moved = await ac.post(f"/api/v1/purchasing/orders/{po['id']}/amend", headers=headers,
                          json={"reason": "Supplier asked for more time", "expected_date": "2099-01-01"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"]["expected_date"] == "2099-01-01"
    r = await ac.get("/api/v1/purchasing/supplier-performance", headers=headers)
    assert r.status_code == 200, r.text
    (row,) = r.json()["data"]["suppliers"]
    assert row["on_time"]["late"] == 1 and row["overdue"][0]["expected_date"] == "2020-01-10"
    cleared = await ac.post(f"/api/v1/purchasing/orders/{po['id']}/amend", headers=headers,
                            json={"reason": "No date agreed", "clear_expected_date": True})
    assert cleared.status_code == 200 and cleared.json()["data"]["expected_date"] is None
    for bad in ({**body, "expected_date": ""}, {**body, "expected_date": "10/01/2020"}):
        assert (await ac.post("/api/v1/purchasing/orders", json=bad, headers=headers)).status_code == 422


@pytest.mark.asyncio
async def test_a_person_limited_to_one_store_sees_only_that_store(client, db_session):
    ac, seed = client
    tid, product = seed["t1"].id, seed["p1"]
    mine, theirs = m.Store(tenant_id=tid, code="SP-A", name="A"), m.Store(tenant_id=tid, code="SP-B", name="B")
    foreign = m.Store(tenant_id=seed["t2"].id, code="SP-X", name="X")
    db_session.add_all([mine, theirs, foreign])
    await db_session.flush()
    wh_a = m.Warehouse(tenant_id=tid, code="WSP-A", name="WA", store_id=mine.id)
    wh_b = m.Warehouse(tenant_id=tid, code="WSP-B", name="WB", store_id=theirs.id)
    db_session.add_all([wh_a, wh_b])
    await db_session.flush()
    near, far = await _supplier(db_session, tid, "Near"), await _supplier(db_session, tid, "Far")
    manager = (await db_session.execute(
        select(m.User).where(m.User.email == "mgr@alpha.example.com"))).scalar_one()
    recent = datetime.utcnow() - timedelta(days=5)
    for supplier, warehouse in ((near, wh_a), (far, wh_b)):
        po = await _order(db_session, tid, supplier, product, warehouse_id=warehouse.id, created_by=manager.id)
        po.sent_at = recent
    db_session.add(m.UserStoreMembership(tenant_id=tid, user_id=manager.id, store_id=mine.id, is_active=True))
    await db_session.commit()

    limited = await auth_headers(ac, email="mgr@alpha.example.com", tenant_slug="alpha")
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    url = "/api/v1/purchasing/supplier-performance"

    def names(r):
        assert r.status_code == 200, r.text
        return sorted(s["name"] for s in r.json()["data"]["suppliers"])

    assert names(await ac.get(url, headers=admin)) == ["Far", "Near"]
    assert names(await ac.get(url, headers=limited)) == ["Near"]
    assert names(await ac.get(f"{url}?store_id={theirs.id}", headers=admin)) == ["Far"]
    assert (await ac.get(f"{url}?store_id={theirs.id}", headers=limited)).status_code in (403, 404)
    assert (await ac.get(f"{url}?store_id={foreign.id}", headers=admin)).status_code == 404
    assert names(await ac.get(f"{url}?supplier_id={far.id}", headers=limited)) == []
    beta = await auth_headers(ac, email="cashier@beta.example.com", tenant_slug="beta")
    assert (await ac.get(url, headers=beta)).status_code == 403
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(url, headers=cashier)).status_code == 403
    assert (await ac.get(url)).status_code in (401, 403)
