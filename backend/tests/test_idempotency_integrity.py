"""Retry keys never book twice; the books health check finds damage and changes nothing."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from sqlalchemy import func, select

from app import idempotency
from app import models as m
from tests.test_ledger_reconciliation_a1 import _admin, _assert_books_reconcile

_needs_pg = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs Postgres")


async def _count(db, model, tenant_id, *where) -> int:
    await db.rollback()
    return (
        await db.execute(select(func.count()).select_from(model).where(model.tenant_id == tenant_id, *where))
    ).scalar_one()


async def _customer(ac, headers) -> str:
    r = await ac.post("/api/v1/customers", headers=headers, json={"name": "Retry Buyer", "credit_limit": 100000})
    assert r.status_code == 200, r.text
    return r.json()["data"]["id"]


async def _posted_invoice(ac, headers, db, seed) -> tuple[str, str]:
    product = seed["p1"]
    product.cost_price, product.selling_price = 4, 10
    await db.commit()
    pid = product.id
    assert (await ac.post("/api/v1/inventory/stock-in", headers=headers,
                          json={"product_id": pid, "quantity": 50})).status_code == 200
    customer_id = await _customer(ac, headers)
    inv = await ac.post("/api/v1/sales/invoices", headers=headers, json={
        "customer_id": customer_id, "items": [{"product_id": pid, "quantity": 5, "unit_price": 10}]})
    assert inv.status_code == 200, inv.text
    invoice_id = inv.json()["data"]["id"]
    posted = await ac.post(f"/api/v1/sales/invoices/{invoice_id}/post", headers=headers)
    assert posted.status_code == 200, posted.text
    return customer_id, invoice_id


def _key() -> str:
    return f"test-{uuid.uuid4()}"


@pytest.mark.asyncio
async def test_retried_payment_books_once_and_replays_the_answer(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = seed["p1"].id
    customer_id, invoice_id = await _posted_invoice(ac, headers, db_session, seed)
    keyed = {**headers, "Idempotency-Key": _key()}
    body = {"customer_id": customer_id, "sales_invoice_id": invoice_id, "amount": 20, "payment_method": "cash"}

    first = await ac.post("/api/v1/sales/payments", headers=keyed, json=body)
    assert first.status_code == 200, first.text
    again = await ac.post("/api/v1/sales/payments", headers=keyed, json=body)
    assert again.status_code == 200, again.text
    assert again.json()["idempotent_replay"] is True
    assert again.json()["data"] == first.json()["data"]
    assert await _count(db_session, m.CustomerPayment, tenant_id) == 1
    await _assert_books_reconcile(db_session, tenant_id)

    changed = await ac.post("/api/v1/sales/payments", headers=keyed, json={**body, "amount": 21})
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    # The same key on another action is a different request too.
    other = await ac.post("/api/v1/inventory/stock-in", headers=keyed,
                          json={"product_id": pid, "quantity": 1})
    assert other.status_code == 409
    assert await _count(db_session, m.CustomerPayment, tenant_id) == 1


@pytest.mark.asyncio
async def test_without_a_key_nothing_changes_and_bad_keys_are_refused(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = seed["p1"].id
    for _ in range(2):
        r = await ac.post("/api/v1/inventory/stock-in", headers=headers, json={"product_id": pid, "quantity": 3})
        assert r.status_code == 200, r.text
    assert await _count(db_session, m.StockMovement, tenant_id, m.StockMovement.movement_type == "stock_in") == 2
    assert await _count(db_session, m.IdempotencyRecord, tenant_id) == 0
    bad = await ac.post("/api/v1/inventory/stock-in", headers={**headers, "Idempotency-Key": "short"},
                        json={"product_id": pid, "quantity": 3})
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_rejected_request_keeps_no_key_so_it_can_be_corrected(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    keyed = {**headers, "Idempotency-Key": _key()}
    pid = seed["p1"].id
    r = await ac.post("/api/v1/inventory/stock-out", headers=keyed,
                      json={"product_id": pid, "quantity": 100000, "reference_type": "damage"})
    assert r.status_code >= 400, r.text
    await db_session.rollback()
    rows = (await db_session.execute(select(m.IdempotencyRecord).where(
        m.IdempotencyRecord.tenant_id == tenant_id))).scalars().all()
    # Either nothing was saved (retry allowed) or it is flagged for a person to check; never "done".
    assert all(x.status == idempotency.UNCONFIRMED for x in rows), [x.status for x in rows]


@pytest.mark.asyncio
async def test_same_key_in_another_company_is_independent(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    db_session.add(m.IdempotencyRecord(
        tenant_id=seed["t2"].id, key="shared-key-0001", route="/inventory/stock-in",
        request_hash="x" * 64, status="done", response={"success": True, "data": {"secret": 1}}))
    await db_session.commit()
    r = await ac.post("/api/v1/inventory/stock-in", headers={**headers, "Idempotency-Key": "shared-key-0001"},
                      json={"product_id": seed["p1"].id, "quantity": 2})
    assert r.status_code == 200, r.text
    assert "idempotent_replay" not in r.json()
    assert "secret" not in r.text


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_requests_with_one_key_book_once(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    customer_id, invoice_id = await _posted_invoice(ac, headers, db_session, seed)
    keyed = {**headers, "Idempotency-Key": _key()}
    body = {"customer_id": customer_id, "sales_invoice_id": invoice_id, "amount": 20, "payment_method": "cash"}
    results = await asyncio.gather(*[ac.post("/api/v1/sales/payments", headers=keyed, json=body) for _ in range(5)])
    assert all(r.status_code in (200, 409) for r in results), [(r.status_code, r.text[:200]) for r in results]
    assert any(r.status_code == 200 for r in results)
    assert await _count(db_session, m.CustomerPayment, tenant_id) == 1
    await _assert_books_reconcile(db_session, tenant_id)


@pytest.mark.asyncio
async def test_health_check_is_clean_after_normal_trading_then_finds_damage(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    customer_id, invoice_id = await _posted_invoice(ac, headers, db_session, seed)
    pay = await ac.post("/api/v1/sales/payments", headers=headers, json={
        "customer_id": customer_id, "sales_invoice_id": invoice_id, "amount": 20, "payment_method": "cash"})
    assert pay.status_code == 200, pay.text

    clean = await ac.get("/api/v1/integrity/check", headers=headers)
    assert clean.status_code == 200, clean.text
    report = clean.json()["data"]
    assert report["errors"] == 0, report["findings"]

    trace = await ac.get(f"/api/v1/integrity/trace?source_type=sales_invoice&source_id={invoice_id}", headers=headers)
    assert trace.status_code == 200, trace.text
    data = trace.json()["data"]
    assert data["entries"] and sum(ln["debit"] for ln in data["entries"][0]["lines"]) > 0
    assert data["stock_movements"], "invoice posting should have moved stock"

    # Damage the books behind the application's back.
    await db_session.rollback()
    entry = (await db_session.execute(select(m.JournalEntry).where(
        m.JournalEntry.tenant_id == tenant_id, m.JournalEntry.source_type == "customer_payment"))).scalar_one()
    entry.status = "unposted"
    account = (await db_session.execute(select(m.Account).where(
        m.Account.tenant_id == tenant_id, m.Account.code == "4000"))).scalar_one()
    account.balance = float(account.balance) + 7
    await db_session.commit()

    broken = (await ac.get("/api/v1/integrity/check", headers=headers)).json()["data"]
    codes = {f["code"] for f in broken["findings"]}
    assert {"account_drift", "missing_postings"} <= codes, broken["findings"]
    # Checking never repairs.
    again = (await ac.get("/api/v1/integrity/check", headers=headers)).json()["data"]
    assert {f["code"] for f in again["findings"]} == codes

    from app import integrity

    await db_session.rollback()
    first = await integrity.nightly(db_session, tenant_id)
    await db_session.commit()
    second = await integrity.nightly(db_session, tenant_id)
    await db_session.commit()
    assert first["notified"] is True and second["notified"] is False


@pytest.mark.asyncio
async def test_pos_cash_and_credit_sales_are_not_reported_as_unbooked(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    product = seed["p1"]
    product.cost_price, product.selling_price = 4, 10
    await db_session.commit()
    pid = product.id
    assert (await ac.post("/api/v1/inventory/stock-in", headers=headers,
                          json={"product_id": pid, "quantity": 20})).status_code == 200
    customer_id = await _customer(ac, headers)
    opened = await ac.post("/api/v1/pos/sessions/open", headers=headers, json={"opening_cash": 50})
    assert opened.status_code == 200, opened.text
    for extra in ({"payment_method": "cash"}, {"payment_method": "credit", "party_id": customer_id}):
        sale = await ac.post("/api/v1/pos/sales", headers=headers, json={
            **extra, "items": [{"product_id": pid, "quantity": 1, "unit_price": 10}]})
        assert sale.status_code == 200, sale.text
    report = (await ac.get("/api/v1/integrity/check", headers=headers)).json()["data"]
    assert report["errors"] == 0, report["findings"]


@pytest.mark.asyncio
async def test_health_check_and_trace_stay_inside_the_company(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    other = m.SalesInvoice(tenant_id=seed["t2"].id, invoice_number="OTHER-1", customer_id=await _foreign_party(db_session, seed),
                           status="posted", total_amount=99, subtotal=99)
    db_session.add(other)
    await db_session.commit()
    other_id = other.id
    r = await ac.get(f"/api/v1/integrity/trace?source_type=sales_invoice&source_id={other_id}", headers=headers)
    assert r.status_code == 404
    report = (await ac.get("/api/v1/integrity/check", headers=headers)).json()["data"]
    assert "OTHER-1" not in str(report)
    bad = await ac.get(f"/api/v1/integrity/trace?source_type=users&source_id={other_id}", headers=headers)
    assert bad.status_code == 422


async def _foreign_party(db, seed) -> str:
    party = m.Party(tenant_id=seed["t2"].id, kind="customer", name="Other Buyer")
    db.add(party)
    await db.flush()
    return party.id
