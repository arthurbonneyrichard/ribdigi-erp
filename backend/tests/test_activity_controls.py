"""Activity review alerts and approval limits."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app import controls
from app import models as m
from app.rbac import permissions_for_role
from tests.conftest import auth_headers
from tests.test_ledger_reconciliation_a1 import _admin


async def _count(db, model, tenant_id) -> int:
    await db.rollback()
    return (await db.execute(select(func.count()).select_from(model).where(model.tenant_id == tenant_id))).scalar_one()


async def _stock(ac, headers, db, seed, cost=100) -> str:
    product = seed["p1"]
    product.cost_price, product.selling_price = cost, cost * 2
    await db.commit()
    pid = product.id
    r = await ac.post("/api/v1/inventory/stock-in", headers=headers, json={"product_id": pid, "quantity": 50})
    assert r.status_code == 200, r.text
    return pid


@pytest.mark.asyncio
async def test_scan_flags_activity_once_and_review_is_recorded(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _stock(ac, headers, db_session, seed)
    loss = await ac.post(f"/api/v1/inventory/adjust/{pid}", headers=headers, json={"quantity": -5, "reason": "theft"})
    assert loss.status_code == 200, loss.text
    price = await ac.patch(f"/api/v1/products/{pid}", headers=headers, json={"selling_price": 20})
    assert price.status_code == 200, price.text

    first = await ac.post("/api/v1/controls/scan", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["created"] >= 2
    second = await ac.post("/api/v1/controls/scan", headers=headers)
    assert second.json()["data"]["created"] == 0

    items = (await ac.get("/api/v1/controls/alerts?status=open", headers=headers)).json()["data"]["items"]
    rules = {i["rule"] for i in items}
    assert {"stock_write_off", "price_change"} <= rules, rules
    assert "fraud" not in str(items).lower()
    alert = next(i for i in items if i["rule"] == "stock_write_off")
    assert alert["amount"] == 500

    # The person recorded on the alert cannot decide it.
    own = await ac.post(f"/api/v1/controls/alerts/{alert['id']}/decisions", headers=headers,
                        json={"action": "close_no_issue", "note": "Looks fine to me"})
    assert own.status_code == 403, own.text
    assert own.json()["detail"]["code"] == "CANNOT_REVIEW_OWN"

    await db_session.rollback()
    row = (await db_session.execute(select(m.ControlAlert).where(m.ControlAlert.id == alert["id"]))).scalar_one()
    row.subject_user_id = seed["admin1"].id
    await db_session.commit()
    started = await ac.post(f"/api/v1/controls/alerts/{alert['id']}/decisions", headers=headers,
                            json={"action": "start_review", "note": "Checking the count sheet"})
    assert started.status_code == 200, started.text
    closed = await ac.post(f"/api/v1/controls/alerts/{alert['id']}/decisions", headers=headers,
                           json={"action": "close_action_taken", "note": "Recounted and agreed with manager"})
    assert closed.status_code == 200, closed.text
    data = closed.json()["data"]
    assert data["status"] == "closed" and data["outcome"] == "close_action_taken"
    assert [d["action"] for d in data["decisions"]] == ["start_review", "close_action_taken"]
    again = await ac.post(f"/api/v1/controls/alerts/{alert['id']}/decisions", headers=headers,
                          json={"action": "close_no_issue", "note": "Second close"})
    assert again.status_code == 409
    junk = await ac.post(f"/api/v1/controls/alerts/{alert['id']}/decisions", headers=headers,
                         json={"action": "reopen", "note": "!!!"})
    assert junk.status_code == 400
    # A closed alert does not come back on the next scan.
    assert (await ac.post("/api/v1/controls/scan", headers=headers)).json()["data"]["created"] <= 1
    await db_session.rollback()
    assert (await db_session.execute(select(m.ControlAlert.status).where(
        m.ControlAlert.id == alert["id"]))).scalar_one() == "closed"
    assert await _count(db_session, m.ControlAlertDecision, tenant_id) == 2


@pytest.mark.asyncio
async def test_alerts_stay_inside_the_company_and_are_for_reviewers(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    foreign = m.ControlAlert(
        tenant_id=seed["t2"].id, rule="till_variance", dedupe_key="x", severity="high", status="open",
        title="Other company", detail="secret", occurred_at=seed["t2"].created_at)
    db_session.add(foreign)
    await db_session.commit()
    foreign_id = foreign.id
    listing = await ac.get("/api/v1/controls/alerts", headers=headers)
    assert "Other company" not in listing.text
    assert (await ac.get(f"/api/v1/controls/alerts/{foreign_id}", headers=headers)).status_code == 404
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/controls/alerts", headers=cashier)).status_code == 403
    assert (await ac.patch("/api/v1/controls/settings", headers=cashier,
                           json={"writeoff_limit": 1})).status_code == 403


@pytest.mark.asyncio
async def test_limits_block_others_but_not_administrators(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _stock(ac, headers, db_session, seed, cost=100)
    saved = await ac.patch("/api/v1/controls/settings", headers=headers,
                           json={"writeoff_limit": 150, "journal_limit": 1000})
    assert saved.status_code == 200, saved.text

    await db_session.rollback()
    manager = {"tenant_id": tenant_id, "sub": "u1", "role": "inventory_officer"}
    await controls.require_stock_write_off(db_session, manager, pid, 1)  # 100 is within 150
    with pytest.raises(Exception) as stopped:
        await controls.require_stock_write_off(db_session, manager, pid, 2)
    assert stopped.value.status_code == 403 and stopped.value.detail["code"] == "APPROVER_NEEDED"
    await controls.require_stock_write_off(db_session, {**manager, "role": "company_admin"}, pid, 40)
    with pytest.raises(Exception):
        await controls.require_within_limit(db_session, {**manager, "role": "accountant"}, "journal_limit", 5000, "journal entry")
    await ac.patch("/api/v1/controls/settings", headers=headers, json={"approver_roles": ["accountant"]})
    await db_session.rollback()
    await controls.require_within_limit(db_session, {**manager, "role": "accountant"}, "journal_limit", 5000, "journal entry")

    # Administrators are never blocked at the route, and changing limits is itself reviewable.
    r = await ac.post("/api/v1/inventory/stock-out", headers=headers,
                      json={"product_id": pid, "quantity": 5, "reference_type": "damage"})
    assert r.status_code == 200, r.text
    await ac.post("/api/v1/controls/scan", headers=headers)
    items = (await ac.get("/api/v1/controls/alerts", headers=headers)).json()["data"]["items"]
    assert "controls_changed" in {i["rule"] for i in items}
    bad = await ac.patch("/api/v1/controls/settings", headers=headers, json={"discount_pct": 500})
    assert bad.status_code == 422
    unknown = await ac.patch("/api/v1/controls/settings", headers=headers, json={"auto_punish": 1})
    assert unknown.status_code == 422


@pytest.mark.asyncio
async def test_limit_is_enforced_on_the_route_for_a_non_administrator(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _stock(ac, headers, db_session, seed, cost=100)
    db_session.add(m.ControlSetting(tenant_id=tenant_id, values={"writeoff_limit": 150}))
    user = (await db_session.execute(select(m.User).where(m.User.email == "cashier@alpha.example.com"))).scalar_one()
    user.role = "inventory_officer"
    user.permissions = permissions_for_role("inventory_officer")
    await db_session.commit()
    officer = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    before = await _count(db_session, m.StockMovement, tenant_id)
    r = await ac.post(f"/api/v1/inventory/adjust/{pid}", headers=officer, json={"quantity": -3, "reason": "damage"})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "APPROVER_NEEDED"
    assert await _count(db_session, m.StockMovement, tenant_id) == before
    small = await ac.post(f"/api/v1/inventory/adjust/{pid}", headers=officer, json={"quantity": -1, "reason": "damage"})
    assert small.status_code == 200, small.text


@pytest.mark.asyncio
async def test_refund_above_the_limit_leaves_nothing_behind(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _stock(ac, headers, db_session, seed, cost=10)
    db_session.add(m.ControlSetting(tenant_id=tenant_id, values={"refund_limit": 15}))
    await db_session.commit()
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    opened = await ac.post("/api/v1/pos/sessions/open", headers=cashier, json={"opening_cash": 100})
    assert opened.status_code == 200, opened.text
    sale = await ac.post("/api/v1/pos/sales", headers=cashier, json={
        "payment_method": "cash", "items": [{"product_id": pid, "quantity": 2, "unit_price": 20}]})
    assert sale.status_code == 200, sale.text
    sale_id = sale.json()["data"]["id"]
    movements = await _count(db_session, m.StockMovement, tenant_id)
    entries = await _count(db_session, m.JournalEntry, tenant_id)

    refused = await ac.post(f"/api/v1/pos/sales/{sale_id}/returns", headers=cashier,
                            json={"items": [{"product_id": pid, "quantity": 1}], "reason": "defective"})
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "APPROVER_NEEDED"
    assert await _count(db_session, m.SalesReturn, tenant_id) == 0
    assert await _count(db_session, m.StockMovement, tenant_id) == movements
    assert await _count(db_session, m.JournalEntry, tenant_id) == entries


@pytest.mark.asyncio
async def test_a_sole_reviewer_may_close_their_own_item_and_the_log_says_so(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    me = seed["super"].id
    db_session.add(m.ControlAlert(
        tenant_id=tenant_id, rule="price_change", dedupe_key="own", severity="medium", status="open",
        title="Own change", detail="x", subject_user_id=me, occurred_at=seed["t1"].created_at))
    await db_session.commit()
    others = (await db_session.execute(select(m.User).where(
        m.User.tenant_id == tenant_id, m.User.id != me,
        m.User.role.in_(("company_admin", "super_admin", "accountant"))))).scalars().all()
    for user in others:
        user.is_active = False
    await db_session.commit()
    alert_id = (await db_session.execute(select(m.ControlAlert.id).where(m.ControlAlert.dedupe_key == "own"))).scalar_one()
    done = await ac.post(f"/api/v1/controls/alerts/{alert_id}/decisions", headers=headers,
                         json={"action": "close_no_issue", "note": "Planned price update"})
    assert done.status_code == 200, done.text
    assert done.json()["data"]["decisions"][0]["self_review"] is True
