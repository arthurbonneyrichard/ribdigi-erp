"""Bakery production orders: plan, ingredient check, bake with real yield, labour cost, quality, report."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from app import models as m
from app.security import hash_password, permissions_for_role
from tests.conftest import auth_headers
from tests.test_bakery_desk import _bread, _owner, _stock


@pytest.mark.asyncio
async def test_plan_start_complete_report(client, db_session):
    ac, seed = client
    h = await _owner(ac, seed, db_session)
    flour, loaf, recipe = await _bread(ac, h, db_session, seed, flour_stock=100)

    plan = await ac.post(
        "/api/v1/bakery/production", headers=h,
        json={"recipe_id": recipe["id"], "batches": 3, "planned_date": date.today().isoformat()},
    )
    assert plan.status_code == 200, plan.text
    order = plan.json()["data"]
    assert order["status"] == "planned" and order["planned_qty"] == 30
    assert order["needs"][0]["need"] == 6 and order["can_start"] is True
    oid = order["id"]

    started = await ac.post(f"/api/v1/bakery/production/{oid}/start", headers=h)
    assert started.status_code == 200, started.text
    assert started.json()["data"]["status"] == "in_progress"
    assert (await ac.post(f"/api/v1/bakery/production/{oid}/start", headers=h)).status_code == 409

    # Failed quality check needs a reason; nothing was baked by the refused call.
    bad = await ac.post(
        f"/api/v1/bakery/production/{oid}/complete", headers=h, json={"actual_qty": 27, "qc_status": "failed"}
    )
    assert bad.status_code == 422
    assert await _stock(db_session, loaf) == 0

    done = await ac.post(
        f"/api/v1/bakery/production/{oid}/complete", headers=h,
        json={"actual_qty": 27, "labour_minutes": 90, "labour_rate_per_hour": 20, "qc_status": "passed"},
    )
    assert done.status_code == 200, done.text
    d = done.json()["data"]
    assert d["status"] == "completed" and d["actual_qty"] == 27
    assert d["yield_pct"] == 90.0
    assert d["ingredient_cost"] == 30.0  # 6 kg flour at 5
    assert d["labour_cost"] == 30.0  # 1.5 h at 20
    assert d["full_unit_cost"] == pytest.approx(60 / 27, abs=0.01)
    assert d["batch_id"]
    assert await _stock(db_session, loaf) == 27  # real yield, not planned
    assert await _stock(db_session, flour) == 94
    assert (await ac.post(f"/api/v1/bakery/production/{oid}/complete", headers=h, json={})).status_code == 409
    assert (await ac.post(f"/api/v1/bakery/production/{oid}/cancel", headers=h, json={"reason": "no longer"})).status_code == 409

    rep = await ac.get("/api/v1/bakery/production/report", headers=h)
    assert rep.status_code == 200, rep.text
    item = rep.json()["data"]["items"][0]
    assert item["orders"] == 1 and item["actual_qty"] == 27 and item["yield_pct"] == 90.0
    assert item["labour_cost"] == 30.0


@pytest.mark.asyncio
async def test_shortage_blocks_start_and_cancel_needs_reason(client, db_session):
    ac, seed = client
    h = await _owner(ac, seed, db_session)
    flour, loaf, recipe = await _bread(ac, h, db_session, seed, flour_stock=1)
    o = (await ac.post("/api/v1/bakery/production", headers=h, json={"recipe_id": recipe["id"], "batches": 2})).json()["data"]
    assert o["can_start"] is False and o["needs"][0]["short"] == 3
    r = await ac.post(f"/api/v1/bakery/production/{o['id']}/start", headers=h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "INGREDIENT_SHORT"
    # Completing without enough stock refuses and bakes nothing.
    assert (await ac.post(f"/api/v1/bakery/production/{o['id']}/complete", headers=h, json={})).status_code == 409
    assert await _stock(db_session, loaf) == 0
    assert (await ac.post(f"/api/v1/bakery/production/{o['id']}/cancel", headers=h, json={"reason": "!!!"})).status_code == 400
    c = await ac.post(f"/api/v1/bakery/production/{o['id']}/cancel", headers=h, json={"reason": "Flour delivery late"})
    assert c.status_code == 200 and c.json()["data"]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_baker_sees_no_costs_cashier_blocked_and_tenant_isolated(client, db_session):
    ac, seed = client
    h = await _owner(ac, seed, db_session)
    flour, loaf, recipe = await _bread(ac, h, db_session, seed)
    email = f"baker-{uuid4().hex[:6]}@alpha.example.com"
    for role, mail in (("bakery_baker", email), ("bakery_cashier", "c-" + email)):
        db_session.add(
            m.User(
                tenant_id=seed["t1"].id, email=mail, full_name="Staff", password_hash=hash_password("SecurePass123!"),
                role=role, email_verified=True, permissions=permissions_for_role(role),
            )
        )
    await db_session.commit()
    baker = await auth_headers(ac, email=email, tenant_slug="alpha")
    cashier = await auth_headers(ac, email="c-" + email, tenant_slug="alpha")

    o = await ac.post("/api/v1/bakery/production", headers=baker, json={"recipe_id": recipe["id"], "batches": 1})
    assert o.status_code == 200, o.text
    data = o.json()["data"]
    assert "ingredient_cost" not in data and "cost" not in data["needs"][0]
    assert (await ac.get("/api/v1/bakery/production", headers=cashier)).status_code == 403
    # Unknown recipe from another tenant / junk id.
    assert (await ac.post("/api/v1/bakery/production", headers=h, json={"recipe_id": str(uuid4())})).status_code == 404
    assert (await ac.get("/api/v1/bakery/production/not-a-uuid", headers=h)).status_code == 422
    assert (await ac.post("/api/v1/bakery/production", headers=h, json={"recipe_id": recipe["id"], "x": 1})).status_code == 422


@pytest.mark.asyncio
async def test_suggestions_from_same_weekday_sales(client, db_session):
    from datetime import datetime, timedelta

    ac, seed = client
    h = await _owner(ac, seed, db_session)
    flour, loaf, recipe = await _bread(ac, h, db_session, seed, flour_stock=100)
    target = date.today() + timedelta(days=1)
    tenant_id = seed["t1"].id
    # 14 and 7 days before the target are the same weekday; 3 days before is not.
    for days_back, qty, refunded in ((7, 25, 0), (14, 15, 0), (3, 99, 0), (21, 10, 4)):
        sale = m.BakerySale(
            tenant_id=tenant_id, sale_number=f"S{days_back}", payment_method="cash", status="completed",
            created_at=datetime.combine(target - timedelta(days=days_back), datetime.min.time()) + timedelta(hours=10),
        )
        db_session.add(sale)
        await db_session.flush()
        db_session.add(m.BakerySaleLine(
            tenant_id=tenant_id, sale_id=sale.id, product_id=loaf.id, name="Loaf", quantity=qty, refunded_qty=refunded,
        ))
    await db_session.commit()

    res = await ac.get(f"/api/v1/bakery/production/suggestions?date={target.isoformat()}&weeks=4", headers=h)
    assert res.status_code == 200, res.text
    item = next(i for i in res.json()["data"]["items"] if i["recipe_id"] == recipe["id"])
    # (25 + 15 + (10 - 4)) / 4 weeks = 11.5 a day; yield 10 per batch -> 2 batches.
    assert item["average_sold"] == 11.5 and item["suggested_batches"] == 2

    # Planning one batch for that day lowers the suggestion.
    await ac.post("/api/v1/bakery/production", headers=h,
                  json={"recipe_id": recipe["id"], "batches": 1, "planned_date": target.isoformat()})
    again = await ac.get(f"/api/v1/bakery/production/suggestions?date={target.isoformat()}&weeks=4", headers=h)
    item = next(i for i in again.json()["data"]["items"] if i["recipe_id"] == recipe["id"])
    assert item["already_planned"] == 10 and item["suggested_batches"] == 1

    assert (await ac.get("/api/v1/bakery/production/suggestions?weeks=0", headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_oven_schedule_and_batch_sheet(client, db_session):
    ac, seed = client
    h = await _owner(ac, seed, db_session)
    _, _, recipe = await _bread(ac, h, db_session, seed, flour_stock=100)
    day = date.today().isoformat()

    async def plan():
        r = await ac.post("/api/v1/bakery/production", headers=h, json={"recipe_id": recipe["id"], "batches": 2, "planned_date": day})
        return r.json()["data"]["id"]

    a, b = await plan(), await plan()
    ok = await ac.patch(f"/api/v1/bakery/production/{a}/schedule", headers=h,
                        json={"oven": "Deck 1", "start_at": f"{day}T05:00", "minutes": 45})
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["oven_end_at"].endswith("05:45:00")

    # Overlap in the same oven (any letter case) is refused; the next free slot and another oven are fine.
    clash = await ac.patch(f"/api/v1/bakery/production/{b}/schedule", headers=h,
                           json={"oven": "deck 1", "start_at": f"{day}T05:30", "minutes": 30})
    assert clash.status_code == 409 and "Deck 1" in clash.text
    assert (await ac.patch(f"/api/v1/bakery/production/{b}/schedule", headers=h,
                           json={"oven": "Deck 1", "start_at": f"{day}T05:45", "minutes": 30})).status_code == 200
    assert (await ac.patch(f"/api/v1/bakery/production/{b}/schedule", headers=h,
                           json={"oven": "Deck 1", "start_at": f"{day}T05:00", "minutes": 0})).status_code == 422

    c = await plan()
    board = (await ac.get(f"/api/v1/bakery/production/oven-schedule?date={day}", headers=h)).json()["data"]
    assert [x["oven"] for x in board["ovens"]] == ["Deck 1"]
    assert [x["id"] for x in board["ovens"][0]["bakes"]] == [a, b]
    assert [x["id"] for x in board["unscheduled"]] == [c]

    sheet = await ac.get(f"/api/v1/bakery/production/{a}/sheet", headers=h)
    assert sheet.status_code == 200 and "Weigh out" in sheet.text and "Deck 1" in sheet.text and "05:00" in sheet.text
    assert "cost" not in sheet.text.lower()

    await ac.post(f"/api/v1/bakery/production/{c}/cancel", headers=h, json={"reason": "not needed"})
    assert (await ac.patch(f"/api/v1/bakery/production/{c}/schedule", headers=h,
                           json={"oven": "Deck 2", "start_at": f"{day}T06:00", "minutes": 30})).status_code == 409
