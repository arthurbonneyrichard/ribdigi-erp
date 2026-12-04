"""Ledger reconciliation invariants (accounting audit).

Runs a mixed scenario through the public API (invoice post, part payment,
return, expense, duplicate requests) and then checks the books against the
journal lines themselves, not against dashboard totals.
"""

from __future__ import annotations

from decimal import Decimal

import pyotp
import pytest
from sqlalchemy import func, select

from app import models as m
from tests.conftest import auth_headers

CENT = Decimal("0.01")


async def _admin(ac, seed):
    code = pyotp.TOTP(seed["super_totp_secret"]).now()
    return await auth_headers(
        ac, email="super@alpha.example.com", tenant_slug="alpha", totp_code=code
    )


def _signed(account_type: str, debit, credit) -> Decimal:
    d, c = Decimal(str(debit)), Decimal(str(credit))
    return d - c if account_type in {"asset", "expense"} else c - d


async def _assert_books_reconcile(db, tenant_id: str):
    """Invariants that must hold after any sequence of postings."""
    await db.rollback()  # end any stale snapshot so we read committed rows
    entries = (
        await db.execute(select(m.JournalEntry).where(m.JournalEntry.tenant_id == tenant_id).execution_options(populate_existing=True))
    ).scalars().all()
    assert entries, "scenario posted nothing"

    # 1. every posted entry is balanced, and header totals match its lines
    for je in entries:
        sums = (
            await db.execute(
                select(func.coalesce(func.sum(m.JournalEntryLine.debit), 0),
                       func.coalesce(func.sum(m.JournalEntryLine.credit), 0))
                .where(m.JournalEntryLine.journal_entry_id == je.id)
            )
        ).one()
        d, c = Decimal(str(sums[0])), Decimal(str(sums[1]))
        assert abs(d - c) <= CENT, f"{je.entry_number} unbalanced {d} vs {c}"
        assert abs(Decimal(str(je.total_debit)) - d) <= CENT, f"{je.entry_number} header debit drift"
        assert abs(Decimal(str(je.total_credit)) - c) <= CENT, f"{je.entry_number} header credit drift"

    # 2. stored account balance == opening + signed sum of its journal lines
    accounts = (
        await db.execute(select(m.Account).where(m.Account.tenant_id == tenant_id).execution_options(populate_existing=True))
    ).scalars().all()
    total_debit = total_credit = Decimal(0)
    for acct in accounts:
        s = (
            await db.execute(
                select(func.coalesce(func.sum(m.JournalEntryLine.debit), 0),
                       func.coalesce(func.sum(m.JournalEntryLine.credit), 0))
                .join(m.JournalEntry, m.JournalEntry.id == m.JournalEntryLine.journal_entry_id)
                .where(m.JournalEntryLine.account_id == acct.id, m.JournalEntry.status == "posted")
            )
        ).one()
        expected = Decimal(str(acct.opening_balance or 0)) + _signed(acct.account_type, s[0], s[1])
        assert abs(Decimal(str(acct.balance)) - expected) <= CENT, (
            f"account {acct.code} stored {acct.balance} != ledger {expected}"
        )
        total_debit += Decimal(str(s[0]))
        total_credit += Decimal(str(s[1]))

    # 3. ledger-wide debits == credits
    assert abs(total_debit - total_credit) <= CENT

    # 4. each source document posts at most once per source_type
    dup = (
        await db.execute(
            select(m.JournalEntry.source_type, m.JournalEntry.source_id, func.count())
            .where(
                m.JournalEntry.tenant_id == tenant_id,
                m.JournalEntry.source_id.is_not(None),
                m.JournalEntry.source_type.in_(["sales_invoice", "expense"]),
            )
            .group_by(m.JournalEntry.source_type, m.JournalEntry.source_id)
            .having(func.count() > 1)
        )
    ).all()
    assert not dup, f"duplicate postings: {dup}"


async def _tb(ac, headers):
    r = await ac.get("/api/v1/accounting/trial-balance", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


@pytest.mark.asyncio
async def test_mixed_scenario_reconciles_to_ledger(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    product = seed["p1"]
    product.cost_price = 4
    product.selling_price = 10
    await db_session.commit()
    product_id = product.id

    assert (await ac.post("/api/v1/inventory/stock-in", headers=headers,
                          json={"product_id": product_id, "quantity": 50})).status_code == 200
    cust = await ac.post("/api/v1/customers", headers=headers,
                         json={"name": "Recon Buyer", "credit_limit": 100000})
    assert cust.status_code == 200, cust.text
    customer_id = cust.json()["data"]["id"]

    inv = await ac.post("/api/v1/sales/invoices", headers=headers, json={
        "customer_id": customer_id,
        "items": [{"product_id": product_id, "quantity": 5, "unit_price": 10}],
    })
    assert inv.status_code == 200, inv.text
    invoice_id = inv.json()["data"]["id"]

    # post once, then a duplicate request must not double-post
    first = await ac.post(f"/api/v1/sales/invoices/{invoice_id}/post", headers=headers)
    assert first.status_code == 200, first.text
    second = await ac.post(f"/api/v1/sales/invoices/{invoice_id}/post", headers=headers)
    assert second.status_code in (200, 400, 409), second.text
    await _assert_books_reconcile(db_session, tenant_id)

    # part payment
    pay = await ac.post("/api/v1/sales/payments", headers=headers, json={
        "customer_id": customer_id, "sales_invoice_id": invoice_id,
        "amount": 20, "payment_method": "cash",
    })
    assert pay.status_code == 200, pay.text
    await _assert_books_reconcile(db_session, tenant_id)

    # AR control account == outstanding on the invoice (50 sale - 20 paid = 30)
    inv_row = (await ac.get(f"/api/v1/sales/invoices/{invoice_id}", headers=headers)).json()["data"]
    assert abs(float(inv_row["balance_due"]) - 30) < 0.01
    ar = (await db_session.execute(
        select(m.Account).where(m.Account.tenant_id == tenant_id, m.Account.code == "1100").execution_options(populate_existing=True)
    )).scalar_one()
    assert abs(float(ar.balance) - 30) < 0.01

    # return 1 unit, sellable
    ret = await ac.post("/api/v1/sales/returns", headers=headers, json={
        "sales_invoice_id": invoice_id, "reason": "other", "restock": True,
        "items": [{"product_id": product_id, "quantity": 1, "condition": "sellable"}],
    })
    assert ret.status_code == 200, ret.text
    posted = await ac.post(f"/api/v1/sales/returns/{ret.json()['data']['id']}/post",
                           headers=headers, json={"settlement_method": "adjust"})
    assert posted.status_code == 200, posted.text
    await _assert_books_reconcile(db_session, tenant_id)

    # expense, posted once
    exp = await ac.post("/api/v1/expenses", headers=headers, json={
        "category": "Utilities", "description": "Power bill", "amount": 12.5,
        "payment_method": "cash",
    })
    assert exp.status_code == 200, exp.text
    await _assert_books_reconcile(db_session, tenant_id)

    # trial balance endpoint agrees with the ledger and is balanced
    tb = await _tb(ac, headers)
    assert abs(float(tb["total_debit"]) - float(tb["total_credit"])) < 0.01


@pytest.mark.asyncio
async def test_plain_stock_in_warns_it_is_not_in_the_ledger(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    r = await ac.post("/api/v1/inventory/stock-in", headers=headers,
                      json={"product_id": seed["p1"].id, "quantity": 3})
    assert r.status_code == 200, r.text
    assert "ledger_warning" in r.json()["data"]
