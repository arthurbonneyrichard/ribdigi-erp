"""Double processing, refunds of unpaid sales and stale locked rows (25 Nov audit).

SQLite has no row locks, so each race is replayed the way Postgres runs it: the second request is
held where it asks for the lock, the first one finishes, then the second carries on and must see the
first one's result.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app import inventory
from app import locks
from app import loyalty_gift
from app import models as m
from app import pos_returns
from app import sales
from app.accounting import ensure_default_accounts
from app.schema_compat import clear_column_cache


@pytest.fixture
async def world(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path}/race.db", poolclass=NullPool, connect_args={"timeout": 15}
    )
    async with engine.begin() as conn:
        await conn.run_sync(m.Base.metadata.create_all)
    clear_column_cache()
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as db:
        tenant = m.Tenant(slug="race", company_name="Race Co", status="active", industry="retail")
        db.add(tenant)
        await db.flush()
        user = m.User(tenant_id=tenant.id, email="a@x.test", full_name="Admin", password_hash="x", role="company_admin")
        customer = m.Party(tenant_id=tenant.id, kind="customer", name="Cust", balance=0, credit_limit=100000)
        product = m.Product(tenant_id=tenant.id, sku="S1", name="Widget", selling_price=10, cost_price=4, stock_qty=100)
        db.add_all([user, customer, product])
        await db.flush()
        await ensure_default_accounts(db, tenant.id)
        await db.commit()
        ids = {"t": tenant.id, "u": user.id, "c": customer.id, "p": product.id}
    yield factory, ids
    await engine.dispose()


async def _second_waits_at_lock(monkeypatch, module, first, second):
    """Hold the second request at its first lock until the first request has committed."""
    done = asyncio.Event()
    waiting = asyncio.Event()
    holder: dict = {}
    for name in ("lock_row", "lock_with_party"):
        original = getattr(module, name, None)
        if original is None:
            continue

        async def gated(*args, _original=original, **kwargs):
            if asyncio.current_task() is holder.get("task") and not done.is_set():
                waiting.set()
                await done.wait()
            return await _original(*args, **kwargs)

        monkeypatch.setattr(module, name, gated)

    async def run(work):
        try:
            await work()
            return "ok"
        except Exception as exc:  # noqa: BLE001
            return getattr(exc, "status_code", repr(exc))

    task = asyncio.create_task(run(second))
    holder["task"] = task
    await asyncio.wait_for(waiting.wait(), 20)
    a = await run(first)
    done.set()
    return a, await task


async def _invoice(factory, ids):
    async with factory() as db:
        invoice = await sales.create_sales_invoice(
            db, tenant_id=ids["t"], user_id=ids["u"], customer_id=ids["c"],
            items=[{"product_id": ids["p"], "quantity": 5, "unit_price": 10, "tax_rate": 0}],
        )
        await db.commit()
        return invoice.id


async def test_invoice_posts_once_and_is_paid_once(world, monkeypatch):
    factory, ids = world
    invoice_id = await _invoice(factory, ids)

    async def post():
        async with factory() as db:
            await sales.post_sales_invoice(db, tenant_id=ids["t"], user_id=ids["u"], invoice_id=invoice_id)
            await db.commit()

    assert await _second_waits_at_lock(monkeypatch, sales, post, post) == ("ok", 409)

    async def pay():
        async with factory() as db:
            await sales.record_customer_payment(
                db, tenant_id=ids["t"], user_id=ids["u"], customer_id=ids["c"], amount=50,
                sales_invoice_id=invoice_id,
            )
            await db.commit()

    assert await _second_waits_at_lock(monkeypatch, sales, pay, pay) == ("ok", 409)
    async with factory() as db:
        assert float((await db.execute(select(m.Product.stock_qty))).scalar_one()) == 95
        assert (await db.execute(select(func.count()).select_from(m.CustomerPayment))).scalar_one() == 1
        assert float((await db.execute(select(m.Party.balance))).scalar_one()) == 0


async def test_receipt_is_refunded_once(world, monkeypatch):
    factory, ids = world
    async with factory() as db:
        db.add(m.PosSession(tenant_id=ids["t"], user_id=ids["u"], session_number="SHIFT-1", status="open", opening_cash=1000))
        sale = m.Transaction(
            tenant_id=ids["t"], tx_type="pos_sale", reference="POS1", subtotal=500, tax=0, total=500, status="completed",
            payload={
                "items": [{"product_id": ids["p"], "quantity": 1, "unit_price": 500, "line_total": 500, "line_subtotal": 500, "tax_rate": 0}],
                "payments": [{"payment_method": "cash", "amount": 500}],
            },
        )
        db.add(sale)
        await db.commit()
        sale_id = sale.id

    async def give_back():
        async with factory() as db:
            await pos_returns.create_till_return(
                db, tenant_id=ids["t"], user_id=ids["u"], sale_id=sale_id,
                items=[{"product_id": ids["p"], "quantity": 1}], reason="customer_change", refund_method="cash",
            )
            await db.commit()

    assert await _second_waits_at_lock(monkeypatch, pos_returns, give_back, give_back) == ("ok", 400)
    async with factory() as db:
        assert (await db.execute(select(func.sum(m.SalesReturn.refunded_amount)))).scalar_one() == 500


async def test_unpaid_credit_sale_is_cancelled_not_refunded(world):
    factory, ids = world
    async with factory() as db:
        db.add(m.PosSession(tenant_id=ids["t"], user_id=ids["u"], session_number="SHIFT-1", status="open", opening_cash=1000))
        customer = await db.get(m.Party, ids["c"])
        invoice = m.SalesInvoice(
            tenant_id=ids["t"], invoice_number="INV-1", customer_id=ids["c"], status="posted",
            subtotal=500, tax_amount=0, total_amount=500, paid_amount=0,
        )
        db.add(invoice)
        await db.flush()
        customer.balance = 500
        sale = m.Transaction(
            tenant_id=ids["t"], tx_type="pos_sale", reference="POS2", subtotal=500, tax=0, total=500, status="completed",
            party_id=ids["c"],
            payload={
                "items": [{"product_id": ids["p"], "quantity": 1, "unit_price": 500, "line_total": 500, "line_subtotal": 500, "tax_rate": 0}],
                "payments": [{"payment_method": "credit", "amount": 500}],
                "sales_invoice_id": invoice.id,
            },
        )
        db.add(sale)
        await db.commit()
        sale_id, invoice_id = sale.id, invoice.id
    async with factory() as db:
        ret = await pos_returns.create_till_return(
            db, tenant_id=ids["t"], user_id=ids["u"], sale_id=sale_id,
            items=[{"product_id": ids["p"], "quantity": 1}], reason="customer_change", refund_method="cash",
        )
        await db.commit()
        assert float(ret.refunded_amount) == 0
    async with factory() as db:
        assert float((await db.get(m.Party, ids["c"])).balance) == 0
        invoice = await db.get(m.SalesInvoice, invoice_id)
        assert float(invoice.paid_amount) == 500 and invoice.status == "paid"
        assert (await db.execute(select(func.count()).select_from(m.PosCashMovement))).scalar_one() == 0


async def test_walk_in_split_tender_goes_back_as_cash_then_gift_card(world):
    factory, ids = world
    async with factory() as db:
        db.add(m.PosSession(tenant_id=ids["t"], user_id=ids["u"], session_number="SHIFT-1", status="open", opening_cash=1000))
        db.add(m.GiftCard(tenant_id=ids["t"], code="SPLIT123", balance=0, status="redeemed"))
        sale = m.Transaction(
            tenant_id=ids["t"], tx_type="pos_sale", reference="POS3", subtotal=500, tax=0, total=500, status="completed",
            payload={
                "payment_method": "split",
                "items": [{"product_id": ids["p"], "quantity": 1, "unit_price": 500, "line_total": 500, "line_subtotal": 500, "tax_rate": 0}],
                "payments": [
                    {"payment_method": "cash", "amount": 200},
                    {"payment_method": "gift_card", "amount": 300, "reference": "SPLIT123"},
                ],
            },
        )
        db.add(sale)
        await db.commit()
        sale_id = sale.id
    async with factory() as db:
        ret = await pos_returns.create_till_return(
            db, tenant_id=ids["t"], user_id=ids["u"], sale_id=sale_id,
            items=[{"product_id": ids["p"], "quantity": 1}], reason="customer_change", refund_method="cash",
        )
        await db.commit()
        assert ret.gift_card_restored == 300
    async with factory() as db:
        assert float((await db.execute(select(m.PosCashMovement.amount))).scalar_one()) == 200
        assert float((await db.execute(select(m.GiftCard.balance))).scalar_one()) == 300


async def test_gift_card_cannot_be_spent_twice(world, monkeypatch):
    factory, ids = world
    async with factory() as db:
        db.add(m.GiftCard(tenant_id=ids["t"], code="ABCD1234", balance=100, status="active"))
        await db.commit()

    async def spend():
        async with factory() as db:
            await loyalty_gift.settle_pos_tenders(
                db, tenant_id=ids["t"], party_id=None,
                payments=[{"payment_method": "gift_card", "reference": "ABCD1234", "amount": 100}],
            )
            await db.commit()

    assert await _second_waits_at_lock(monkeypatch, loyalty_gift, spend, spend) == ("ok", 409)


async def test_stock_lock_replaces_an_already_loaded_row(world):
    factory, ids = world
    async with factory() as b:
        held = await b.get(m.Product, ids["p"])
        async with factory() as a:
            await inventory.apply_stock_change(
                a, tenant_id=ids["t"], product_id=ids["p"], quantity_delta=-10, movement_type="stock_out"
            )
            await a.commit()
        await inventory.apply_stock_change(
            b, tenant_id=ids["t"], product_id=ids["p"], quantity_delta=-1, movement_type="stock_out"
        )
        await b.commit()
        assert held is not None
    async with factory() as db:
        assert float((await db.execute(select(m.Product.stock_qty))).scalar_one()) == 89


async def test_lock_row_asks_postgres_for_a_row_lock(world):
    factory, ids = world
    seen = []

    def record(state):
        seen.append(state.statement._for_update_arg)

    event.listen(Session, "do_orm_execute", record)
    try:
        async with factory() as db:
            await locks.lock_row(db, m.Product, ids["p"], ids["t"])
    finally:
        event.remove(Session, "do_orm_execute", record)
    assert seen[-1] is not None and seen[-1].key_share
