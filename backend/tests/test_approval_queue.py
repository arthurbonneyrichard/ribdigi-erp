"""Approval queue: actions above a company limit, decided by someone else."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app import approvals, pos_lock
from app import models as m
from app.rbac import permissions_for_role
from tests.conftest import auth_headers
from tests.test_activity_controls import _count, _stock
from tests.test_ledger_reconciliation_a1 import _admin

ASK = "/api/v1/approvals/requests"
CASHIER = "cashier@alpha.example.com"


async def _setup(client, db, *, role="inventory_officer", **limits):
    """A company with limits, an administrator, and a member of staff in the given role."""
    ac, seed = client
    admin = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _stock(ac, admin, db, seed, cost=100)
    db.add(m.ControlSetting(tenant_id=tenant_id, values=limits or {"writeoff_limit": 150}))
    user = (await db.execute(select(m.User).where(m.User.email == CASHIER))).scalar_one()
    user.role, user.permissions = role, permissions_for_role(role)
    user_id = user.id
    await db.commit()
    staff = await auth_headers(ac, email=CASHIER, tenant_slug="alpha")
    return ac, seed, admin, staff, user_id, pid, tenant_id


def _adjust(pid, quantity=-3, note="Dropped a crate"):
    return {"product_id": pid, "change": {"quantity": quantity, "reason": "damage"}, "note": note}


async def _stock_qty(db, pid) -> float:
    await db.rollback()
    return float((await db.execute(select(m.Product.stock_qty).where(m.Product.id == pid))).scalar_one())


async def _status(db, request_id) -> str:
    await db.rollback()
    return (await db.execute(
        select(m.ApprovalRequest.status).where(m.ApprovalRequest.id == request_id))).scalar_one()


async def _decide(ac, headers, request_id, action="approve", note="Checked the shelf"):
    return await ac.post(f"{ASK}/{request_id}/decision", headers=headers, json={"action": action, "note": note})


@pytest.mark.asyncio
async def test_write_off_waits_for_someone_else_and_is_entered_once(client, db_session):
    ac, seed, admin, officer, officer_id, pid, tenant_id = await _setup(client, db_session)
    before = await _stock_qty(db_session, pid)

    small = await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid, -1))
    assert small.status_code == 409 and small.json()["detail"]["code"] == "APPROVAL_NOT_NEEDED"
    asked = await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid))
    assert asked.status_code == 200, asked.text
    data = asked.json()["data"]
    assert data["status"] == "pending" and data["amount"] == 300 and data["can_decide"] is False
    again = await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid))
    assert again.json()["detail"]["code"] == "ALREADY_REQUESTED"
    assert await _stock_qty(db_session, pid) == before

    own = await _decide(ac, officer, data["id"])
    assert own.status_code == 403, own.text
    seen = (await ac.get(ASK, headers=admin)).json()["data"]
    assert seen["can_approve"] and [i["id"] for i in seen["items"] if i["can_decide"]] == [data["id"]]
    assert (await _decide(ac, admin, data["id"], note="!!!")).status_code == 400

    done = await _decide(ac, admin, data["id"])
    assert done.status_code == 200, done.text
    assert done.json()["data"]["status"] == "done"
    assert await _stock_qty(db_session, pid) == before - 3
    # Entered in the author's name; the approver is on the request and in the audit log.
    movement = (await db_session.execute(select(m.StockMovement).where(
        m.StockMovement.tenant_id == tenant_id, m.StockMovement.reason == "damage"))).scalar_one()
    assert movement.created_by == officer_id
    actions = (await db_session.execute(select(m.AuditLog.action).where(
        m.AuditLog.entity == "approval_request", m.AuditLog.entity_id == data["id"]))).scalars().all()
    assert sorted(actions) == ["approval_approved", "approval_requested"]
    twice = await _decide(ac, admin, data["id"])
    assert twice.status_code == 409, twice.text
    assert await _stock_qty(db_session, pid) == before - 3
    mine = (await ac.get(ASK, headers=officer)).json()["data"]["items"]
    assert mine[0]["status"] == "done" and mine[0]["result"] == "Stock adjusted"


@pytest.mark.asyncio
async def test_approver_roles_own_requests_and_other_companies(client, db_session):
    ac, seed, admin, officer, officer_id, pid, tenant_id = await _setup(client, db_session)
    request_id = (await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid))).json()["data"]["id"]

    manager = await auth_headers(ac, email=seed["mgr1"].email, tenant_slug="alpha")
    assert (await _decide(ac, manager, request_id)).status_code == 403
    assert (await ac.get(ASK, headers=manager)).json()["data"]["items"] == []

    # Making the author's own role an approver role never lets them decide their own request.
    saved = await ac.patch("/api/v1/controls/settings", headers=admin,
                           json={"approver_roles": ["inventory_officer", "store_manager"]})
    assert saved.status_code == 200, saved.text
    own = await _decide(ac, officer, request_id)
    assert own.status_code == 403 and "Someone else" in own.json()["detail"]["message"]

    beta = await auth_headers(ac, email="cashier@beta.example.com", tenant_slug="beta")
    assert (await _decide(ac, beta, request_id)).status_code == 404
    assert (await ac.get(ASK, headers=beta)).json()["data"]["items"] == []

    assert (await _decide(ac, manager, request_id, "reject", "Count it again first")).status_code == 200
    assert await _status(db_session, request_id) == "rejected"
    assert (await _decide(ac, manager, request_id)).status_code == 409


@pytest.mark.asyncio
async def test_an_approver_role_does_not_cover_work_the_person_may_not_do(client, db_session):
    ac, seed, admin, accountant, user_id, pid, tenant_id = await _setup(
        client, db_session, role="accountant", journal_limit=1000)
    await ac.patch("/api/v1/controls/settings", headers=admin, json={"approver_roles": ["store_manager"]})
    accounts = (await ac.get("/api/v1/accounting/accounts", headers=admin)).json()["data"]
    codes = {a["account_type"]: a["code"] for a in accounts if a["is_active"]}
    entry = {"description": "Large accrual", "lines": [
        {"account_code": codes["expense"], "debit": 5000, "credit": 0},
        {"account_code": codes["asset"], "debit": 0, "credit": 5000}]}
    asked = await ac.post(f"{ASK}/journal", headers=accountant, json={"entry": entry, "note": "Month end"})
    assert asked.status_code == 200, asked.text
    request_id = asked.json()["data"]["id"]
    # A store manager may read accounts but not write them, so the listed role is not enough.
    manager = await auth_headers(ac, email=seed["mgr1"].email, tenant_slug="alpha")
    refused = await _decide(ac, manager, request_id)
    assert refused.status_code == 403 and "permission" in refused.json()["detail"]["message"], refused.text
    assert (await ac.get(ASK, headers=manager)).json()["data"]["items"] == []
    assert await _status(db_session, request_id) == "pending"
    told = (await db_session.execute(select(m.Notification.user_id).where(
        m.Notification.entity_id == request_id))).scalars().all()
    assert seed["mgr1"].id not in told


@pytest.mark.asyncio
async def test_signed_in_account_behind_a_till_cashier_cannot_decide(client, db_session):
    ac, seed, admin, officer, officer_id, pid, tenant_id = await _setup(client, db_session)
    boss = seed["mgr1"].id
    row = m.ApprovalRequest(tenant_id=tenant_id, kind="till_refund", requested_by=officer_id, requested_login=boss)
    claims = {"tenant_id": tenant_id, "sub": boss, "role": "company_admin"}
    why = await approvals._may_decide(db_session, claims, row, {"approver_roles": []})
    assert why and "Someone else" in why

    path = "/api/v1/approvals/requests/x/decision"
    assert not pos_lock.till_only_path_allowed("POST", path)
    for write in ("/api/v1/pos/sales/x/returns/approval-request", "/api/v1/pos/return-requests/x/give",
                  "/api/v1/pos/return-requests/x/cancel"):
        assert pos_lock.till_only_path_allowed("POST", write)
        assert any(p.match(write) for p in pos_lock._LOCKED_WRITES), write


@pytest.mark.asyncio
async def test_approval_checks_the_author_again_and_failures_leave_it_waiting(client, db_session):
    ac, seed, admin, officer, officer_id, pid, tenant_id = await _setup(client, db_session)
    request_id = (await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid))).json()["data"]["id"]
    before = await _stock_qty(db_session, pid)

    user = await db_session.get(m.User, officer_id)
    user.is_active = False
    await db_session.commit()
    gone = await _decide(ac, admin, request_id)
    assert gone.status_code == 409 and gone.json()["detail"]["code"] == "AUTHOR_NOT_ACTIVE", gone.text
    assert await _status(db_session, request_id) == "pending"

    user = await db_session.get(m.User, officer_id)
    user.is_active, user.role, user.permissions = True, "cashier", permissions_for_role("cashier")
    await db_session.commit()
    lost = await _decide(ac, admin, request_id)
    assert lost.status_code == 403, lost.text
    assert await _status(db_session, request_id) == "pending"
    assert await _stock_qty(db_session, pid) == before

    user = await db_session.get(m.User, officer_id)
    user.role, user.permissions = "inventory_officer", permissions_for_role("inventory_officer")
    await db_session.commit()
    # Stock that has gone in the meantime is refused by the stock rules, not forced through.
    out = await ac.post(f"{ASK}/stock-out", headers=officer, json={
        "change": {"product_id": pid, "quantity": 40, "reference_type": "damage"}, "note": "Flood damage"})
    assert out.status_code == 200, out.text
    big = out.json()["data"]["id"]
    product = await db_session.get(m.Product, pid)
    product.stock_qty = 1
    await db_session.commit()
    short = await _decide(ac, admin, big)
    assert short.status_code in (400, 409), short.text
    assert await _status(db_session, big) == "pending"
    assert await _stock_qty(db_session, pid) == 1


@pytest.mark.asyncio
async def test_expired_and_cancelled_requests_cannot_be_approved(client, db_session):
    ac, seed, admin, officer, officer_id, pid, tenant_id = await _setup(client, db_session)
    first = (await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid))).json()["data"]["id"]
    assert (await ac.post(f"{ASK}/{first}/cancel", headers=admin)).status_code == 404
    assert (await ac.post(f"{ASK}/{first}/cancel", headers=officer)).status_code == 200
    assert (await _decide(ac, admin, first)).status_code == 409
    second = (await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid))).json()["data"]["id"]
    await db_session.rollback()
    row = await db_session.get(m.ApprovalRequest, second)
    row.expires_at = datetime.utcnow() - timedelta(minutes=1)
    await db_session.commit()
    late = await _decide(ac, admin, second)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "REQUEST_NOT_OPEN"
    listed = (await ac.get(ASK, headers=officer)).json()["data"]["items"]
    assert {i["status"] for i in listed} == {"cancelled", "expired"}


@pytest.mark.asyncio
async def test_journal_is_posted_on_approval_and_a_closed_period_keeps_it_waiting(client, db_session):
    ac, seed, admin, accountant, user_id, pid, tenant_id = await _setup(
        client, db_session, role="accountant", journal_limit=1000)
    accounts = (await ac.get("/api/v1/accounting/accounts", headers=admin)).json()["data"]
    codes = {a["account_type"]: a["code"] for a in accounts if a["is_active"]}
    entry = {"description": "Year end accrual", "lines": [
        {"account_code": codes["expense"], "debit": 5000, "credit": 0},
        {"account_code": codes["asset"], "debit": 0, "credit": 5000}]}
    direct = await ac.post("/api/v1/accounting/journal-entries", headers=accountant, json=entry)
    assert direct.status_code == 403 and direct.json()["detail"]["code"] == "APPROVER_NEEDED", direct.text
    lopsided = {**entry, "lines": [entry["lines"][0], {"account_code": codes["asset"], "debit": 0, "credit": 1}]}
    assert (await ac.post(f"{ASK}/journal", headers=accountant,
                          json={"entry": lopsided, "note": "Accrual"})).status_code == 400
    asked = await ac.post(f"{ASK}/journal", headers=accountant, json={"entry": entry, "note": "Auditor asked"})
    assert asked.status_code == 200, asked.text
    request_id = asked.json()["data"]["id"]
    facts = asked.json()["data"]["facts"]
    assert facts[0].startswith(f"Debit 5,000.00 {codes['expense']} "), facts
    count = await _count(db_session, m.JournalEntry, tenant_id)

    today = datetime.utcnow().date().isoformat()
    closed = await ac.post("/api/v1/accounting/period/close", headers=admin,
                           json={"through_date": today, "reason": "Month closed"})
    assert closed.status_code == 200, closed.text
    refused = await _decide(ac, admin, request_id)
    assert refused.status_code in (400, 409), refused.text
    assert "closed" in refused.text.lower(), refused.text
    assert await _status(db_session, request_id) == "pending"
    assert await _count(db_session, m.JournalEntry, tenant_id) == count
    assert (await ac.post("/api/v1/accounting/period/reopen", headers=admin,
                          json={"reason": "Late accrual"})).status_code == 200

    done = await _decide(ac, admin, request_id)
    assert done.status_code == 200, done.text
    assert done.json()["data"]["result"].startswith("Journal ")
    assert await _count(db_session, m.JournalEntry, tenant_id) == count + 1


@pytest.mark.asyncio
async def test_till_refund_money_leaves_only_when_the_cashier_gives_it(client, db_session):
    ac, seed, admin, cashier, cashier_id, pid, tenant_id = await _setup(
        client, db_session, role="cashier", refund_limit=15)
    opened = await ac.post("/api/v1/pos/sessions/open", headers=cashier, json={"opening_cash": 100})
    assert opened.status_code == 200, opened.text
    shift = opened.json()["data"].get("session_id") or opened.json()["data"]["id"]
    sale = await ac.post("/api/v1/pos/sales", headers=cashier, json={
        "payment_method": "cash", "items": [{"product_id": pid, "quantity": 2, "unit_price": 20}]})
    assert sale.status_code == 200, sale.text
    sale_id = sale.json()["data"]["id"]
    refund = {"items": [{"product_id": pid, "quantity": 1}], "reason": "defective"}

    asked = await ac.post(f"/api/v1/pos/sales/{sale_id}/returns/approval-request", headers=cashier,
                          json={"refund": refund, "note": "Customer at the counter"})
    assert asked.status_code == 200, asked.text
    request_id = asked.json()["data"]["id"]
    give = f"/api/v1/pos/return-requests/{request_id}/give"
    assert (await ac.post(give, headers=cashier)).status_code == 409  # not yet approved

    approved = await _decide(ac, admin, request_id)
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "approved"
    assert await _count(db_session, m.SalesReturn, tenant_id) == 0
    assert (await ac.post(give, headers=admin)).status_code == 404  # only the cashier who asked

    closed = await ac.post(f"/api/v1/pos/sessions/{shift}/close", headers=cashier, json={"actual_cash": 100})
    assert closed.status_code == 200, closed.text
    no_shift = await ac.post(give, headers=cashier)
    assert no_shift.status_code == 409, no_shift.text
    assert await _status(db_session, request_id) == "approved"

    assert (await ac.post("/api/v1/pos/sessions/open", headers=cashier,
                          json={"opening_cash": 100})).status_code == 200
    given = await ac.post(give, headers=cashier)
    assert given.status_code == 200, given.text
    assert given.json()["data"]["refunded_amount"] > 15
    assert given.json()["data"]["session"]["cash_out"] > 15
    assert (await ac.post(give, headers=cashier)).status_code == 409
    assert await _count(db_session, m.SalesReturn, tenant_id) == 1
    listed = (await ac.get("/api/v1/pos/return-requests", headers=cashier)).json()["data"]["items"]
    assert listed[0]["status"] == "done" and listed[0]["can_give"] is False


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs Postgres")
@pytest.mark.asyncio
async def test_two_approvals_at_once_enter_it_once(client, db_session):
    ac, seed, admin, officer, officer_id, pid, tenant_id = await _setup(client, db_session)
    request_id = (await ac.post(f"{ASK}/stock-adjust", headers=officer, json=_adjust(pid))).json()["data"]["id"]
    before = await _stock_qty(db_session, pid)
    results = await asyncio.wait_for(
        asyncio.gather(*[_decide(ac, admin, request_id) for _ in range(2)]), timeout=120)
    assert sorted(r.status_code for r in results) == [200, 409], [r.text[:200] for r in results]
    assert await _stock_qty(db_session, pid) == before - 3
    await db_session.rollback()
    assert (await db_session.execute(select(func.count()).select_from(m.StockMovement).where(
        m.StockMovement.tenant_id == tenant_id, m.StockMovement.reason == "damage"))).scalar_one() == 1
