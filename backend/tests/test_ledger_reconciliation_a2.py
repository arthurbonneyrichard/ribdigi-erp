"""Ledger reconciliation, part 2: purchasing, inventory write-offs, POS,
period locks, concurrency, and proof that the checker catches corruption."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app import models as m
from tests.test_ledger_reconciliation_a1 import _admin, _assert_books_reconcile


async def _acct(db, tenant_id: str, code: str) -> m.Account:
    await db.rollback()
    return (
        await db.execute(
            select(m.Account)
            .where(m.Account.tenant_id == tenant_id, m.Account.code == code)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _party_balance_sum(db, tenant_id: str, kind: str) -> Decimal:
    await db.rollback()
    v = (
        await db.execute(
            select(func.coalesce(func.sum(m.Party.balance), 0)).where(
                m.Party.tenant_id == tenant_id, m.Party.kind == kind
            )
        )
    ).scalar_one()
    return Decimal(str(v))


async def _product(ac, headers, db, seed, cost=4, price=10):
    p = seed["p1"]
    p.cost_price = cost
    p.selling_price = price
    await db.commit()
    return p.id


@pytest.mark.asyncio
async def test_purchasing_cycle_reconciles_and_ap_matches_supplier_balance(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed)

    sup = await ac.post("/api/v1/suppliers", headers=headers, json={"name": "Recon Supplier"})
    assert sup.status_code == 200, sup.text
    supplier_id = sup.json()["data"]["id"]

    po = await ac.post("/api/v1/purchasing/orders", headers=headers, json={
        "supplier_id": supplier_id,
        "items": [{"product_id": pid, "quantity": 10, "unit_price": 4}],
    })
    assert po.status_code == 200, po.text
    po_data = po.json()["data"]
    issued = await ac.post(f"/api/v1/purchasing/orders/{po_data['id']}/issue", headers=headers)
    assert issued.status_code == 200, issued.text

    grn = await ac.post("/api/v1/purchasing/grn", headers=headers, json={
        "purchase_order_id": po_data["id"],
        "items": [{"po_item_id": po_data["items"][0]["id"], "received_qty": 10, "accepted_qty": 10}],
    })
    assert grn.status_code == 200, grn.text
    grn_id = grn.json()["data"]["id"]
    await _assert_books_reconcile(db_session, tenant_id)

    inv_acct = await _acct(db_session, tenant_id, "1200")
    assert abs(float(inv_acct.balance) - 40) < 0.01  # 10 x 4 received
    ap = await _acct(db_session, tenant_id, "2000")
    assert abs(float(ap.balance) - 40) < 0.01

    # supplier bill from the GRN must not post inventory/AP a second time
    pi = await ac.post("/api/v1/purchasing/invoices", headers=headers, json={
        "supplier_id": supplier_id, "goods_receipt_id": grn_id,
        "supplier_invoice_number": "SUP-0001",
    })
    assert pi.status_code == 200, pi.text
    appr = await ac.post(f"/api/v1/purchasing/invoices/{pi.json()['data']['id']}/approve", headers=headers)
    assert appr.status_code == 200, appr.text
    await _assert_books_reconcile(db_session, tenant_id)
    assert abs(float((await _acct(db_session, tenant_id, "1200")).balance) - 40) < 0.01
    assert abs(float((await _acct(db_session, tenant_id, "2000")).balance) - 40) < 0.01

    # part payment of 15 reduces AP and the supplier balance together
    pay = await ac.post(f"/api/v1/suppliers/{supplier_id}/payments", headers=headers, json={
        "supplier_id": supplier_id, "amount": 15, "payment_method": "cash",
    })
    assert pay.status_code == 200, pay.text
    await _assert_books_reconcile(db_session, tenant_id)
    ap_balance = Decimal(str((await _acct(db_session, tenant_id, "2000")).balance))
    assert abs(ap_balance - 25) < Decimal("0.01")
    assert abs(await _party_balance_sum(db_session, tenant_id, "supplier") - ap_balance) < Decimal("0.01")


@pytest.mark.asyncio
async def test_stock_adjustments_write_off_through_the_ledger(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed, cost=4)

    # opening stock gives GL inventory a real starting value (10 x 4 = 40)
    await ac.get("/api/v1/accounting/accounts", headers=headers)
    from app.accounting import post_journal_entry

    await post_journal_entry(
        db_session, tenant_id=tenant_id, user_id=seed["admin1"].id, description="Seed inventory value",
        lines=[{"account_code": "1200", "debit": 40, "credit": 0},
               {"account_code": "3000", "debit": 0, "credit": 40}],
        source_type="manual",
    )
    await db_session.commit()

    loss = await ac.post(f"/api/v1/inventory/adjust/{pid}", headers=headers,
                         json={"quantity": -3, "reason": "damage"})
    assert loss.status_code == 200, loss.text
    await _assert_books_reconcile(db_session, tenant_id)
    assert abs(float((await _acct(db_session, tenant_id, "1200")).balance) - 28) < 0.01
    assert abs(float((await _acct(db_session, tenant_id, "6050")).balance) - 12) < 0.01

    found = await ac.post(f"/api/v1/inventory/adjust/{pid}", headers=headers,
                          json={"quantity": 1, "reason": "found"})
    assert found.status_code == 200, found.text
    await _assert_books_reconcile(db_session, tenant_id)
    assert abs(float((await _acct(db_session, tenant_id, "1200")).balance) - 32) < 0.01
    assert abs(float((await _acct(db_session, tenant_id, "6050")).balance) - 8) < 0.01

    out = await ac.post("/api/v1/inventory/stock-out", headers=headers,
                        json={"product_id": pid, "quantity": 2, "reference_type": "damage"})
    assert out.status_code == 200, out.text
    await _assert_books_reconcile(db_session, tenant_id)
    assert abs(float((await _acct(db_session, tenant_id, "1200")).balance) - 24) < 0.01

    # a manual stock-out booked as "sale" is the invoice's job: no GL here
    before = (await _acct(db_session, tenant_id, "1200")).balance
    sale_out = await ac.post("/api/v1/inventory/stock-out", headers=headers,
                             json={"product_id": pid, "quantity": 1, "reference_type": "sale"})
    assert sale_out.status_code == 200, sale_out.text
    assert (await _acct(db_session, tenant_id, "1200")).balance == before


@pytest.mark.asyncio
async def test_stock_count_variance_posts_to_ledger(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed, cost=4)
    from app.accounting import post_journal_entry

    await ac.get("/api/v1/accounting/accounts", headers=headers)
    await post_journal_entry(
        db_session, tenant_id=tenant_id, user_id=seed["admin1"].id, description="Seed inventory value",
        lines=[{"account_code": "1200", "debit": 40, "credit": 0},
               {"account_code": "3000", "debit": 0, "credit": 40}],
        source_type="manual",
    )
    await db_session.commit()
    wh = await ac.post("/api/v1/warehouses", headers=headers, json={"name": "Count WH", "code": "CWH"})
    assert wh.status_code == 200, wh.text
    wh_id = wh.json()["data"]["id"]
    await ac.post("/api/v1/inventory/stock-in", headers=headers,
                  json={"product_id": pid, "quantity": 10, "warehouse_id": wh_id})
    cnt = await ac.post("/api/v1/inventory/stock-counts", headers=headers, json={"warehouse_id": wh_id})
    assert cnt.status_code == 200, cnt.text
    count = cnt.json()["data"]
    lines = [i for i in count.get("items", []) if i["product_id"] == pid]
    assert lines, count
    expected = float(lines[0]["expected_qty"])
    save = await ac.patch(f"/api/v1/inventory/stock-counts/{count['id']}/items", headers=headers,
                          json={"items": [{"product_id": pid, "counted_qty": expected - 2}]})
    assert save.status_code == 200, save.text
    done = await ac.post(f"/api/v1/inventory/stock-counts/{count['id']}/complete", headers=headers)
    assert done.status_code == 200, done.text
    await _assert_books_reconcile(db_session, tenant_id)
    assert abs(float((await _acct(db_session, tenant_id, "6050")).balance) - 8) < 0.01  # 2 x 4


@pytest.mark.asyncio
async def test_pos_sale_reconciles_and_duplicate_request_id_posts_once(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed)
    await ac.post("/api/v1/inventory/stock-in", headers=headers, json={"product_id": pid, "quantity": 30})
    sess = await ac.post("/api/v1/pos/sessions/open", headers=headers, json={"opening_cash": 50})
    if sess.status_code != 200:
        pytest.skip(f"POS not available for this role/industry: {sess.text[:120]}")
    body = {
        "payment_method": "cash",
        "client_request_id": "recon-dup-0001",
        "items": [{"product_id": pid, "quantity": 2, "unit_price": 10}],
    }
    first = await ac.post("/api/v1/pos/sales", headers=headers, json=body)
    assert first.status_code == 200, first.text
    second = await ac.post("/api/v1/pos/sales", headers=headers, json=body)
    assert second.status_code in (200, 409), second.text
    await _assert_books_reconcile(db_session, tenant_id)
    n = (await db_session.execute(
        select(func.count()).select_from(m.JournalEntry).where(
            m.JournalEntry.tenant_id == tenant_id, m.JournalEntry.source_type == "pos_sale")
    )).scalar_one()
    assert n == 1, f"duplicate request id posted {n} POS journals"


@pytest.mark.asyncio
async def test_closed_period_blocks_backdated_posting(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    through = (datetime.utcnow() - timedelta(days=1)).date().isoformat()
    closed = await ac.post("/api/v1/accounting/period/close", headers=headers,
                           json={"through_date": through, "reason": "Month end close for test"})
    assert closed.status_code == 200, closed.text
    old = (datetime.utcnow() - timedelta(days=5)).date().isoformat()
    await ac.get("/api/v1/accounting/accounts", headers=headers)
    blocked = await ac.post("/api/v1/accounting/journal-entries", headers=headers, json={
        "description": "Backdated entry", "entry_date": old,
        "lines": [{"account_code": "1000", "debit": 5, "credit": 0},
                  {"account_code": "3000", "debit": 0, "credit": 5}],
    })
    assert blocked.status_code in (400, 403, 409, 423), blocked.text
    ok = await ac.post("/api/v1/accounting/journal-entries", headers=headers, json={
        "description": "Current entry after close",
        "lines": [{"account_code": "1000", "debit": 5, "credit": 0},
                  {"account_code": "3000", "debit": 0, "credit": 5}],
    })
    assert ok.status_code == 200, ok.text
    await _assert_books_reconcile(db_session, tenant_id)


import os  # noqa: E402

_needs_pg = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="SQLite tests share one connection and cannot model concurrent transactions; set TEST_DATABASE_URL (throwaway Postgres)",
)


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_first_use_seeds_chart_of_accounts_once(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    results = await asyncio.gather(
        *[ac.get("/api/v1/accounting/accounts", headers=headers) for _ in range(5)],
        return_exceptions=True,
    )
    assert all(not isinstance(r, Exception) and r.status_code == 200 for r in results), [
        (getattr(r, "status_code", r), getattr(r, "text", "")[:120]) for r in results
    ]
    dup = (await db_session.execute(
        select(m.Account.code, func.count()).where(m.Account.tenant_id == seed["t1"].id)
        .group_by(m.Account.code).having(func.count() > 1)
    )).all()
    assert not dup


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_invoice_posts_book_exactly_once(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed)
    await ac.post("/api/v1/inventory/stock-in", headers=headers, json={"product_id": pid, "quantity": 40})
    await ac.get("/api/v1/accounting/accounts", headers=headers)  # COA seeded (first-use race noted in report)
    cust = await ac.post("/api/v1/customers", headers=headers, json={"name": "Race Buyer", "credit_limit": 100000})
    cid = cust.json()["data"]["id"]
    inv = await ac.post("/api/v1/sales/invoices", headers=headers, json={
        "customer_id": cid, "items": [{"product_id": pid, "quantity": 4, "unit_price": 10}]})
    iid = inv.json()["data"]["id"]
    results = await asyncio.gather(
        *[ac.post(f"/api/v1/sales/invoices/{iid}/post", headers=headers) for _ in range(5)],
        return_exceptions=True,
    )
    ok = [r for r in results if not isinstance(r, Exception) and r.status_code == 200]
    assert len(ok) == 1, [(getattr(r, "status_code", r), getattr(r, "text", "")[:150]) for r in results]
    await _assert_books_reconcile(db_session, tenant_id)
    n = (await db_session.execute(
        select(func.count()).select_from(m.JournalEntry).where(
            m.JournalEntry.tenant_id == tenant_id, m.JournalEntry.source_id == iid,
            m.JournalEntry.source_type == "sales_invoice")
    )).scalar_one()
    assert n == 1


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_duplicate_pos_sale_posts_once(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed)
    await ac.post("/api/v1/inventory/stock-in", headers=headers, json={"product_id": pid, "quantity": 30})
    await ac.get("/api/v1/accounting/accounts", headers=headers)
    sess = await ac.post("/api/v1/pos/sessions/open", headers=headers, json={"opening_cash": 50})
    if sess.status_code != 200:
        pytest.skip(f"POS not available: {sess.text[:120]}")
    body = {"payment_method": "cash", "client_request_id": "race-dup-0001",
            "items": [{"product_id": pid, "quantity": 2, "unit_price": 10}]}
    results = await asyncio.gather(*[ac.post("/api/v1/pos/sales", headers=headers, json=body) for _ in range(5)],
                                   return_exceptions=True)
    assert all(not isinstance(r, Exception) and r.status_code in (200, 409) for r in results), [
        (getattr(r, "status_code", r), getattr(r, "text", "")[:150]) for r in results]
    await _assert_books_reconcile(db_session, tenant_id)
    n = (await db_session.execute(
        select(func.count()).select_from(m.JournalEntry).where(
            m.JournalEntry.tenant_id == tenant_id, m.JournalEntry.source_type == "pos_sale")
    )).scalar_one()
    assert n == 1, f"concurrent duplicates posted {n} POS journals"


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_distinct_pos_sales_never_oversell(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed)
    await ac.post("/api/v1/inventory/stock-in", headers=headers, json={"product_id": pid, "quantity": 10})
    await ac.get("/api/v1/accounting/accounts", headers=headers)
    await db_session.rollback()
    start = float((await db_session.execute(select(m.Product.stock_qty).where(m.Product.id == pid)
                   .execution_options(populate_existing=True))).scalar_one())
    sess = await ac.post("/api/v1/pos/sessions/open", headers=headers, json={"opening_cash": 50})
    if sess.status_code != 200:
        pytest.skip(f"POS not available: {sess.text[:120]}")
    def body(i):
        return {"payment_method": "cash", "client_request_id": f"load-{i:04d}",
                "items": [{"product_id": pid, "quantity": 3, "unit_price": 10}]}
    results = await asyncio.gather(*[ac.post("/api/v1/pos/sales", headers=headers, json=body(i)) for i in range(12)],
                                   return_exceptions=True)
    bad = [r for r in results if isinstance(r, Exception) or r.status_code >= 500]
    assert not bad, [(getattr(r, "status_code", r), getattr(r, "text", "")[:150]) for r in bad]
    ok = [r for r in results if r.status_code == 200]
    assert len(ok) <= int(start // 3), f"{len(ok)} sales of 3 accepted against stock of {start}"
    await db_session.rollback()
    stock = (await db_session.execute(select(m.Product.stock_qty).where(m.Product.id == pid)
             .execution_options(populate_existing=True))).scalar_one()
    assert float(stock) >= 0 and abs(float(stock) - (start - 3 * len(ok))) < 1e-6
    await _assert_books_reconcile(db_session, tenant_id)


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_customer_payments_never_overpay(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed)
    await ac.post("/api/v1/inventory/stock-in", headers=headers, json={"product_id": pid, "quantity": 40})
    await ac.get("/api/v1/accounting/accounts", headers=headers)
    cid = (await ac.post("/api/v1/customers", headers=headers,
                         json={"name": "Pay Race", "credit_limit": 100000})).json()["data"]["id"]
    iid = (await ac.post("/api/v1/sales/invoices", headers=headers, json={
        "customer_id": cid, "items": [{"product_id": pid, "quantity": 10, "unit_price": 10}]})).json()["data"]["id"]
    assert (await ac.post(f"/api/v1/sales/invoices/{iid}/post", headers=headers)).status_code == 200
    body = {"customer_id": cid, "amount": 40, "payment_method": "cash", "sales_invoice_id": iid}
    results = await asyncio.gather(
        *[ac.post(f"/api/v1/customers/{cid}/payments", headers=headers, json=body) for _ in range(5)],
        return_exceptions=True)
    seen = [(getattr(r, "status_code", r), getattr(r, "text", "")[:150]) for r in results]
    assert all(not isinstance(r, Exception) and r.status_code in (200, 409) for r in results), seen
    assert sum(r.status_code == 200 for r in results) == 2, seen  # 40 + 40 fit into 100, a third does not
    await db_session.rollback()
    inv = (await db_session.execute(select(m.SalesInvoice).where(m.SalesInvoice.id == iid)
           .execution_options(populate_existing=True))).scalar_one()
    assert abs(float(inv.paid_amount) - 80) < 0.01
    assert abs(await _party_balance_sum(db_session, tenant_id, "customer") - Decimal("20")) < Decimal("0.01")
    await _assert_books_reconcile(db_session, tenant_id)


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_supplier_payments_never_overpay(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = await _product(ac, headers, db_session, seed)
    await ac.get("/api/v1/accounting/accounts", headers=headers)
    sid = (await ac.post("/api/v1/suppliers", headers=headers, json={"name": "Pay Race Supplier"})).json()["data"]["id"]
    po = (await ac.post("/api/v1/purchasing/orders", headers=headers, json={
        "supplier_id": sid, "items": [{"product_id": pid, "quantity": 10, "unit_price": 10}]})).json()["data"]
    await ac.post(f"/api/v1/purchasing/orders/{po['id']}/issue", headers=headers)
    grn = await ac.post("/api/v1/purchasing/grn", headers=headers, json={
        "purchase_order_id": po["id"],
        "items": [{"po_item_id": po["items"][0]["id"], "received_qty": 10, "accepted_qty": 10}]})
    assert grn.status_code == 200, grn.text
    pi = await ac.post("/api/v1/purchasing/invoices", headers=headers, json={
        "supplier_id": sid, "goods_receipt_id": grn.json()["data"]["id"], "supplier_invoice_number": "RACE-1"})
    assert pi.status_code == 200, pi.text
    bill = pi.json()["data"]["id"]
    assert (await ac.post(f"/api/v1/purchasing/invoices/{bill}/approve", headers=headers)).status_code == 200
    body = {"supplier_id": sid, "amount": 40, "payment_method": "cash", "purchase_invoice_id": bill}
    results = await asyncio.gather(
        *[ac.post(f"/api/v1/suppliers/{sid}/payments", headers=headers, json=body) for _ in range(5)],
        return_exceptions=True)
    seen = [(getattr(r, "status_code", r), getattr(r, "text", "")[:150]) for r in results]
    assert all(not isinstance(r, Exception) and r.status_code in (200, 409) for r in results), seen
    assert sum(r.status_code == 200 for r in results) == 2, seen
    await db_session.rollback()
    row = (await db_session.execute(select(m.PurchaseInvoice).where(m.PurchaseInvoice.id == bill)
           .execution_options(populate_existing=True))).scalar_one()
    assert abs(float(row.paid_amount) - 80) < 0.01
    assert abs(await _party_balance_sum(db_session, tenant_id, "supplier") - Decimal("20")) < Decimal("0.01")
    await _assert_books_reconcile(db_session, tenant_id)


@_needs_pg
@pytest.mark.asyncio
async def test_concurrent_webhooks_and_desk_payment_settle_an_invoice_once(client, db_session):
    from tests.test_customer_portal_p1 import _hook, _setup_paying_shopper

    ac, seed = client
    preview, admin, sh, cid, inv = await _setup_paying_shopper(ac, db_session, seed)
    start = await ac.post(f"/api/v1/storefront/account/invoices/{inv['id']}/pay?preview_token={preview}", headers=sh)
    ref = start.json()["data"]["reference"]
    hooks = [_hook(preview, ref, 30, f"evt_race_{i}") for i in range(4)]
    desk = ac.post(f"/api/v1/customers/{cid}/payments", headers=admin, json={
        "customer_id": cid, "amount": 30, "payment_method": "cash", "sales_invoice_id": inv["id"]})
    results = await asyncio.gather(*[ac.post(u, content=b, headers=h) for u, b, h in hooks], desk,
                                   return_exceptions=True)
    seen = [(getattr(r, "status_code", r), getattr(r, "text", "")[:150]) for r in results]
    assert all(not isinstance(r, Exception) and r.status_code in (200, 409) for r in results), seen
    await db_session.rollback()
    payments = (await db_session.execute(select(m.CustomerPayment).where(
        m.CustomerPayment.customer_id == cid))).scalars().all()
    assert len(payments) == 1, seen
    row = (await db_session.execute(select(m.SalesInvoice).where(m.SalesInvoice.id == inv["id"])
           .execution_options(populate_existing=True))).scalar_one()
    assert abs(float(row.paid_amount) - 30) < 0.01
    portal = (await db_session.execute(select(m.PortalInvoicePayment).where(
        m.PortalInvoicePayment.reference == ref).execution_options(populate_existing=True))).scalar_one()
    assert portal.status == ("paid" if payments[0].reference == ref else "void")
    await _assert_books_reconcile(db_session, seed["t1"].id)


@pytest.mark.asyncio
async def test_checker_detects_tampered_balance_and_unbalanced_entry(client, db_session):
    """The reconciliation helper itself must fail when the books are wrong."""
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    await ac.get("/api/v1/accounting/accounts", headers=headers)
    from app.accounting import post_journal_entry

    await post_journal_entry(
        db_session, tenant_id=tenant_id, user_id=seed["admin1"].id, description="Clean entry",
        lines=[{"account_code": "1000", "debit": 10, "credit": 0},
               {"account_code": "3000", "debit": 0, "credit": 10}], source_type="manual")
    await db_session.commit()
    await _assert_books_reconcile(db_session, tenant_id)  # clean books pass

    acct = await _acct(db_session, tenant_id, "1000")
    acct.balance = float(acct.balance) + 1  # simulate drift
    await db_session.commit()
    with pytest.raises(AssertionError, match="stored"):
        await _assert_books_reconcile(db_session, tenant_id)
    acct = await _acct(db_session, tenant_id, "1000")
    acct.balance = float(acct.balance) - 1
    await db_session.commit()
    await _assert_books_reconcile(db_session, tenant_id)

    line = (await db_session.execute(
        select(m.JournalEntryLine).where(m.JournalEntryLine.tenant_id == tenant_id).limit(1)
    )).scalar_one()
    line.debit = float(line.debit) + 3  # simulate a broken posting
    await db_session.commit()
    with pytest.raises(AssertionError):
        await _assert_books_reconcile(db_session, tenant_id)


@pytest.mark.asyncio
async def test_payroll_books_cost_and_payments_clear_every_liability(client, db_session):
    from tests.conftest import auth_headers, set_tenant_industry

    ac, seed = client
    tenant_id = seed["t1"].id
    await set_tenant_industry(db_session, seed["t1"], "hrm")
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    emp = await ac.post("/api/v1/hrm/employees", headers=h, json={
        "full_name": "Recon Employee", "hired_on": "2024-01-15",
        "basic_salary": 3000, "allowances": 500})
    assert emp.status_code == 200, emp.text
    run = (await ac.post("/api/v1/hrm/payroll", headers=h, json={"period": "2026-10"})).json()["data"]
    slip = run["slips"][0]
    # payslip identity: net = gross - employee SSNIT - PAYE
    assert abs(slip["net"] - (slip["gross"] - slip["ssnit_employee"] - slip["paye"])) < 0.01

    assert (await ac.post(f"/api/v1/hrm/payroll/{run['id']}/approve", headers=h)).status_code == 200
    await _assert_books_reconcile(db_session, tenant_id)
    assert abs(float((await _acct(db_session, tenant_id, "6200")).balance) - slip["gross"]) < 0.01
    assert abs(float((await _acct(db_session, tenant_id, "6210")).balance) - slip["ssnit_employer"]) < 0.01
    assert abs(float((await _acct(db_session, tenant_id, "2170")).balance) - slip["net"]) < 0.01
    assert abs(float((await _acct(db_session, tenant_id, "2180")).balance) - slip["paye"]) < 0.01

    for what in ("staff", "paye", "ssnit"):
        r = await ac.post(f"/api/v1/hrm/payroll/{run['id']}/pay", headers=h,
                          json={"what": what, "method": "bank_transfer"})
        assert r.status_code == 200, r.text
        # a second payment of the same thing is refused, never double-booked
        again = await ac.post(f"/api/v1/hrm/payroll/{run['id']}/pay", headers=h,
                              json={"what": what, "method": "bank_transfer"})
        assert again.status_code == 409
    await _assert_books_reconcile(db_session, tenant_id)
    for code in ("2170", "2180", "2190"):
        assert abs(float((await _acct(db_session, tenant_id, code)).balance)) < 0.01, code
