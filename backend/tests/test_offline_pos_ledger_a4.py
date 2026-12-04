"""Offline-queued POS sales, once synced, must leave the books balanced.

Simulates a till that sold offline, lost its response, retried, and finally synced
(including a replay and a conflicting reuse of the same request id).
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app import models as m
from tests.conftest import set_tenant_industry  # noqa: F401
from tests.test_ledger_reconciliation_a1 import _assert_books_reconcile
from tests.test_offline_pos_grants import (
    _authorize, _cashier, _count_sales, _open_shift, _sale, _store_with_stock, _super, _warehouse_qty,
)


@pytest.mark.asyncio
async def test_offline_sync_replay_and_conflicting_reuse_keep_books_balanced(client, db_session):
    ac, seed = client
    tenant_id = seed["t1"].id
    product_id = seed["p1"].id
    admin = await _super(ac, seed)
    store_id = await _store_with_stock(ac, db_session, seed, admin, qty=10, code="OFFLED")
    cashier = await _cashier(ac)
    sid = await _open_shift(ac, cashier, closer=admin)
    grant = await _authorize(ac, cashier, "dev-ledger-0001", store_id)

    sale = _sale(sid, "cr-ledger-0001", "dev-ledger-0001", grant["grant_id"], product_id, qty=2, price=10)
    first = await ac.post("/api/v1/pos/sales", headers=cashier, json=sale)
    assert first.status_code == 200, first.text

    # the till never saw the response and retries the identical request: one sale only
    again = await ac.post("/api/v1/pos/sales", headers=cashier, json=sale)
    assert again.status_code == 200, again.text
    assert again.json()["data"]["id"] == first.json()["data"]["id"]
    assert await _count_sales(db_session, "cr-ledger-0001") == 1

    # same request id with different contents is refused, never booked
    clash = await ac.post("/api/v1/pos/sales", headers=cashier,
                          json=_sale(sid, "cr-ledger-0001", "dev-ledger-0001", grant["grant_id"], product_id, qty=5, price=10))
    assert clash.status_code == 409, clash.text
    assert await _count_sales(db_session, "cr-ledger-0001") == 1

    # stock moved once (10 -> 8) and the ledger carries exactly one POS journal
    assert await _warehouse_qty(db_session, store_id, product_id) == 8
    n = (await db_session.execute(
        select(func.count()).select_from(m.JournalEntry).where(
            m.JournalEntry.tenant_id == tenant_id, m.JournalEntry.source_type == "pos_sale")
    )).scalar_one()
    assert n == 1
    await _assert_books_reconcile(db_session, tenant_id)

    # more than the device was allocated is held for review and posts nothing
    big = await ac.post("/api/v1/pos/sales", headers=cashier,
                        json=_sale(sid, "cr-ledger-0002", "dev-ledger-0001", grant["grant_id"], product_id, qty=50, price=10))
    assert big.status_code >= 400, big.text
    assert await _count_sales(db_session, "cr-ledger-0002") == 0
    await _assert_books_reconcile(db_session, tenant_id)
