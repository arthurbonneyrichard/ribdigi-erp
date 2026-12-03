"""Automation rules: validation, triggers, one summary per change, cooldown, failure handling, isolation."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import automation as svc
from app import models as m
from app.security import hash_password, permissions_for_role
from tests.conftest import auth_headers

RULES = "/api/v1/automation/rules"


async def _admin(ac):
    return await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")


async def _notes(db_session, tenant_id, entity_id):
    return (
        await db_session.execute(
            select(m.Notification).where(m.Notification.tenant_id == tenant_id, m.Notification.entity_id == entity_id)
        )
    ).scalars().all()


@pytest.mark.asyncio
async def test_rule_validation_and_permissions(client):
    ac, seed = client
    admin = await _admin(ac)
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    good = {"name": "Low stock alert", "trigger": "low_stock", "recipient_roles": ["store_manager"]}

    assert (await ac.get(RULES, headers=cashier)).status_code == 403
    assert (await ac.post(RULES, headers=cashier, json=good)).status_code == 403
    assert (await ac.post(RULES, headers=admin, json={**good, "trigger": "nope"})).status_code == 422
    assert (await ac.post(RULES, headers=admin, json={**good, "name": "!!!"})).status_code == 400
    assert (await ac.post(RULES, headers=admin, json={**good, "recipient_roles": ["platform_owner"]})).status_code == 422
    assert (await ac.post(RULES, headers=admin, json={**good, "extra": 1})).status_code == 422
    assert (await ac.post(RULES, headers=admin, json={**good, "params": {"days": 5}})).status_code == 422  # not for low_stock
    exp = {"name": "Expiry", "trigger": "expiring_batches", "recipient_roles": ["company_admin"]}
    assert (await ac.post(RULES, headers=admin, json={**exp, "params": {"days": 0}})).status_code == 422
    assert (await ac.post(RULES, headers=admin, json={**exp, "params": {"days": "x"}})).status_code == 422

    made = await ac.post(RULES, headers=admin, json={**exp, "params": {"days": 14}})
    assert made.status_code == 200, made.text
    assert made.json()["data"]["params"] == {"days": 14}
    trig = await ac.get("/api/v1/automation/triggers", headers=admin)
    assert {t["trigger"] for t in trig.json()["data"]} == set(svc.TRIGGERS)


@pytest.mark.asyncio
async def test_low_stock_rule_notifies_once_then_respects_cooldown(client, db_session):
    ac, seed = client
    admin = await _admin(ac)
    p = await db_session.get(m.Product, seed["p1"].id)
    p.reorder_level, p.stock_qty = 20, 3
    await db_session.commit()

    r = await ac.post(RULES, headers=admin, json={"name": "Reorder alert", "trigger": "low_stock",
                                                  "recipient_roles": ["store_manager"], "cooldown_hours": 6})
    rid = r.json()["data"]["id"]

    # Preview shows the match and sends nothing, and does not use up the cooldown.
    prev = await ac.post(f"{RULES}/{rid}/run?preview=true", headers=admin)
    assert prev.json()["data"]["status"] == "preview" and prev.json()["data"]["matched_count"] == 1
    assert await _notes(db_session, seed["t1"].id, rid) == []

    first = await ac.post(f"{RULES}/{rid}/run", headers=admin)
    assert first.json()["data"]["status"] == "notified", first.text
    assert "Alpha Widget" in first.json()["data"]["summary"]
    again = await ac.post(f"{RULES}/{rid}/run", headers=admin)
    assert again.json()["data"]["status"] == "unchanged"  # duplicate protection
    assert len(await _notes(db_session, seed["t1"].id, rid)) == 1

    # A new product falling below its level changes the set, so it is announced again.
    p2 = m.Product(tenant_id=seed["t1"].id, name="Second Widget", sku="A-2", cost_price=1, selling_price=2,
                   stock_qty=1, reorder_level=5)
    db_session.add(p2)
    await db_session.commit()
    third = await ac.post(f"{RULES}/{rid}/run", headers=admin)
    assert third.json()["data"]["status"] == "notified" and third.json()["data"]["matched_count"] == 2

    # Recovery clears the memory, so a later recurrence is announced.
    p.stock_qty, p2.stock_qty = 100, 100
    await db_session.commit()
    assert (await ac.post(f"{RULES}/{rid}/run", headers=admin)).json()["data"]["status"] == "nothing"
    p.stock_qty = 1
    await db_session.commit()
    assert (await ac.post(f"{RULES}/{rid}/run", headers=admin)).json()["data"]["status"] == "notified"

    runs = (await ac.get(f"/api/v1/automation/runs?rule_id={rid}", headers=admin)).json()["data"]
    assert [x["status"] for x in reversed(runs)] == ["preview", "notified", "unchanged", "notified", "nothing", "notified"]


@pytest.mark.asyncio
async def test_other_triggers_and_scheduled_runner(client, db_session):
    ac, seed = client
    admin = await _admin(ac)
    now = datetime.utcnow()
    db_session.add_all([
        m.ProductBatch(tenant_id=seed["t1"].id, product_id=seed["p1"].id, batch_number="LOT-9",
                       expiry_date=now + timedelta(days=5), quantity=4),
        m.Expense(tenant_id=seed["t1"].id, category="Fuel", description="x", amount=50, status="pending",
                  created_at=now - timedelta(hours=48)),
    ])
    await db_session.commit()
    ids = {}
    for name, trig, params in (("Expiry", "expiring_batches", {"days": 10}),
                               ("Approvals", "pending_expense_approvals", {"hours": 24}),
                               ("Debtors", "overdue_receivables", {"days_overdue": 1})):
        r = await ac.post(RULES, headers=admin, json={"name": name, "trigger": trig, "params": params,
                                                      "recipient_roles": ["company_admin"]})
        assert r.status_code == 200, r.text
        ids[trig] = r.json()["data"]["id"]

    out = await svc.run_due_rules(db_session, seed["t1"].id)
    await db_session.commit()
    assert out["rules"] == 3 and out["failed"] == 0 and out["notified"] >= 2
    assert len(await _notes(db_session, seed["t1"].id, ids["expiring_batches"])) == 1
    assert len(await _notes(db_session, seed["t1"].id, ids["pending_expense_approvals"])) == 1
    # Running again right away announces nothing new.
    again = await svc.run_due_rules(db_session, seed["t1"].id)
    assert again["notified"] == 0


@pytest.mark.asyncio
async def test_failing_rule_switches_itself_off_and_is_logged(client, db_session, monkeypatch):
    ac, seed = client
    admin = await _admin(ac)
    r = await ac.post(RULES, headers=admin, json={"name": "Breaks", "trigger": "low_stock", "recipient_roles": ["company_admin"]})
    rid = r.json()["data"]["id"]

    async def boom(*a, **k):
        raise RuntimeError("secret internal detail")

    monkeypatch.setitem(svc.EVALUATORS, "low_stock", boom)
    for _ in range(svc.MAX_FAILURES):
        res = (await ac.post(f"{RULES}/{rid}/run", headers=admin)).json()["data"]
        assert res["status"] == "failed" and "secret" not in (res["error"] or "")
    rule = [x for x in (await ac.get(RULES, headers=admin)).json()["data"] if x["id"] == rid][0]
    assert rule["is_active"] is False and rule["consecutive_failures"] == svc.MAX_FAILURES
    # The scheduler skips it; re-enabling resets the counter.
    assert (await svc.run_due_rules(db_session, seed["t1"].id))["rules"] == 0
    back = await ac.patch(f"{RULES}/{rid}", headers=admin, json={"is_active": True})
    assert back.json()["data"]["is_active"] is True and back.json()["data"]["consecutive_failures"] == 0


@pytest.mark.asyncio
async def test_rules_are_company_scoped(client, db_session):
    ac, seed = client
    admin = await _admin(ac)
    r = await ac.post(RULES, headers=admin, json={"name": "Mine", "trigger": "low_stock", "recipient_roles": ["company_admin"]})
    rid = r.json()["data"]["id"]
    db_session.add(m.User(tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
                          password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
                          permissions=permissions_for_role("company_admin"), totp_enabled=False))
    await db_session.commit()
    other = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")
    assert (await ac.get(RULES, headers=other)).json()["data"] == []
    assert (await ac.patch(f"{RULES}/{rid}", headers=other, json={"is_active": False})).status_code == 404
    assert (await ac.post(f"{RULES}/{rid}/run", headers=other)).status_code == 404
    assert (await ac.delete(f"{RULES}/{rid}", headers=other)).status_code == 404
    assert (await ac.get(f"/api/v1/automation/runs?rule_id={rid}", headers=other)).json()["data"] == []
    assert (await ac.delete(f"{RULES}/{rid}", headers=admin)).status_code == 200
    assert (await ac.get(RULES, headers=admin)).json()["data"] == []
