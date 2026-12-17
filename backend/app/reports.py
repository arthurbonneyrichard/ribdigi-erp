"""Operational and financial report aggregations."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import false as sql_false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json


def apply_store_scope(stmt, column, store_id: str | None, store_ids: list[str] | None):
    """Filter by a single store or an authorized IN-list. None/None = all tenant stores."""
    if store_id:
        return stmt.where(column == store_id)
    if store_ids is not None:
        if not store_ids:
            return stmt.where(sql_false())
        return stmt.where(column.in_(store_ids))
    return stmt


def apply_store_scope_or_unassigned(stmt, column, store_id: str | None, store_ids: list[str] | None):
    """Store filter that also keeps company-wide rows (`column IS NULL`)."""
    if store_id:
        return stmt.where(or_(column == store_id, column.is_(None)))
    if store_ids is not None:
        if not store_ids:
            return stmt.where(column.is_(None))
        return stmt.where(or_(column.in_(store_ids), column.is_(None)))
    return stmt


COMPLETED_SALE_STATUSES = ("posted", "sent", "partial", "paid", "overdue")


def _amount_base(obj, amount) -> float:
    """Document amount in tenant base at that row's stored exchange_rate."""
    from app.fx import doc_rate, to_base

    if obj is None:
        return money_json(amount)
    return to_base(money_json(amount), doc_rate(obj))


def _tx_base(tx, amount=None) -> float:
    """POS/legacy amount: convert only when a stored or payload rate exists."""
    from app.dashboard import _tx_amount_base

    return _tx_amount_base(tx, amount)


async def _linked_sales_invoices(
    db: AsyncSession, tenant_id: str, invoice_ids: set[str]
) -> dict[str, m.SalesInvoice]:
    ids = {str(i) for i in invoice_ids if i}
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(m.SalesInvoice).where(
                m.SalesInvoice.tenant_id == tenant_id,
                m.SalesInvoice.id.in_(list(ids)),
            )
        )
    ).scalars().all()
    return {str(row.id): row for row in rows}


async def _linked_purchase_invoices_by_po(
    db: AsyncSession, tenant_id: str, po_ids: set[str]
) -> dict[str, m.PurchaseInvoice]:
    """Earliest non-cancelled bill per PO — return amounts share that stored rate."""
    ids = {str(i) for i in po_ids if i}
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(m.PurchaseInvoice)
            .where(
                m.PurchaseInvoice.tenant_id == tenant_id,
                m.PurchaseInvoice.purchase_order_id.in_(list(ids)),
                m.PurchaseInvoice.status != "cancelled",
            )
            .order_by(m.PurchaseInvoice.created_at.asc())
        )
    ).scalars().all()
    out: dict[str, m.PurchaseInvoice] = {}
    for inv in rows:
        key = str(inv.purchase_order_id or "")
        if key and key not in out:
            out[key] = inv
    return out


def linked_sales_invoice_id(tx) -> str | None:
    """Invoice created for a register sale, when the payload records one."""
    payload = tx.payload if isinstance(getattr(tx, "payload", None), dict) else {}
    linked = payload.get("sales_invoice_id")
    if linked is None or str(linked).strip() == "":
        return None
    return str(linked)


def pos_counts_with_invoice(tx, invoice_ids: set[str]) -> bool:
    """True when this register sale is already included via its completed invoice."""
    linked = linked_sales_invoice_id(tx)
    return bool(linked and linked in invoice_ids)


def parse_date(value: str | datetime | None, *, end_of_day: bool = False) -> datetime | None:
    # Schema IsoDateQueryValue rejects blank/invalid on audit Query → 422; keep
    # defense-in-depth so other free-str date Query paths return **400** not **500**.
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            if len(text) == 10:
                dt = datetime.strptime(text, "%Y-%m-%d")
            else:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid date; use YYYY-MM-DD",
            ) from exc
    if end_of_day:
        return dt.replace(hour=23, minute=59, second=59, microsecond=999999)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def parse_datetime(value: str | datetime | None) -> datetime | None:
    """Like parse_date but keeps clock time (API key expiry / wall-clock stamps).

    Schema IsoDateQueryValue rejects blank/invalid → **422**; this remains
    defense-in-depth (**400**). Date-only `YYYY-MM-DD` → midnight; ISO datetime
    keeps hours/minutes (tz stripped to naive).
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is not None else value
    text = str(value).strip()
    if not text:
        return None
    try:
        if len(text) == 10:
            return datetime.strptime(text, "%Y-%m-%d")
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid datetime; use YYYY-MM-DD or ISO datetime",
        ) from exc


def day_bounds(day: datetime) -> tuple[datetime, datetime]:
    start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1) - timedelta(microseconds=1)
    return start, end


async def restaurant_completed_orders(
    db: AsyncSession,
    tenant_id: str,
    start: datetime,
    end: datetime,
    store_id: str | None,
    store_ids: list[str] | None,
) -> list[m.RestaurantOrder]:
    """Completed restaurant bills in a period. Other industries return an empty list."""
    tenant = await db.get(m.Tenant, tenant_id)
    from app.packages import canonicalize_industry

    if tenant is None or canonicalize_industry(getattr(tenant, "industry", None)) != "restaurant":
        return []
    when = func.coalesce(m.RestaurantOrder.completed_at, m.RestaurantOrder.created_at)
    stmt = select(m.RestaurantOrder).where(
        m.RestaurantOrder.tenant_id == tenant_id,
        m.RestaurantOrder.status == "completed",
        when >= start,
        when <= end,
    )
    stmt = apply_store_scope(stmt, m.RestaurantOrder.store_id, store_id, store_ids)
    return list((await db.execute(stmt)).scalars().all())


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1) - timedelta(microseconds=1)
    else:
        end = datetime(year, month + 1, 1) - timedelta(microseconds=1)
    return start, end


async def _resolve_sales_store(
    db: AsyncSession, tenant_id: str, store_id: str | None
) -> tuple[str | None, str | None]:
    """Validate optional store filter; returns (store_id, store_name)."""
    if not store_id:
        return None, None
    store = (
        await db.execute(
            select(m.Store).where(
                m.Store.tenant_id == tenant_id,
                m.Store.id == store_id,
            )
        )
    ).scalar_one_or_none()
    if not store:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Store not found")
    return store.id, store.name


async def sales_daily(
    db: AsyncSession,
    tenant_id: str,
    date: datetime | None = None,
    *,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    day = date or datetime.utcnow()
    start, end = day_bounds(day)
    store_id, store_name = await _resolve_sales_store(db, tenant_id, store_id)

    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
        m.SalesInvoice.posted_at >= start,
        m.SalesInvoice.posted_at <= end,
    )
    inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, store_id, store_ids)
    invoices = (await db.execute(inv_stmt)).scalars().all()

    pos_stmt = (
        select(m.Transaction, m.PosSession)
        .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        .where(
            m.Transaction.tenant_id == tenant_id,
            m.Transaction.tx_type == "pos_sale",
            m.Transaction.created_at >= start,
            m.Transaction.created_at <= end,
        )
    )
    pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, store_id, store_ids)
    counted_invoice_ids = {str(i.id) for i in invoices}
    pos_rows = [
        row
        for row in (await db.execute(pos_stmt)).all()
        if not pos_counts_with_invoice(row[0], counted_invoice_ids)
    ]

    invoice_total = sum(_amount_base(i, i.total_amount) for i in invoices)
    invoice_tax = sum(_amount_base(i, i.tax_amount) for i in invoices)
    invoice_discount = sum(_amount_base(i, i.discount_amount) for i in invoices)
    pos_total = sum(_tx_base(t) for t, _ in pos_rows)
    pos_tax = sum(_tx_base(t, t.tax) for t, _ in pos_rows)
    from app.restaurant import _restaurant_company, posted_till_returns

    restaurant_company = await _restaurant_company(db, tenant_id)
    till_returns = await posted_till_returns(
        db,
        tenant_id,
        start=start,
        end=end,
        inclusive_end=True,
        store_id=store_id,
        store_ids=store_ids,
    )
    returned = money_json(round(sum(money_json(row.total_amount) for row in till_returns), 2))
    returned_tax = money_json(round(sum(money_json(row.tax_amount or 0) for row in till_returns), 2))
    pos_total = money_json(round(pos_total - returned, 2))
    pos_tax = money_json(round(pos_tax - returned_tax, 2))
    till_discount = 0.0
    if restaurant_company:
        sale_by_id = {tx.id: tx for tx, _session in pos_rows}
        for tx in sale_by_id.values():
            till_discount = money_json(
                round(till_discount + money_json((tx.payload or {}).get("discount_amount") or 0), 2)
            )
        for ret in till_returns:
            sale = sale_by_id.get(ret.transaction_id)
            if sale is None:
                continue
            header = money_json((sale.payload or {}).get("discount_amount") or 0)
            gross = money_json(sale.total or 0)
            refunded = money_json(ret.total_amount or 0)
            if header > 0 and gross > 0 and refunded > 0:
                share = money_json(round(header * min(refunded, gross) / gross, 2))
                till_discount = money_json(round(till_discount - share, 2))
    table_orders = await restaurant_completed_orders(db, tenant_id, start, end, store_id, store_ids)
    table_total = 0.0
    table_tax = 0.0
    if table_orders:
        from app.restaurant import bill_parts, service_percent

        percent = await service_percent(db, tenant_id)
        for order in table_orders:
            table_total = money_json(round(table_total + money_json(order.total_amount), 2))
            _service, tax = bill_parts(money_json(order.subtotal), money_json(order.total_amount), percent)
            table_tax = money_json(round(table_tax + tax, 2))

    return {
        "date": start.date().isoformat(),
        "store_id": store_id,
        "store_name": store_name,
        "invoice_count": len(invoices),
        "pos_count": len(pos_rows),
        "invoice_revenue": money_json(round(invoice_total, 2)),
        "pos_revenue": money_json(round(pos_total, 2)),
        "restaurant_revenue": money_json(round(table_total, 2)),
        "total_revenue": money_json(round(invoice_total + pos_total + table_total, 2)),
        "tax": money_json(round(invoice_tax + pos_tax + table_tax, 2)),
        "discounts": money_json(round(invoice_discount + till_discount, 2)),
        # Invoice total_amount is already net of the header discount.
        "net_sales": money_json(round(invoice_total + pos_total + table_total, 2)),
        "returns_note": (
            "A restaurant till return comes off this total. The original receipt stays on the till report."
            if restaurant_company
            else (
                "Completed sales only. Header discounts are already taken out of revenue. "
                "Posted returns are listed on Sales returns and are not subtracted here."
            )
        ),
    }


async def sales_monthly(
    db: AsyncSession,
    tenant_id: str,
    year: int,
    month: int,
    *,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    start, end = month_bounds(year, month)
    store_id, store_name = await _resolve_sales_store(db, tenant_id, store_id)

    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
        m.SalesInvoice.posted_at >= start,
        m.SalesInvoice.posted_at <= end,
    )
    inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, store_id, store_ids)
    invoices = (await db.execute(inv_stmt)).scalars().all()

    pos_stmt = (
        select(m.Transaction, m.PosSession)
        .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        .where(
            m.Transaction.tenant_id == tenant_id,
            m.Transaction.tx_type == "pos_sale",
            m.Transaction.created_at >= start,
            m.Transaction.created_at <= end,
        )
    )
    pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, store_id, store_ids)
    counted_invoice_ids = {str(i.id) for i in invoices}
    pos_rows = [
        row
        for row in (await db.execute(pos_stmt)).all()
        if not pos_counts_with_invoice(row[0], counted_invoice_ids)
    ]

    by_day: dict[str, float] = defaultdict(float)
    for inv in invoices:
        stamped = inv.posted_at or inv.created_at
        if stamped is None:
            continue
        key = stamped.date().isoformat()
        by_day[key] += _amount_base(inv, inv.total_amount)
    for tx, _ in pos_rows:
        if tx.created_at is None:
            continue
        key = tx.created_at.date().isoformat()
        by_day[key] += _tx_base(tx)
    for order in await restaurant_completed_orders(db, tenant_id, start, end, store_id, store_ids):
        stamped = order.completed_at or order.created_at
        if stamped is None:
            continue
        by_day[stamped.date().isoformat()] += money_json(order.total_amount)
    from app.restaurant import posted_till_returns

    for ret in await posted_till_returns(
        db,
        tenant_id,
        start=start,
        end=end,
        inclusive_end=True,
        store_id=store_id,
        store_ids=store_ids,
    ):
        stamped = ret.posted_at or ret.created_at
        if stamped is None:
            continue
        key = stamped.date().isoformat()
        by_day[key] = money_json(round(by_day[key] - money_json(ret.total_amount), 2))

    total = sum(by_day.values())
    prev_year, prev_month = (year - 1, month) if month == 1 else (year, month - 1)
    prev = await sales_monthly_total(
        db, tenant_id, prev_year, prev_month, store_id=store_id, store_ids=store_ids
    )
    return {
        "year": year,
        "month": month,
        "store_id": store_id,
        "store_name": store_name,
        "invoice_count": len(invoices),
        "pos_count": len(pos_rows),
        "total_revenue": money_json(round(total, 2)),
        "previous_month_revenue": money_json(prev),
        "change_pct": (
            money_json(round(((total - prev) / prev) * 100, 2)) if prev else None
        ),
        "daily": [
            {"date": d, "revenue": money_json(round(money_json(v), 2))}
            for d, v in sorted(by_day.items())
        ],
    }


async def sales_monthly_total(
    db: AsyncSession,
    tenant_id: str,
    year: int,
    month: int,
    *,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> float:
    start, end = month_bounds(year, month)
    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
        m.SalesInvoice.posted_at >= start,
        m.SalesInvoice.posted_at <= end,
    )
    inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, store_id, store_ids)
    inv = 0.0
    for invoice in (await db.execute(inv_stmt)).scalars().all():
        inv = money_json(round(inv + _amount_base(invoice, invoice.total_amount), 2))

    counted_stmt = select(m.SalesInvoice.id).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(list(COMPLETED_SALE_STATUSES)),
        m.SalesInvoice.posted_at >= start,
        m.SalesInvoice.posted_at <= end,
    )
    counted_stmt = apply_store_scope(counted_stmt, m.SalesInvoice.store_id, store_id, store_ids)
    counted_invoice_ids = {str(row) for row in (await db.execute(counted_stmt)).scalars().all()}
    pos_tx_stmt = (
        select(m.Transaction)
        .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        .where(
            m.Transaction.tenant_id == tenant_id,
            m.Transaction.tx_type == "pos_sale",
            m.Transaction.created_at >= start,
            m.Transaction.created_at <= end,
        )
    )
    pos_tx_stmt = apply_store_scope(pos_tx_stmt, m.PosSession.store_id, store_id, store_ids)
    pos = 0.0
    for tx in (await db.execute(pos_tx_stmt)).scalars().all():
        if pos_counts_with_invoice(tx, counted_invoice_ids):
            continue
        pos = money_json(round(pos + _tx_base(tx), 2))
    table = 0.0
    for order in await restaurant_completed_orders(db, tenant_id, start, end, store_id, store_ids):
        table = money_json(round(table + money_json(order.total_amount), 2))
    from app.restaurant import posted_till_return_total

    returned = await posted_till_return_total(
        db,
        tenant_id,
        start=start,
        end=end,
        inclusive_end=True,
        store_id=store_id,
        store_ids=store_ids,
    )
    return money_json(round(inv + pos + table - returned, 2))


async def sales_by_product(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
    category_id: str | None = None,
    include_cost: bool = True,
) -> dict:
    """Product-wise quantity and revenue; optional store / category filters (BR-14.1)."""
    from app.packages import canonicalize_industry

    tenant = await db.get(m.Tenant, tenant_id)
    restaurant_company = tenant is not None and canonicalize_industry(getattr(tenant, "industry", None)) == "restaurant"
    category_name: str | None = None
    if category_id:
        cat = (
            await db.execute(
                select(m.ProductCategory).where(
                    m.ProductCategory.id == category_id,
                    m.ProductCategory.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not cat:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Category not found")
        category_name = cat.name

    if store_id:
        store = (
            await db.execute(
                select(m.Store).where(
                    m.Store.id == store_id,
                    m.Store.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not store:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Store not found")

    stmt = (
        select(m.SalesInvoiceItem, m.SalesInvoice, m.Product)
        .join(m.SalesInvoice, m.SalesInvoice.id == m.SalesInvoiceItem.sales_invoice_id)
        .join(m.Product, m.Product.id == m.SalesInvoiceItem.product_id)
        .where(
            m.SalesInvoiceItem.tenant_id == tenant_id,
            m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
        )
    )
    if from_date:
        stmt = stmt.where(m.SalesInvoice.posted_at >= from_date)
    if to_date:
        stmt = stmt.where(m.SalesInvoice.posted_at <= to_date)
    stmt = apply_store_scope(stmt, m.SalesInvoice.store_id, store_id, store_ids)
    if category_id:
        stmt = stmt.where(m.Product.category_id == category_id)
    rows = (await db.execute(stmt)).all()

    cat_ids = {p.category_id for _, _, p in rows if p.category_id}
    # Include POS payload items where possible
    pos_stmt = select(m.Transaction).where(
        m.Transaction.tenant_id == tenant_id,
        m.Transaction.tx_type == "pos_sale",
    )
    if from_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at >= from_date)
    if to_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at <= to_date)
    if store_id or store_ids is not None:
        pos_stmt = pos_stmt.join(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, store_id, store_ids)
        if store_id:
            pos_stmt = pos_stmt.where(m.PosSession.tenant_id == tenant_id)
    pos_txs = (await db.execute(pos_stmt)).scalars().all()

    product_cache: dict[str, m.Product] = {}
    for tx in pos_txs:
        for line in (tx.payload or {}).get("items") or []:
            pid = line.get("product_id")
            if not pid or pid in product_cache:
                continue
            product = await db.get(m.Product, pid)
            if product and product.tenant_id == tenant_id:
                product_cache[pid] = product
                if product.category_id:
                    cat_ids.add(product.category_id)

    cat_names: dict[str, str] = {}
    if cat_ids:
        for c in (
            await db.execute(
                select(m.ProductCategory).where(
                    m.ProductCategory.tenant_id == tenant_id,
                    m.ProductCategory.id.in_(list(cat_ids)),
                )
            )
        ).scalars().all():
            cat_names[c.id] = c.name

    brand_ids = {p.brand_id for _, _, p in rows if p.brand_id}
    brand_ids.update(p.brand_id for p in product_cache.values() if p.brand_id)
    brand_names: dict[str, str] = {}
    if brand_ids:
        for brand in (
            await db.execute(
                select(m.Brand).where(
                    m.Brand.tenant_id == tenant_id,
                    m.Brand.id.in_(list(brand_ids)),
                )
            )
        ).scalars().all():
            brand_names[brand.id] = brand.name

    counted_stmt = select(m.SalesInvoice.id).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(list(COMPLETED_SALE_STATUSES)),
    )
    if from_date:
        counted_stmt = counted_stmt.where(m.SalesInvoice.posted_at >= from_date)
    if to_date:
        counted_stmt = counted_stmt.where(m.SalesInvoice.posted_at <= to_date)
    counted_stmt = apply_store_scope(counted_stmt, m.SalesInvoice.store_id, store_id, store_ids)
    counted_invoice_ids = {str(row) for row in (await db.execute(counted_stmt)).scalars().all()}

    def _bucket(agg: dict[str, dict], product: m.Product) -> dict:
        return agg.setdefault(
            product.id,
            {
                "product_id": product.id,
                "name": product.name,
                "sku": product.sku,
                "barcode": product.barcode,
                "category_id": product.category_id,
                "category_name": cat_names.get(product.category_id or "", None),
                "brand_id": product.brand_id,
                "brand_name": brand_names.get(product.brand_id or "", None),
                "quantity": 0.0,
                "revenue": 0.0,
                "cost": 0.0,
                "profit": 0.0,
            },
        )

    agg: dict[str, dict] = {}
    for item, inv, product in rows:
        row = _bucket(agg, product)
        qty = money_json(item.quantity)
        row["quantity"] = money_json(round(row["quantity"] + qty, 3))
        row["revenue"] = money_json(round(row["revenue"] + _amount_base(inv, item.line_total), 2))
        unit_cost = money_json(product.cost_price) if product.cost_price is not None else None
        if unit_cost is not None:
            row["cost"] = money_json(round(row["cost"] + unit_cost * qty, 2))

    for tx in pos_txs:
        if pos_counts_with_invoice(tx, counted_invoice_ids):
            continue
        for line in (tx.payload or {}).get("items") or []:
            pid = line.get("product_id")
            if not pid:
                continue
            product = product_cache.get(pid)
            if not product:
                continue
            if category_id and product.category_id != category_id:
                continue
            row = _bucket(agg, product)
            qty = money_json(line.get("quantity") or 0)
            amount = (
                line.get("line_subtotal")
                if restaurant_company and line.get("line_subtotal") is not None
                else line.get("line_total")
                or (money_json(line.get("unit_price") or product.selling_price or 0) * qty)
            )
            revenue = _tx_base(tx, amount)
            row["quantity"] = money_json(round(row["quantity"] + qty, 3))
            row["revenue"] = money_json(round(row["revenue"] + revenue, 2))
            if restaurant_company:
                from app.restaurant import sale_line_cost

                row["cost"] = money_json(round(row["cost"] + await sale_line_cost(db, tenant_id, product.id, qty), 2))
            else:
                unit_cost = money_json(product.cost_price) if product.cost_price is not None else None
                if unit_cost is not None:
                    row["cost"] = money_json(round(row["cost"] + unit_cost * qty, 2))

    if from_date is not None and to_date is not None:
        menu_orders = await restaurant_completed_orders(
            db, tenant_id, from_date, to_date, store_id, store_ids
        )
    else:
        menu_orders = []
        tenant = await db.get(m.Tenant, tenant_id)
        from app.packages import canonicalize_industry

        if tenant is not None and canonicalize_industry(getattr(tenant, "industry", None)) == "restaurant":
            when = func.coalesce(m.RestaurantOrder.completed_at, m.RestaurantOrder.created_at)
            menu_stmt = select(m.RestaurantOrder).where(
                m.RestaurantOrder.tenant_id == tenant_id,
                m.RestaurantOrder.status == "completed",
            )
            if from_date is not None:
                menu_stmt = menu_stmt.where(when >= from_date)
            if to_date is not None:
                menu_stmt = menu_stmt.where(when <= to_date)
            menu_stmt = apply_store_scope(
                menu_stmt, m.RestaurantOrder.store_id, store_id, store_ids
            )
            menu_orders = list((await db.execute(menu_stmt)).scalars().all())
    if menu_orders:
        menu_lines = list(
            (
                await db.execute(
                    select(m.RestaurantOrderLine).where(
                        m.RestaurantOrderLine.tenant_id == tenant_id,
                        m.RestaurantOrderLine.order_id.in_([row.id for row in menu_orders]),
                    )
                )
            ).scalars().all()
        )
        missing_ids = {line.product_id for line in menu_lines if line.product_id and line.product_id not in product_cache}
        if missing_ids:
            for product in (
                await db.execute(
                    select(m.Product).where(
                        m.Product.tenant_id == tenant_id,
                        m.Product.id.in_(list(missing_ids)),
                    )
                )
            ).scalars().all():
                product_cache[product.id] = product
                if product.category_id and product.category_id not in cat_names:
                    cat_ids.add(product.category_id)
                if product.brand_id:
                    brand_ids.add(product.brand_id)
            if cat_ids - set(cat_names):
                for category in (
                    await db.execute(
                        select(m.ProductCategory).where(
                            m.ProductCategory.tenant_id == tenant_id,
                            m.ProductCategory.id.in_(list(cat_ids - set(cat_names))),
                        )
                    )
                ).scalars().all():
                    cat_names[category.id] = category.name
            if brand_ids - set(brand_names):
                for brand in (
                    await db.execute(
                        select(m.Brand).where(
                            m.Brand.tenant_id == tenant_id,
                            m.Brand.id.in_(list(brand_ids - set(brand_names))),
                        )
                    )
                ).scalars().all():
                    brand_names[brand.id] = brand.name
        for line in menu_lines:
            product = product_cache.get(line.product_id)
            if product is None:
                continue
            if category_id and product.category_id != category_id:
                continue
            row = _bucket(agg, product)
            qty = money_json(line.quantity)
            row["quantity"] = money_json(round(row["quantity"] + qty, 3))
            row["revenue"] = money_json(round(row["revenue"] + money_json(line.line_total), 2))
            from app.restaurant import sale_line_cost

            row["cost"] = money_json(round(row["cost"] + await sale_line_cost(db, tenant_id, product.id, qty), 2))

    if restaurant_company:
        from app.restaurant import posted_till_return_moves

        tx_by_id = {tx.id: tx for tx in pos_txs}

        def _returned_menu_net(payload: dict | None, product_id: str, return_qty: float) -> float | None:
            if not payload:
                return None
            for sold in payload.get("items") or []:
                if str(sold.get("product_id") or "") != str(product_id):
                    continue
                if sold.get("line_subtotal") is None:
                    return None
                sold_qty = money_json(sold.get("quantity") or 0)
                if sold_qty <= 0:
                    return None
                return money_json(round(money_json(sold.get("line_subtotal")) * return_qty / sold_qty, 2))
            return None

        for move in await posted_till_return_moves(
            db,
            tenant_id,
            start=from_date,
            end=to_date,
            inclusive_end=to_date is not None,
            store_id=store_id,
            store_ids=store_ids,
        ):
            product = product_cache.get(move["product_id"])
            if product is None:
                product = await db.get(m.Product, move["product_id"])
                if product is None or product.tenant_id != tenant_id:
                    continue
                product_cache[product.id] = product
            if category_id and product.category_id != category_id:
                continue
            row = _bucket(agg, product)
            sale = tx_by_id.get(move["transaction_id"])
            if sale is None and move.get("transaction_id"):
                sale = await db.get(m.Transaction, move["transaction_id"])
                if sale is None or sale.tenant_id != tenant_id:
                    sale = None
                else:
                    tx_by_id[sale.id] = sale
            cut = _returned_menu_net(
                sale.payload if sale is not None else None,
                move["product_id"],
                move["quantity"],
            )
            if cut is None:
                cut = move["revenue"]
            row["quantity"] = money_json(round(row["quantity"] - move["quantity"], 3))
            row["revenue"] = money_json(round(row["revenue"] - cut, 2))
            row["cost"] = money_json(round(row["cost"] - move["cost"], 2))

    products = sorted(agg.values(), key=lambda x: x["revenue"], reverse=True)
    for row in products:
        row["quantity"] = money_json(round(row["quantity"], 3))
        row["revenue"] = money_json(round(row["revenue"], 2))
        row["cost"] = money_json(round(row["cost"], 2))
        row["profit"] = money_json(round(row["revenue"] - row["cost"], 2))
    products = [
        row
        for row in products
        if abs(row["quantity"]) > 1e-9 or abs(row["revenue"]) > 0.004
    ]

    def _rollup(id_key: str, name_key: str, missing: str) -> list[dict]:
        buckets: dict[str, dict] = {}
        for product in products:
            key = str(product.get(id_key) or missing)
            bucket = buckets.setdefault(
                key,
                {
                    id_key: product.get(id_key),
                    name_key: product.get(name_key) or missing,
                    "quantity": 0.0,
                    "revenue": 0.0,
                    "cost": 0.0,
                    "profit": 0.0,
                },
            )
            bucket["quantity"] = money_json(round(bucket["quantity"] + product["quantity"], 3))
            bucket["revenue"] = money_json(round(bucket["revenue"] + product["revenue"], 2))
            bucket["cost"] = money_json(round(bucket["cost"] + product["cost"], 2))
            bucket["profit"] = money_json(round(bucket["profit"] + product["profit"], 2))
        return sorted(buckets.values(), key=lambda row: row["revenue"], reverse=True)

    categories = _rollup("category_id", "category_name", "Uncategorised")
    brands = _rollup("brand_id", "brand_name", "Unbranded")
    payload = {
        "from_date": from_date.isoformat() if from_date else None,
        "to_date": to_date.isoformat() if to_date else None,
        "store_id": store_id,
        "category_id": category_id,
        "category_name": category_name,
        "products": products,
        "categories": categories,
        "brands": brands,
        "total_revenue": money_json(round(sum(p["revenue"] for p in products), 2)),
        "total_quantity": money_json(round(sum(p["quantity"] for p in products), 3)),
        "include_cost": include_cost,
        "returns_note": (
            "Completed sales only. Posted returns are listed on Sales returns and are not subtracted here."
        ),
    }
    if include_cost:
        payload["total_cost"] = money_json(round(sum(p["cost"] for p in products), 2))
        payload["total_profit"] = money_json(round(sum(p["profit"] for p in products), 2))
        return payload
    for row in (*products, *categories, *brands):
        row.pop("cost", None)
        row.pop("profit", None)
    return payload


async def sales_by_customer(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
    limit: int | None = None,
) -> dict:
    """Aggregate posted invoices + POS sales by customer (BR-14.1).

    Ranked by revenue (top customers). Frequency = sale_count.
    Walk-in / missing party buckets as ``customer_id=null`` / name Walk-in.
    Optional ``store_id`` scopes invoices by ``SalesInvoice.store_id`` and POS by session store.
    """

    if store_id:
        store = (
            await db.execute(
                select(m.Store).where(
                    m.Store.id == store_id,
                    m.Store.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not store:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Store not found")

    def _bucket(agg: dict[str, dict], customer_id: str | None) -> dict:
        key = customer_id or "walk_in"
        return agg.setdefault(
            key,
            {
                "customer_id": None if key == "walk_in" else key,
                "name": "Walk-in",
                "email": None,
                "phone": None,
                "invoice_count": 0,
                "invoice_revenue": 0.0,
                "invoice_tax": 0.0,
                "pos_count": 0,
                "pos_revenue": 0.0,
                "pos_tax": 0.0,
                "sale_count": 0,
                "revenue": 0.0,
                "tax": 0.0,
                "avg_ticket": 0.0,
            },
        )

    agg: dict[str, dict] = {}

    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
    )
    if from_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at >= from_date)
    if to_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at <= to_date)
    inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, store_id, store_ids)
    customer_invoices = (await db.execute(inv_stmt)).scalars().all()
    counted_invoice_ids = {str(inv.id) for inv in customer_invoices}
    for inv in customer_invoices:
        row = _bucket(agg, inv.customer_id)
        total = _amount_base(inv, inv.total_amount)
        tax = _amount_base(inv, inv.tax_amount)
        row["invoice_count"] += 1
        row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
        row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    pos_stmt = select(m.Transaction).where(
        m.Transaction.tenant_id == tenant_id,
        m.Transaction.tx_type == "pos_sale",
    )
    if from_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at >= from_date)
    if to_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at <= to_date)
    if store_id or store_ids is not None:
        pos_stmt = pos_stmt.join(m.PosSession, m.PosSession.id == m.Transaction.session_id).where(
            m.PosSession.tenant_id == tenant_id,
        )
        pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, store_id, store_ids)
    for tx in (await db.execute(pos_stmt)).scalars().all():
        if pos_counts_with_invoice(tx, counted_invoice_ids):
            continue
        row = _bucket(agg, tx.party_id)
        total = _tx_base(tx)
        tax = _tx_base(tx, tx.tax)
        row["pos_count"] += 1
        row["pos_revenue"] = money_json(round(row["pos_revenue"] + total, 2))
        row["pos_tax"] = money_json(round(row["pos_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    from app.restaurant import _restaurant_company, posted_till_returns

    restaurant_company = await _restaurant_company(db, tenant_id)
    if restaurant_company:
        for ret in await posted_till_returns(
            db,
            tenant_id,
            start=from_date,
            end=to_date,
            inclusive_end=to_date is not None,
            store_id=store_id,
            store_ids=store_ids,
        ):
            amount = money_json(ret.total_amount or 0)
            if amount <= 0:
                continue
            tax = money_json(ret.tax_amount or 0)
            row = _bucket(agg, ret.customer_id)
            row["pos_revenue"] = money_json(round(row["pos_revenue"] - amount, 2))
            row["revenue"] = money_json(round(row["revenue"] - amount, 2))
            row["pos_tax"] = money_json(round(row["pos_tax"] - tax, 2))
            row["tax"] = money_json(round(row["tax"] - tax, 2))
        from app.restaurant import bill_parts, service_percent

        percent = await service_percent(db, tenant_id)
        when = func.coalesce(m.RestaurantOrder.completed_at, m.RestaurantOrder.created_at)
        bill_stmt = select(m.RestaurantOrder).where(
            m.RestaurantOrder.tenant_id == tenant_id,
            m.RestaurantOrder.status == "completed",
        )
        if from_date:
            bill_stmt = bill_stmt.where(when >= from_date)
        if to_date:
            bill_stmt = bill_stmt.where(when <= to_date)
        bill_stmt = apply_store_scope(
            bill_stmt, m.RestaurantOrder.store_id, store_id, store_ids
        )
        for order in (await db.execute(bill_stmt)).scalars().all():
            guest = (order.customer_name or "").strip()
            if guest:
                key = f"bill:{guest.casefold()}"
                row = agg.setdefault(
                    key,
                    {
                        "customer_id": None,
                        "name": guest,
                        "email": None,
                        "phone": None,
                        "invoice_count": 0,
                        "invoice_revenue": 0.0,
                        "invoice_tax": 0.0,
                        "pos_count": 0,
                        "pos_revenue": 0.0,
                        "pos_tax": 0.0,
                        "sale_count": 0,
                        "revenue": 0.0,
                        "tax": 0.0,
                        "avg_ticket": 0.0,
                    },
                )
            else:
                row = _bucket(agg, None)
            total = money_json(order.total_amount or 0)
            _, tax = bill_parts(order.subtotal or 0, total, percent)
            row["invoice_count"] += 1
            row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
            row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
            row["sale_count"] += 1
            row["revenue"] = money_json(round(row["revenue"] + total, 2))
            row["tax"] = money_json(round(row["tax"] + tax, 2))

    party_ids = [k for k in agg.keys() if k != "walk_in" and not str(k).startswith("bill:")]
    if party_ids:
        parties = (
            await db.execute(
                select(m.Party).where(
                    m.Party.tenant_id == tenant_id,
                    m.Party.id.in_(party_ids),
                )
            )
        ).scalars().all()
        by_id = {p.id: p for p in parties}
        for key, row in agg.items():
            if key == "walk_in":
                continue
            party = by_id.get(key)
            if party:
                row["name"] = party.name
                row["email"] = party.email
                row["phone"] = party.phone

    for row in agg.values():
        row["avg_ticket"] = (
            money_json(round(row["revenue"] / row["sale_count"], 2))
            if row["sale_count"]
            else money_json(0)
        )
        for key in (
            "invoice_revenue",
            "invoice_tax",
            "pos_revenue",
            "pos_tax",
            "revenue",
            "tax",
        ):
            row[key] = money_json(round(row[key], 2))

    customers = sorted(agg.values(), key=lambda x: x["revenue"], reverse=True)
    if limit is not None and limit > 0:
        customers = customers[:limit]
    return {
        "from_date": from_date,
        "to_date": to_date,
        "store_id": store_id,
        "returns_note": (
            "A restaurant till return comes off this customer. The original receipt stays on the till report."
            if restaurant_company
            else "Posted returns are listed on Sales returns and are not subtracted here."
        ),
        "customers": customers,
        "total_revenue": money_json(round(sum(c["revenue"] for c in customers), 2)),
        "total_sales": sum(c["sale_count"] for c in customers),
        "invoice_revenue": money_json(round(sum(c["invoice_revenue"] for c in customers), 2)),
        "pos_revenue": money_json(round(sum(c["pos_revenue"] for c in customers), 2)),
        "customer_count": len(customers),
    }


RETURN_REPORT_STATUSES = frozenset({"draft", "posted", "cancelled"})


async def sales_returns_summary(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    customer_id: str | None = None,
    reason: str | None = None,
    status: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Sales return summary by period / reason / customer (BR-14.1).

    Optional ``store_id`` scopes an invoice return to that invoice's store and a till return to the store on the original receipt.
    """
    from app.sales_docs import RETURN_REASONS

    store_id, store_name = await _resolve_sales_store(db, tenant_id, store_id)

    # Schema SalesReturnReportReasonValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter / blank→all).
    if reason is not None:
        key = (reason or "").strip().lower()
        if not key:
            reason = None
        elif key not in RETURN_REASONS:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail=f"reason must be one of {sorted(RETURN_REASONS)}",
            )
        else:
            reason = key
    # Schema ReturnReportStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter / blank→all).
    if status is not None:
        key = (status or "").strip().lower()
        if not key:
            status = None
        elif key not in RETURN_REPORT_STATUSES:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail="status must be draft, posted, or cancelled",
            )
        else:
            status = key

    stmt = (
        select(m.SalesReturn, m.Party)
        .outerjoin(m.Party, m.Party.id == m.SalesReturn.customer_id)
        .where(m.SalesReturn.tenant_id == tenant_id)
        .order_by(m.SalesReturn.created_at.desc())
    )
    if store_id or store_ids is not None:
        stmt = stmt.outerjoin(
            m.SalesInvoice, m.SalesInvoice.id == m.SalesReturn.sales_invoice_id
        )
        stmt = stmt.outerjoin(m.Transaction, m.Transaction.id == m.SalesReturn.transaction_id)
        stmt = stmt.outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        stmt = apply_store_scope(
            stmt,
            func.coalesce(m.SalesInvoice.store_id, m.PosSession.store_id),
            store_id,
            store_ids,
        )
    if customer_id:
        stmt = stmt.where(m.SalesReturn.customer_id == customer_id)
    if reason:
        stmt = stmt.where(m.SalesReturn.reason == reason)
    if status:
        stmt = stmt.where(m.SalesReturn.status == status)
    if from_date:
        stmt = stmt.where(m.SalesReturn.created_at >= from_date)
    if to_date:
        stmt = stmt.where(m.SalesReturn.created_at <= to_date)

    rows = (await db.execute(stmt)).all()
    invoices = await _linked_sales_invoices(
        db, tenant_id, {ret.sales_invoice_id for ret, _ in rows}
    )
    by_reason: dict[str, dict] = {}
    by_status: dict[str, int] = defaultdict(int)
    by_customer: dict[str, dict] = {}
    returns: list[dict] = []
    total_amount = 0.0
    posted_amount = 0.0
    total_qty = 0.0
    refunded_total = 0.0

    for ret, party in rows:
        items = (
            await db.execute(
                select(m.SalesReturnItem).where(
                    m.SalesReturnItem.tenant_id == tenant_id,
                    m.SalesReturnItem.sales_return_id == ret.id,
                )
            )
        ).scalars().all()
        qty = money_json(round(sum(money_json(i.quantity) for i in items), 3))
        fx_src = invoices.get(str(ret.sales_invoice_id or ""))
        amount = _amount_base(fx_src, ret.total_amount)
        refunded = _amount_base(fx_src, ret.refunded_amount)
        subtotal = _amount_base(fx_src, ret.subtotal)
        tax_amount = _amount_base(fx_src, ret.tax_amount)
        total_amount += amount
        total_qty += qty
        refunded_total += refunded
        by_status[ret.status] += 1
        if ret.status == "posted":
            posted_amount += amount

        reason_row = by_reason.setdefault(
            ret.reason or "other",
            {"reason": ret.reason or "other", "return_count": 0, "total_amount": 0.0, "quantity": 0.0},
        )
        reason_row["return_count"] += 1
        reason_row["total_amount"] = money_json(round(reason_row["total_amount"] + amount, 2))
        reason_row["quantity"] = money_json(round(reason_row["quantity"] + qty, 3))

        cust_id = party.id if party else None
        cust_name = party.name if party else "Walk-in (till)"
        cust = by_customer.setdefault(
            cust_id or "walk-in",
            {
                "customer_id": cust_id,
                "name": cust_name,
                "return_count": 0,
                "total_amount": 0.0,
                "quantity": 0.0,
            },
        )
        cust["return_count"] += 1
        cust["total_amount"] = money_json(round(cust["total_amount"] + amount, 2))
        cust["quantity"] = money_json(round(cust["quantity"] + qty, 3))

        returns.append(
            {
                "id": ret.id,
                "return_number": ret.return_number,
                "credit_note_number": ret.credit_note_number,
                "customer_id": cust_id,
                "customer_name": cust_name,
                "status": ret.status,
                "reason": ret.reason,
                "restock": bool(ret.restock),
                "settlement_method": ret.settlement_method,
                "quantity": qty,
                "subtotal": subtotal,
                "tax_amount": tax_amount,
                "total_amount": amount,
                "refunded_amount": refunded,
                "sales_invoice_id": ret.sales_invoice_id,
                "transaction_id": ret.transaction_id,
                "posted_at": ret.posted_at,
                "created_at": ret.created_at,
            }
        )

    for bill in await _restaurant_bill_refunds(
        db,
        tenant_id,
        from_date=from_date,
        to_date=to_date,
        customer_id=customer_id,
        reason=reason,
        status=status,
        store_id=store_id,
        store_ids=store_ids,
    ):
        amount = bill["total_amount"]
        qty = bill["quantity"]
        total_amount += amount
        total_qty += qty
        refunded_total += amount
        posted_amount += amount
        by_status["refunded"] = by_status.get("refunded", 0) + 1
        reason_row = by_reason.setdefault(
            "table_bill",
            {"reason": "table_bill", "return_count": 0, "total_amount": 0.0, "quantity": 0.0},
        )
        reason_row["return_count"] += 1
        reason_row["total_amount"] = money_json(round(reason_row["total_amount"] + amount, 2))
        reason_row["quantity"] = money_json(round(reason_row["quantity"] + qty, 3))
        cust_name = bill["customer_name"] or "No customer"
        cust = by_customer.setdefault(
            f"bill:{bill['id']}",
            {
                "customer_id": None,
                "name": cust_name,
                "return_count": 0,
                "total_amount": 0.0,
                "quantity": 0.0,
            },
        )
        cust["return_count"] += 1
        cust["total_amount"] = money_json(round(cust["total_amount"] + amount, 2))
        cust["quantity"] = money_json(round(cust["quantity"] + qty, 3))
        returns.append(bill)

    reasons = sorted(by_reason.values(), key=lambda x: x["total_amount"], reverse=True)
    customers = sorted(by_customer.values(), key=lambda x: x["total_amount"], reverse=True)
    for row in reasons:
        row["total_amount"] = money_json(round(row["total_amount"], 2))
        row["quantity"] = money_json(round(row["quantity"], 3))
    for row in customers:
        row["total_amount"] = money_json(round(row["total_amount"], 2))
        row["quantity"] = money_json(round(row["quantity"], 3))
    return {
        "from_date": from_date,
        "to_date": to_date,
        "customer_id": customer_id,
        "reason": reason,
        "status": status,
        "store_id": store_id,
        "store_name": store_name,
        "return_count": len(returns),
        "total_amount": money_json(round(total_amount, 2)),
        "posted_amount": money_json(round(posted_amount, 2)),
        "total_quantity": money_json(round(total_qty, 3)),
        "refunded_amount": money_json(round(refunded_total, 2)),
        "by_status": dict(by_status),
        "by_reason": reasons,
        "by_customer": customers,
        "returns": returns,
    }


async def _restaurant_bill_refunds(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None,
    to_date: datetime | None,
    customer_id: str | None,
    reason: str | None,
    status: str | None,
    store_id: str | None,
    store_ids: list[str] | None,
) -> list[dict]:
    """Refunded table bills. They have no sales-return row. Other industries add nothing."""
    from app.packages import canonicalize_industry

    if customer_id or reason or status:
        return []
    tenant = await db.get(m.Tenant, tenant_id)
    if tenant is None or canonicalize_industry(getattr(tenant, "industry", None)) != "restaurant":
        return []
    stmt = select(m.RestaurantOrder).where(
        m.RestaurantOrder.tenant_id == tenant_id,
        m.RestaurantOrder.status == "refunded",
    )
    stmt = apply_store_scope(stmt, m.RestaurantOrder.store_id, store_id, store_ids)
    orders = list((await db.execute(stmt)).scalars().all())
    if not orders:
        return []
    order_ids = [order.id for order in orders]
    refunded_at: dict[str, datetime] = {}
    for entity_id, created_at in (
        await db.execute(
            select(m.AuditLog.entity_id, m.AuditLog.created_at).where(
                m.AuditLog.tenant_id == tenant_id,
                m.AuditLog.action == "restaurant_order_refunded",
                m.AuditLog.entity_id.in_(order_ids),
            )
        )
    ).all():
        if entity_id and created_at and (entity_id not in refunded_at or created_at > refunded_at[entity_id]):
            refunded_at[entity_id] = created_at
    qty_by_order: dict[str, float] = {}
    for order_id, qty in (
        await db.execute(
            select(m.RestaurantOrderLine.order_id, func.coalesce(func.sum(m.RestaurantOrderLine.quantity), 0))
            .where(
                m.RestaurantOrderLine.tenant_id == tenant_id,
                m.RestaurantOrderLine.order_id.in_(order_ids),
            )
            .group_by(m.RestaurantOrderLine.order_id)
        )
    ).all():
        qty_by_order[order_id] = money_json(qty or 0)
    rows: list[dict] = []
    for order in orders:
        when = refunded_at.get(order.id) or order.completed_at or order.created_at
        if when is None:
            continue
        if from_date is not None and when < from_date:
            continue
        if to_date is not None and when > to_date:
            continue
        amount = money_json(order.total_amount)
        qty = qty_by_order.get(order.id, 0.0)
        rows.append(
            {
                "id": order.id,
                "return_number": order.order_number,
                "credit_note_number": None,
                "customer_id": None,
                "customer_name": (order.customer_name or "").strip() or "No customer",
                "status": "refunded",
                "reason": "table_bill",
                "restock": True,
                "settlement_method": order.payment_method or "cash",
                "quantity": qty,
                "subtotal": money_json(order.subtotal),
                "tax_amount": money_json(round(amount - money_json(order.subtotal), 2)),
                "total_amount": amount,
                "refunded_amount": amount,
                "sales_invoice_id": None,
                "transaction_id": None,
                "posted_at": when,
                "created_at": when,
            }
        )
    rows.sort(key=lambda row: row["created_at"] or datetime.min, reverse=True)
    return rows


async def _resolve_department_filter(
    db: AsyncSession, tenant_id: str, department_id: str | None
) -> tuple[str | None, str | None, set[str] | None]:
    """Validate department and return (id, name, user_ids). user_ids is None when unfiltered."""
    if not department_id:
        return None, None, None
    from fastapi import HTTPException

    dept = (
        await db.execute(
            select(m.Department).where(
                m.Department.tenant_id == tenant_id,
                m.Department.id == department_id,
            )
        )
    ).scalar_one_or_none()
    if not dept:
        raise HTTPException(status_code=404, detail="Department not found")
    user_ids = set(
        (
            await db.execute(
                select(m.User.id).where(
                    m.User.tenant_id == tenant_id,
                    m.User.department_id == department_id,
                )
            )
        )
        .scalars()
        .all()
    )
    return dept.id, dept.name, user_ids


async def sales_by_salesperson(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    department_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Aggregate posted invoices + POS sales by salesperson (invoice created_by / POS session user).

    Optional ``store_id`` scopes invoices by ``SalesInvoice.store_id`` and POS by session store.
    """
    dept_id, dept_name, dept_user_ids = await _resolve_department_filter(
        db, tenant_id, department_id
    )
    store_name = None
    if store_id:
        store = (
            await db.execute(
                select(m.Store).where(
                    m.Store.tenant_id == tenant_id,
                    m.Store.id == store_id,
                )
            )
        ).scalar_one_or_none()
        if not store:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Store not found")
        store_id = store.id
        store_name = store.name

    def _bucket(agg: dict[str, dict], user_id: str | None) -> dict:
        key = user_id or "unknown"
        return agg.setdefault(
            key,
            {
                "user_id": None if key == "unknown" else key,
                "full_name": "Unknown",
                "email": None,
                "role": None,
                "department_id": None,
                "department_name": None,
                "invoice_count": 0,
                "invoice_revenue": 0.0,
                "invoice_tax": 0.0,
                "pos_count": 0,
                "pos_revenue": 0.0,
                "pos_tax": 0.0,
                "sale_count": 0,
                "revenue": 0.0,
                "tax": 0.0,
                "avg_ticket": 0.0,
            },
        )

    agg: dict[str, dict] = {}

    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
    )
    if from_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at >= from_date)
    if to_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at <= to_date)
    inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, store_id, store_ids)
    if dept_user_ids is not None:
        if not dept_user_ids:
            inv_stmt = inv_stmt.where(m.SalesInvoice.id == None)  # noqa: E711 — empty dept membership
        else:
            inv_stmt = inv_stmt.where(m.SalesInvoice.created_by.in_(dept_user_ids))
    staff_invoices = (await db.execute(inv_stmt)).scalars().all()
    counted_invoice_ids = {str(inv.id) for inv in staff_invoices}
    for inv in staff_invoices:
        row = _bucket(agg, inv.created_by)
        total = _amount_base(inv, inv.total_amount)
        tax = _amount_base(inv, inv.tax_amount)
        row["invoice_count"] += 1
        row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
        row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    pos_stmt = (
        select(m.Transaction, m.PosSession)
        .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        .where(
            m.Transaction.tenant_id == tenant_id,
            m.Transaction.tx_type == "pos_sale",
        )
    )
    if from_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at >= from_date)
    if to_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at <= to_date)
    pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, store_id, store_ids)
    if dept_user_ids is not None:
        if not dept_user_ids:
            pos_stmt = pos_stmt.where(m.Transaction.id == None)  # noqa: E711
        else:
            pos_stmt = pos_stmt.where(m.PosSession.user_id.in_(dept_user_ids))
    for tx, session in (await db.execute(pos_stmt)).all():
        if pos_counts_with_invoice(tx, counted_invoice_ids):
            continue
        user_id = session.user_id if session else None
        row = _bucket(agg, user_id)
        total = _tx_base(tx)
        tax = _tx_base(tx, tx.tax)
        row["pos_count"] += 1
        row["pos_revenue"] = money_json(round(row["pos_revenue"] + total, 2))
        row["pos_tax"] = money_json(round(row["pos_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    from app.restaurant import _restaurant_company, posted_till_returns

    restaurant_company = await _restaurant_company(db, tenant_id)
    if restaurant_company:
        staff_returns = await posted_till_returns(
            db,
            tenant_id,
            start=from_date,
            end=to_date,
            inclusive_end=to_date is not None,
            store_id=store_id,
            store_ids=store_ids,
        )
        sale_ids = [ret.transaction_id for ret in staff_returns if ret.transaction_id]
        cashier_by_sale: dict[str, str | None] = {}
        if sale_ids:
            cashier_rows = (
                await db.execute(
                    select(m.Transaction.id, m.PosSession.user_id)
                    .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
                    .where(
                        m.Transaction.tenant_id == tenant_id,
                        m.Transaction.id.in_(sale_ids),
                    )
                )
            ).all()
            cashier_by_sale = {sale_id: user_id for sale_id, user_id in cashier_rows}
        allowed_staff = set(dept_user_ids) if dept_user_ids is not None else None
        for ret in staff_returns:
            amount = money_json(ret.total_amount or 0)
            if amount <= 0:
                continue
            cashier = cashier_by_sale.get(ret.transaction_id) or ret.created_by
            if allowed_staff is not None and cashier not in allowed_staff:
                continue
            tax = money_json(ret.tax_amount or 0)
            row = _bucket(agg, cashier)
            row["pos_revenue"] = money_json(round(row["pos_revenue"] - amount, 2))
            row["revenue"] = money_json(round(row["revenue"] - amount, 2))
            row["pos_tax"] = money_json(round(row["pos_tax"] - tax, 2))
            row["tax"] = money_json(round(row["tax"] - tax, 2))
        from app.restaurant import bill_parts, service_percent

        percent = await service_percent(db, tenant_id)
        when = func.coalesce(m.RestaurantOrder.completed_at, m.RestaurantOrder.created_at)
        bill_stmt = select(m.RestaurantOrder).where(
            m.RestaurantOrder.tenant_id == tenant_id,
            m.RestaurantOrder.status == "completed",
        )
        if from_date:
            bill_stmt = bill_stmt.where(when >= from_date)
        if to_date:
            bill_stmt = bill_stmt.where(when <= to_date)
        bill_stmt = apply_store_scope(
            bill_stmt, m.RestaurantOrder.store_id, store_id, store_ids
        )
        for order in (await db.execute(bill_stmt)).scalars().all():
            if allowed_staff is not None and order.created_by not in allowed_staff:
                continue
            total = money_json(order.total_amount or 0)
            _, tax = bill_parts(order.subtotal or 0, total, percent)
            row = _bucket(agg, order.created_by)
            row["invoice_count"] += 1
            row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
            row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
            row["sale_count"] += 1
            row["revenue"] = money_json(round(row["revenue"] + total, 2))
            row["tax"] = money_json(round(row["tax"] + tax, 2))

    user_ids = [k for k in agg.keys() if k != "unknown"]
    dept_names: dict[str, str] = {}
    if user_ids:
        users = (
            await db.execute(
                select(m.User).where(
                    m.User.tenant_id == tenant_id,
                    m.User.id.in_(user_ids),
                )
            )
        ).scalars().all()
        by_id = {u.id: u for u in users}
        need_depts = {u.department_id for u in users if u.department_id}
        if need_depts:
            depts = (
                await db.execute(
                    select(m.Department).where(
                        m.Department.tenant_id == tenant_id,
                        m.Department.id.in_(need_depts),
                    )
                )
            ).scalars().all()
            dept_names = {d.id: d.name for d in depts}
        for key, row in agg.items():
            if key == "unknown":
                continue
            user = by_id.get(key)
            if user:
                row["full_name"] = user.full_name
                row["email"] = user.email
                row["role"] = user.role
                row["department_id"] = user.department_id
                row["department_name"] = dept_names.get(user.department_id or "", None)

    for row in agg.values():
        row["avg_ticket"] = (
            money_json(round(row["revenue"] / row["sale_count"], 2))
            if row["sale_count"]
            else money_json(0)
        )
        for key in (
            "invoice_revenue",
            "invoice_tax",
            "pos_revenue",
            "pos_tax",
            "revenue",
            "tax",
        ):
            row[key] = money_json(round(row[key], 2))

    salespeople = sorted(agg.values(), key=lambda x: x["revenue"], reverse=True)
    return {
        "from_date": from_date,
        "to_date": to_date,
        "department_id": dept_id,
        "department_name": dept_name,
        "store_id": store_id,
        "store_name": store_name,
        "returns_note": (
            "A restaurant till return comes off this staff member. The original receipt stays on the till report."
            if restaurant_company
            else "Posted returns are listed on Sales returns and are not subtracted here."
        ),
        "salespeople": salespeople,
        "total_revenue": money_json(round(sum(s["revenue"] for s in salespeople), 2)),
        "total_sales": sum(s["sale_count"] for s in salespeople),
        "invoice_revenue": money_json(
            round(sum(s["invoice_revenue"] for s in salespeople), 2)
        ),
        "pos_revenue": money_json(round(sum(s["pos_revenue"] for s in salespeople), 2)),
    }


async def sales_by_store(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    department_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Aggregate posted invoices + POS sales by store (invoice.store_id / POS session.store_id)."""
    dept_id, dept_name, dept_user_ids = await _resolve_department_filter(
        db, tenant_id, department_id
    )

    def _bucket(agg: dict[str, dict], store_id: str | None) -> dict:
        key = store_id or "unknown"
        return agg.setdefault(
            key,
            {
                "store_id": None if key == "unknown" else key,
                "name": "Unassigned",
                "code": None,
                "invoice_count": 0,
                "invoice_revenue": 0.0,
                "invoice_tax": 0.0,
                "pos_count": 0,
                "pos_revenue": 0.0,
                "pos_tax": 0.0,
                "sale_count": 0,
                "revenue": 0.0,
                "tax": 0.0,
                "avg_ticket": 0.0,
            },
        )

    agg: dict[str, dict] = {}

    # Seed active stores so zero-activity locations still appear.
    stores = (
        await db.execute(
            select(m.Store).where(m.Store.tenant_id == tenant_id).order_by(m.Store.name)
        )
    ).scalars().all()
    if store_ids is not None:
        allowed = set(store_ids)
        stores = [store for store in stores if store.id in allowed]
    for store in stores:
        row = _bucket(agg, store.id)
        row["name"] = store.name
        row["code"] = store.code

    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
    )
    if from_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at >= from_date)
    if to_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at <= to_date)
    if dept_user_ids is not None:
        if not dept_user_ids:
            inv_stmt = inv_stmt.where(m.SalesInvoice.id == None)  # noqa: E711 — empty dept membership
        else:
            inv_stmt = inv_stmt.where(m.SalesInvoice.created_by.in_(dept_user_ids))
    inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, None, store_ids)
    store_invoices = (await db.execute(inv_stmt)).scalars().all()
    counted_invoice_ids = {str(inv.id) for inv in store_invoices}
    for inv in store_invoices:
        row = _bucket(agg, inv.store_id)
        total = _amount_base(inv, inv.total_amount)
        tax = _amount_base(inv, inv.tax_amount)
        row["invoice_count"] += 1
        row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
        row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    pos_stmt = (
        select(m.Transaction, m.PosSession)
        .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        .where(
            m.Transaction.tenant_id == tenant_id,
            m.Transaction.tx_type == "pos_sale",
        )
    )
    if from_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at >= from_date)
    if to_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at <= to_date)
    if dept_user_ids is not None:
        if not dept_user_ids:
            pos_stmt = pos_stmt.where(m.Transaction.id == None)  # noqa: E711
        else:
            pos_stmt = pos_stmt.where(m.PosSession.user_id.in_(dept_user_ids))
    pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, None, store_ids)
    for tx, session in (await db.execute(pos_stmt)).all():
        if pos_counts_with_invoice(tx, counted_invoice_ids):
            continue
        store_id = session.store_id if session else None
        row = _bucket(agg, store_id)
        total = _tx_base(tx)
        tax = _tx_base(tx, tx.tax)
        row["pos_count"] += 1
        row["pos_revenue"] = money_json(round(row["pos_revenue"] + total, 2))
        row["pos_tax"] = money_json(round(row["pos_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    from app.restaurant import _restaurant_company, posted_till_returns

    restaurant_company = await _restaurant_company(db, tenant_id)
    if restaurant_company:
        store_returns = await posted_till_returns(
            db,
            tenant_id,
            start=from_date,
            end=to_date,
            inclusive_end=to_date is not None,
        )
        sale_ids = [ret.transaction_id for ret in store_returns if ret.transaction_id]
        sale_store: dict[str, tuple[str | None, str | None]] = {}
        if sale_ids:
            sale_rows = (
                await db.execute(
                    select(m.Transaction.id, m.PosSession.store_id, m.PosSession.user_id)
                    .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
                    .where(
                        m.Transaction.tenant_id == tenant_id,
                        m.Transaction.id.in_(sale_ids),
                    )
                )
            ).all()
            sale_store = {sale_id: (row_store, user_id) for sale_id, row_store, user_id in sale_rows}
        allowed_staff = set(dept_user_ids) if dept_user_ids is not None else None
        allowed_stores = set(store_ids) if store_ids is not None else None
        for ret in store_returns:
            amount = money_json(ret.total_amount or 0)
            if amount <= 0:
                continue
            row_store, cashier = sale_store.get(ret.transaction_id, (None, ret.created_by))
            if allowed_staff is not None and cashier not in allowed_staff:
                continue
            if allowed_stores is not None and row_store not in allowed_stores:
                continue
            tax = money_json(ret.tax_amount or 0)
            row = _bucket(agg, row_store)
            row["pos_revenue"] = money_json(round(row["pos_revenue"] - amount, 2))
            row["revenue"] = money_json(round(row["revenue"] - amount, 2))
            row["pos_tax"] = money_json(round(row["pos_tax"] - tax, 2))
            row["tax"] = money_json(round(row["tax"] - tax, 2))
        from app.restaurant import bill_parts, service_percent

        percent = await service_percent(db, tenant_id)
        when = func.coalesce(m.RestaurantOrder.completed_at, m.RestaurantOrder.created_at)
        bill_stmt = select(m.RestaurantOrder).where(
            m.RestaurantOrder.tenant_id == tenant_id,
            m.RestaurantOrder.status == "completed",
        )
        if from_date:
            bill_stmt = bill_stmt.where(when >= from_date)
        if to_date:
            bill_stmt = bill_stmt.where(when <= to_date)
        for order in (await db.execute(bill_stmt)).scalars().all():
            if allowed_staff is not None and order.created_by not in allowed_staff:
                continue
            if allowed_stores is not None and order.store_id not in allowed_stores:
                continue
            total = money_json(order.total_amount or 0)
            _, tax = bill_parts(order.subtotal or 0, total, percent)
            row = _bucket(agg, order.store_id)
            row["invoice_count"] += 1
            row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
            row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
            row["sale_count"] += 1
            row["revenue"] = money_json(round(row["revenue"] + total, 2))
            row["tax"] = money_json(round(row["tax"] + tax, 2))

    # Enrich store rows that came only from activity (not in seed list).
    orphan_ids = [k for k in agg.keys() if k != "unknown" and agg[k]["code"] is None]
    if orphan_ids:
        found = (
            await db.execute(
                select(m.Store).where(
                    m.Store.tenant_id == tenant_id,
                    m.Store.id.in_(orphan_ids),
                )
            )
        ).scalars().all()
        by_id = {s.id: s for s in found}
        for key in orphan_ids:
            store = by_id.get(key)
            if store:
                agg[key]["name"] = store.name
                agg[key]["code"] = store.code
            else:
                agg[key]["name"] = f"Store {key[:8]}"

    for row in agg.values():
        row["avg_ticket"] = (
            money_json(round(row["revenue"] / row["sale_count"], 2))
            if row["sale_count"]
            else money_json(0)
        )
        for key in (
            "invoice_revenue",
            "invoice_tax",
            "pos_revenue",
            "pos_tax",
            "revenue",
            "tax",
        ):
            row[key] = money_json(round(row[key], 2))

    # Drop pure zero rows for unknown only if empty; keep real stores even at zero.
    stores_out = []
    for key, row in agg.items():
        if key == "unknown" and row["sale_count"] == 0:
            continue
        if dept_user_ids is not None and row["sale_count"] == 0:
            continue
        stores_out.append(row)
    stores_out.sort(key=lambda x: x["revenue"], reverse=True)

    return {
        "from_date": from_date,
        "to_date": to_date,
        "department_id": dept_id,
        "department_name": dept_name,
        "returns_note": (
            "A restaurant till return comes off this store. The original receipt stays on the till report."
            if restaurant_company
            else "Posted returns are listed on Sales returns and are not subtracted here."
        ),
        "stores": stores_out,
        "total_revenue": money_json(round(sum(s["revenue"] for s in stores_out), 2)),
        "total_sales": sum(s["sale_count"] for s in stores_out),
        "invoice_revenue": money_json(
            round(sum(s["invoice_revenue"] for s in stores_out), 2)
        ),
        "pos_revenue": money_json(round(sum(s["pos_revenue"] for s in stores_out), 2)),
    }


async def sales_by_department(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    department_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Aggregate posted invoices + POS sales by seller department (BR-2.5)."""
    filter_id, filter_name, _ = await _resolve_department_filter(db, tenant_id, department_id)

    def _bucket(agg: dict[str, dict], dept_key: str | None) -> dict:
        key = dept_key or "unknown"
        return agg.setdefault(
            key,
            {
                "department_id": None if key == "unknown" else key,
                "name": "Unassigned",
                "code": None,
                "invoice_count": 0,
                "invoice_revenue": 0.0,
                "invoice_tax": 0.0,
                "pos_count": 0,
                "pos_revenue": 0.0,
                "pos_tax": 0.0,
                "sale_count": 0,
                "revenue": 0.0,
                "tax": 0.0,
                "avg_ticket": 0.0,
            },
        )

    agg: dict[str, dict] = {}
    depts = (
        await db.execute(
            select(m.Department)
            .where(m.Department.tenant_id == tenant_id)
            .order_by(m.Department.name)
        )
    ).scalars().all()
    for dept in depts:
        if filter_id and dept.id != filter_id:
            continue
        row = _bucket(agg, dept.id)
        row["name"] = dept.name
        row["code"] = dept.code

    users = (
        await db.execute(select(m.User).where(m.User.tenant_id == tenant_id))
    ).scalars().all()
    user_dept = {u.id: u.department_id for u in users}

    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
    )
    if from_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at >= from_date)
    if to_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at <= to_date)
    inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, None, store_ids)
    department_invoices = (await db.execute(inv_stmt)).scalars().all()
    counted_invoice_ids = {str(inv.id) for inv in department_invoices}
    for inv in department_invoices:
        seller_dept = user_dept.get(inv.created_by) if inv.created_by else None
        if filter_id and seller_dept != filter_id:
            continue
        row = _bucket(agg, seller_dept)
        total = _amount_base(inv, inv.total_amount)
        tax = _amount_base(inv, inv.tax_amount)
        row["invoice_count"] += 1
        row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
        row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    pos_stmt = (
        select(m.Transaction, m.PosSession)
        .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
        .where(
            m.Transaction.tenant_id == tenant_id,
            m.Transaction.tx_type == "pos_sale",
        )
    )
    if from_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at >= from_date)
    if to_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at <= to_date)
    pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, None, store_ids)
    for tx, session in (await db.execute(pos_stmt)).all():
        if pos_counts_with_invoice(tx, counted_invoice_ids):
            continue
        user_id = session.user_id if session else None
        seller_dept = user_dept.get(user_id) if user_id else None
        if filter_id and seller_dept != filter_id:
            continue
        row = _bucket(agg, seller_dept)
        total = _tx_base(tx)
        tax = _tx_base(tx, tx.tax)
        row["pos_count"] += 1
        row["pos_revenue"] = money_json(round(row["pos_revenue"] + total, 2))
        row["pos_tax"] = money_json(round(row["pos_tax"] + tax, 2))
        row["sale_count"] += 1
        row["revenue"] = money_json(round(row["revenue"] + total, 2))
        row["tax"] = money_json(round(row["tax"] + tax, 2))

    from app.restaurant import _restaurant_company, posted_till_returns

    restaurant_company = await _restaurant_company(db, tenant_id)
    if restaurant_company:
        dept_returns = await posted_till_returns(
            db,
            tenant_id,
            start=from_date,
            end=to_date,
            inclusive_end=to_date is not None,
            store_id=None,
            store_ids=store_ids,
        )
        sale_ids = [ret.transaction_id for ret in dept_returns if ret.transaction_id]
        cashier_by_sale: dict[str, str | None] = {}
        if sale_ids:
            cashier_rows = (
                await db.execute(
                    select(m.Transaction.id, m.PosSession.user_id)
                    .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
                    .where(
                        m.Transaction.tenant_id == tenant_id,
                        m.Transaction.id.in_(sale_ids),
                    )
                )
            ).all()
            cashier_by_sale = {sale_id: user_id for sale_id, user_id in cashier_rows}
        for ret in dept_returns:
            amount = money_json(ret.total_amount or 0)
            if amount <= 0:
                continue
            cashier = cashier_by_sale.get(ret.transaction_id) or ret.created_by
            seller_dept = user_dept.get(cashier) if cashier else None
            if filter_id and seller_dept != filter_id:
                continue
            tax = money_json(ret.tax_amount or 0)
            row = _bucket(agg, seller_dept)
            row["pos_revenue"] = money_json(round(row["pos_revenue"] - amount, 2))
            row["revenue"] = money_json(round(row["revenue"] - amount, 2))
            row["pos_tax"] = money_json(round(row["pos_tax"] - tax, 2))
            row["tax"] = money_json(round(row["tax"] - tax, 2))
        from app.restaurant import bill_parts, service_percent

        percent = await service_percent(db, tenant_id)
        when = func.coalesce(m.RestaurantOrder.completed_at, m.RestaurantOrder.created_at)
        bill_stmt = select(m.RestaurantOrder).where(
            m.RestaurantOrder.tenant_id == tenant_id,
            m.RestaurantOrder.status == "completed",
        )
        if from_date:
            bill_stmt = bill_stmt.where(when >= from_date)
        if to_date:
            bill_stmt = bill_stmt.where(when <= to_date)
        bill_stmt = apply_store_scope(
            bill_stmt, m.RestaurantOrder.store_id, None, store_ids
        )
        for order in (await db.execute(bill_stmt)).scalars().all():
            seller_dept = user_dept.get(order.created_by) if order.created_by else None
            if filter_id and seller_dept != filter_id:
                continue
            total = money_json(order.total_amount or 0)
            _, tax = bill_parts(order.subtotal or 0, total, percent)
            row = _bucket(agg, seller_dept)
            row["invoice_count"] += 1
            row["invoice_revenue"] = money_json(round(row["invoice_revenue"] + total, 2))
            row["invoice_tax"] = money_json(round(row["invoice_tax"] + tax, 2))
            row["sale_count"] += 1
            row["revenue"] = money_json(round(row["revenue"] + total, 2))
            row["tax"] = money_json(round(row["tax"] + tax, 2))

    orphan_ids = [k for k in agg.keys() if k != "unknown" and agg[k]["code"] is None]
    if orphan_ids:
        found = (
            await db.execute(
                select(m.Department).where(
                    m.Department.tenant_id == tenant_id,
                    m.Department.id.in_(orphan_ids),
                )
            )
        ).scalars().all()
        by_id = {d.id: d for d in found}
        for key in orphan_ids:
            dept = by_id.get(key)
            if dept:
                agg[key]["name"] = dept.name
                agg[key]["code"] = dept.code
            else:
                agg[key]["name"] = f"Department {key[:8]}"

    for row in agg.values():
        row["avg_ticket"] = (
            money_json(round(row["revenue"] / row["sale_count"], 2))
            if row["sale_count"]
            else money_json(0)
        )
        for key in (
            "invoice_revenue",
            "invoice_tax",
            "pos_revenue",
            "pos_tax",
            "revenue",
            "tax",
        ):
            row[key] = money_json(round(row[key], 2))

    departments_out = []
    for key, row in agg.items():
        if key == "unknown" and row["sale_count"] == 0:
            continue
        if filter_id and key != filter_id and row["sale_count"] == 0:
            continue
        departments_out.append(row)
    departments_out.sort(key=lambda x: x["revenue"], reverse=True)

    return {
        "from_date": from_date,
        "to_date": to_date,
        "department_id": filter_id,
        "department_name": filter_name,
        "returns_note": (
            "A restaurant till return comes off this department. The original receipt stays on the till report."
            if restaurant_company
            else "Posted returns are listed on Sales returns and are not subtracted here."
        ),
        "departments": departments_out,
        "total_revenue": money_json(round(sum(s["revenue"] for s in departments_out), 2)),
        "total_sales": sum(s["sale_count"] for s in departments_out),
        "invoice_revenue": money_json(
            round(sum(s["invoice_revenue"] for s in departments_out), 2)
        ),
        "pos_revenue": money_json(
            round(sum(s["pos_revenue"] for s in departments_out), 2)
        ),
    }


async def inventory_balance(
    db: AsyncSession,
    tenant_id: str,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Current stock per product (BR-14.2).

    Optional ``warehouse_id`` / ``store_id`` scopes to warehouse stock rows
    (store expands to linked warehouses). Unfiltered uses company ``product.stock_qty``.
    """
    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )

    if warehouse_ids is not None:
        products = (
            await db.execute(
                select(m.Product)
                .where(
                    m.Product.tenant_id == tenant_id,
                    m.Product.is_active == True,  # noqa: E712
                )
                .order_by(m.Product.name)
            )
        ).scalars().all()
        qty_by_product: dict[str, float] = {p.id: 0.0 for p in products}
        last_wh: dict[str, str] = {}
        if warehouse_ids:
            rows = (
                await db.execute(
                    select(m.WarehouseStock).where(
                        m.WarehouseStock.tenant_id == tenant_id,
                        m.WarehouseStock.warehouse_id.in_(warehouse_ids),
                    )
                )
            ).scalars().all()
            for stock in rows:
                pid = stock.product_id
                if pid not in qty_by_product:
                    continue
                qty_by_product[pid] = money_json(
                    round(qty_by_product[pid] + money_json(stock.quantity), 3)
                )
                last_wh[pid] = stock.warehouse_id
        items = []
        for product in products:
            qty = money_json(qty_by_product.get(product.id, 0))
            cost = money_json(product.cost_price)
            row = {
                "product_id": product.id,
                "name": product.name,
                "sku": product.sku,
                "warehouse_id": warehouse_id
                if warehouse_id
                else (last_wh.get(product.id) if len(warehouse_ids or []) == 1 else None),
                "cost_price": money_json(product.cost_price),
                "value": money_json(0),
            }
            row["quantity"] = money_json(qty)
            row["value"] = money_json(round(qty * cost, 2))
            items.append(row)
    else:
        products = (
            await db.execute(
                select(m.Product)
                .where(m.Product.tenant_id == tenant_id, m.Product.is_active == True)  # noqa: E712
                .order_by(m.Product.name)
            )
        ).scalars().all()
        items = [
            {
                "product_id": p.id,
                "name": p.name,
                "sku": p.sku,
                "warehouse_id": None,
                "quantity": money_json(p.stock_qty),
                "cost_price": money_json(p.cost_price),
                "value": money_json(
                    round(money_json(p.stock_qty) * money_json(p.cost_price), 2)
                ),
            }
            for p in products
        ]
    return {
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "items": items,
        "total_quantity": money_json(
            round(sum(money_json(i["quantity"]) for i in items), 3)
        ),
        "total_value": money_json(
            round(sum(money_json(i["value"]) for i in items), 2)
        ),
    }


SUPPORTED_VALUATION_METHODS = frozenset({"standard"})


async def inventory_valuation(
    db: AsyncSession,
    tenant_id: str,
    *,
    method: str | None = "standard",
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Stock valuation at standard (product) cost — BR-14.2 / BR-5.4.

    FIFO / LIFO / weighted average are deferred. API Query
    ``InventoryValuationMethodValue`` rejects blank/unsupported → **422**;
    this check remains defense-in-depth for direct service callers → **400**.
    """
    from fastapi import HTTPException

    # Schema already rejects blank/invalid → 422; keep coerce + 400 defense-in-depth.
    method_key = (method or "standard").strip().lower() or "standard"
    if method_key not in SUPPORTED_VALUATION_METHODS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Costing method '{method_key}' is not supported. "
                "Use method=standard (FIFO/LIFO/weighted average deferred)."
            ),
        )

    balance = await inventory_balance(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        store_ids=store_ids,
    )
    items = [
        {
            "product_id": i["product_id"],
            "name": i["name"],
            "sku": i["sku"],
            "warehouse_id": i.get("warehouse_id"),
            "quantity": i["quantity"],
            "unit_cost": i["cost_price"],
            "cost_price": i["cost_price"],  # back-compat alias
            "value": i["value"],
        }
        for i in balance["items"]
        if abs(money_json(i["quantity"])) > 0.0001 or abs(money_json(i["value"])) > 0.0001
    ]
    return {
        "method": method_key,
        "warehouse_id": balance.get("warehouse_id"),
        "warehouse_name": balance.get("warehouse_name"),
        "store_id": balance.get("store_id"),
        "store_name": balance.get("store_name"),
        "items": items,
        "total_quantity": money_json(
            round(sum(money_json(i["quantity"]) for i in items), 3)
        ),
        "total_value": money_json(
            round(sum(money_json(i["value"]) for i in items), 2)
        ),
    }


async def inventory_movements(
    db: AsyncSession,
    tenant_id: str,
    *,
    product_id: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
    movement_type: str | None = None,
    created_by: str | None = None,
    reason: str | None = None,
    limit: int = 200,
) -> dict:
    """Stock movement history (BR-14.2 / BR-5.3).

    Optional ``warehouse_id`` / ``store_id`` (via warehouse store link),
    ``movement_type``, ``created_by``, and ``reason`` filters. Each row includes
    product sku/name and acting user attribution (immutable audit trail).
    """
    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )
    # Schema MovementTypeValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter from garbage).
    from app.inventory import MOVEMENT_TYPES

    if movement_type is not None:
        mt = (movement_type or "").strip().lower()
        if not mt:
            movement_type = None
        elif mt not in MOVEMENT_TYPES:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail=f"movement_type must be one of: {', '.join(sorted(MOVEMENT_TYPES))}",
            )
        else:
            movement_type = mt
    if created_by:
        created_by = created_by.strip() or None
    # Schema StockAdjustReasonValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter from garbage).
    from app.inventory import STOCK_ADJUSTMENT_REASONS

    if reason is not None:
        rk = (reason or "").strip().lower()
        if not rk:
            reason = None
        elif rk not in STOCK_ADJUSTMENT_REASONS:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail=(
                    f"reason must be one of: {', '.join(sorted(STOCK_ADJUSTMENT_REASONS))}"
                ),
            )
        else:
            reason = rk

    stmt = select(m.StockMovement).where(m.StockMovement.tenant_id == tenant_id)
    if product_id:
        stmt = stmt.where(m.StockMovement.product_id == product_id)
    if from_date:
        stmt = stmt.where(m.StockMovement.created_at >= from_date)
    if to_date:
        stmt = stmt.where(m.StockMovement.created_at <= to_date)
    if movement_type:
        stmt = stmt.where(m.StockMovement.movement_type == movement_type)
    if created_by:
        stmt = stmt.where(m.StockMovement.created_by == created_by)
    if reason:
        stmt = stmt.where(m.StockMovement.reason == reason)
    if warehouse_ids is not None:
        if not warehouse_ids:
            stmt = stmt.where(m.StockMovement.id == None)  # noqa: E711
        else:
            stmt = stmt.where(m.StockMovement.warehouse_id.in_(warehouse_ids))
    stmt = stmt.order_by(m.StockMovement.created_at.desc()).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()

    product_ids = {r.product_id for r in rows if r.product_id}
    user_ids = {r.created_by for r in rows if r.created_by}
    products_by_id: dict[str, m.Product] = {}
    users_by_id: dict[str, m.User] = {}
    if product_ids:
        products_by_id = {
            p.id: p
            for p in (
                await db.execute(
                    select(m.Product).where(
                        m.Product.tenant_id == tenant_id,
                        m.Product.id.in_(product_ids),
                    )
                )
            ).scalars().all()
        }
    if user_ids:
        users_by_id = {
            u.id: u
            for u in (
                await db.execute(
                    select(m.User).where(
                        m.User.tenant_id == tenant_id,
                        m.User.id.in_(user_ids),
                    )
                )
            ).scalars().all()
        }

    movements = []
    for r in rows:
        product = products_by_id.get(r.product_id)
        user = users_by_id.get(r.created_by) if r.created_by else None
        movements.append(
            {
                "id": r.id,
                "product_id": r.product_id,
                "product_name": product.name if product else None,
                "product_sku": product.sku if product else None,
                "warehouse_id": r.warehouse_id,
                "movement_type": r.movement_type,
                "quantity": money_json(r.quantity),
                "quantity_before": money_json(r.quantity_before),
                "quantity_after": money_json(r.quantity_after),
                "reference_type": r.reference_type,
                "reference_id": r.reference_id,
                "notes": r.notes,
                "reason": r.reason,
                "created_by": r.created_by,
                "created_by_name": user.full_name if user else None,
                "created_by_email": user.email if user else None,
                "created_at": r.created_at,
            }
        )

    return {
        "count": len(movements),
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "movement_type": movement_type,
        "created_by": created_by,
        "reason": reason,
        "movements": movements,
    }


async def inventory_low_stock(
    db: AsyncSession,
    tenant_id: str,
    *,
    store_id: str | None = None,
    warehouse_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Product-level and optional store/warehouse reorder breaches."""
    from app.catalog import is_service_item
    from app.catalog_meta import (
        compute_stock_status,
        low_stock_floor,
        qty_is_low_stock,
        qty_is_out_of_stock,
        serialize_location_stock,
    )

    all_products = (
        await db.execute(
            select(m.Product).where(
                m.Product.tenant_id == tenant_id,
                m.Product.is_active == True,  # noqa: E712
            )
        )
    ).scalars().all()
    all_products = [p for p in all_products if not is_service_item(p)]
    low_products = [
        p
        for p in all_products
        if qty_is_low_stock(
            p.stock_qty,
            minimum_stock=getattr(p, "minimum_stock", 0),
            reorder_level=p.reorder_level,
        )
    ]
    oos_products = [p for p in all_products if qty_is_out_of_stock(p.stock_qty)]
    low_products.sort(
        key=lambda p: (
            money_json(p.stock_qty) - low_stock_floor(getattr(p, "minimum_stock", 0), p.reorder_level),
            money_json(p.stock_qty),
            p.name or "",
        )
    )

    def _product_row(p: m.Product) -> dict:
        qty = money_json(p.stock_qty)
        reorder = money_json(p.reorder_level)
        reorder_qty = money_json(getattr(p, "reorder_qty", None) or 0)
        minimum = money_json(getattr(p, "minimum_stock", 0) or 0)
        floor = low_stock_floor(minimum, reorder)
        status = compute_stock_status(qty, reorder, minimum)
        return {
            "id": p.id,
            "name": p.name,
            "sku": p.sku,
            "category": p.category or None,
            "category_id": getattr(p, "category_id", None),
            "stock_qty": qty,
            "reorder_level": reorder,
            "minimum_stock": minimum,
            "low_stock_floor": floor,
            "stock_status": status["status"],
            "stock_status_label": status["label"],
            "suggested_order_qty": money_json(
                    max(reorder_qty, money_json(round(reorder - qty, 3)))
                )
            if qty <= floor
            else money_json(0),
            "scope": "product",
        }

    product_rows = [_product_row(p) for p in low_products]

    wh_filter = warehouse_id
    store = None
    if store_id and not wh_filter:
        from app import stores as stores_svc

        store = await stores_svc.get_store(db, tenant_id, store_id)
        wh = await stores_svc.warehouse_for_store(db, tenant_id, store_id)
        wh_filter = wh.id

    warehouse_rows: list[dict] = []
    if wh_filter:
        from app.warehouses import get_warehouse

        scoped_wh = await get_warehouse(db, tenant_id, wh_filter)
        stock_by_product = {
            row.product_id: row
            for row in (
                await db.execute(
                    select(m.WarehouseStock).where(
                        m.WarehouseStock.tenant_id == tenant_id,
                        m.WarehouseStock.warehouse_id == scoped_wh.id,
                    )
                )
            ).scalars().all()
        }
        for product in all_products:
            item = serialize_location_stock(
                product=product,
                warehouse=scoped_wh,
                stock=stock_by_product.get(product.id),
            )
            if item["is_low_stock"]:
                warehouse_rows.append(item)
        warehouse_rows.sort(key=lambda r: (r["quantity"], r["name"] or ""))
    else:
        stmt = (
            select(m.WarehouseStock, m.Product, m.Warehouse)
            .join(m.Product, m.Product.id == m.WarehouseStock.product_id)
            .join(m.Warehouse, m.Warehouse.id == m.WarehouseStock.warehouse_id)
            .where(
                m.WarehouseStock.tenant_id == tenant_id,
                m.Product.tenant_id == tenant_id,
                m.Product.is_active == True,  # noqa: E712
            )
            .order_by(m.WarehouseStock.quantity.asc())
        )
        if store_ids is not None:
            if not store_ids:
                stmt = stmt.where(sql_false())
            else:
                stmt = stmt.where(m.Warehouse.store_id.in_(list(store_ids)))
        for stock, product, wh in (await db.execute(stmt)).all():
            item = serialize_location_stock(product=product, warehouse=wh, stock=stock)
            if item["is_low_stock"]:
                warehouse_rows.append(item)

    if store_ids is not None and not store_id and not warehouse_id:
        qty_by_product = {p.id: 0.0 for p in all_products}
        stock_stmt = (
            select(m.WarehouseStock.product_id, func.sum(m.WarehouseStock.quantity))
            .join(m.Warehouse, m.Warehouse.id == m.WarehouseStock.warehouse_id)
            .where(m.WarehouseStock.tenant_id == tenant_id)
            .group_by(m.WarehouseStock.product_id)
        )
        if store_ids:
            stock_stmt = stock_stmt.where(m.Warehouse.store_id.in_(list(store_ids)))
        else:
            stock_stmt = stock_stmt.where(sql_false())
        for pid, qty in (await db.execute(stock_stmt)).all():
            qty_by_product[pid] = money_json(qty or 0)
        product_rows = []
        oos_products = []
        for product in all_products:
            qty = qty_by_product.get(product.id, 0.0)
            if qty_is_out_of_stock(qty):
                oos_products.append(product)
                continue
            if not qty_is_low_stock(
                qty,
                minimum_stock=getattr(product, "minimum_stock", 0),
                reorder_level=product.reorder_level,
            ):
                continue
            row = _product_row(product)
            status = compute_stock_status(
                qty, product.reorder_level, getattr(product, "minimum_stock", 0)
            )
            floor = low_stock_floor(getattr(product, "minimum_stock", 0), product.reorder_level)
            row["stock_qty"] = qty
            row["stock_status"] = status["status"]
            row["stock_status_label"] = status["label"]
            row["low_stock_floor"] = floor
            row["suggested_order_qty"] = (
                money_json(max(1.0, money_json(round(floor - qty, 3))))
                if qty <= floor
                else money_json(0)
            )
            row["scope"] = "assigned_stores"
            product_rows.append(row)

    return {
        "count": len(product_rows),
        "out_of_stock_count": len(oos_products),
        "products": product_rows,
        "warehouse_count": len(warehouse_rows),
        "warehouse_low_stock": warehouse_rows,
        "store_id": store_id,
        "warehouse_id": wh_filter,
        "store_name": store.name if store else None,
    }


async def inventory_expiry(
    db: AsyncSession,
    tenant_id: str,
    *,
    within_days: int = 30,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Batches nearing expiry (BR-14.2); optional warehouse/store filter."""
    from app import catalog as catalog_svc

    within_days = max(0, min(int(within_days), 3650))
    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )

    batches = await catalog_svc.list_expiring_batches(
        db, tenant_id, within_days=within_days
    )
    if warehouse_ids is not None:
        allowed = set(warehouse_ids)
        batches = [b for b in batches if b.warehouse_id in allowed]

    product_ids = {b.product_id for b in batches}
    products: dict[str, m.Product] = {}
    if product_ids:
        for p in (
            await db.execute(
                select(m.Product).where(
                    m.Product.tenant_id == tenant_id,
                    m.Product.id.in_(list(product_ids)),
                )
            )
        ).scalars().all():
            products[p.id] = p

    today = datetime.utcnow().date()
    rows: list[dict] = []
    expired_count = 0
    total_qty = 0.0
    for b in batches:
        product = products.get(b.product_id)
        exp = b.expiry_date.date() if b.expiry_date else None
        days_until = (exp - today).days if exp else None
        if days_until is not None and days_until < 0:
            expired_count += 1
        qty = money_json(b.quantity)
        total_qty += qty
        row = catalog_svc.serialize_batch(b)
        row.update(
            {
                "name": product.name if product else None,
                "sku": product.sku if product else None,
                "days_until_expiry": days_until,
                "is_expired": bool(days_until is not None and days_until < 0),
            }
        )
        rows.append(row)

    return {
        "within_days": within_days,
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "count": len(rows),
        "expired_count": expired_count,
        "total_quantity": money_json(round(total_qty, 3)),
        "batches": rows,
    }


async def pharmacy_rx_activity(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> dict:
    from app import pharmacy as pharmacy_svc

    return await pharmacy_svc.rx_activity(
        db, tenant_id, from_date=from_date, to_date=to_date
    )


TRANSFER_REPORT_STATUSES = frozenset(
    {"draft", "requested", "in_transit", "received", "cancelled"}
)


async def inventory_transfers(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    status: str | None = None,
    from_store_id: str | None = None,
    to_store_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Inter-store transfer history & reporting (BR-13.2 / BR-14.5).

    Optional ``store_id`` matches transfers where the store is source **or**
    destination. Directional ``from_store_id`` / ``to_store_id`` still apply.
    """
    from fastapi import HTTPException

    # Schema TransferReportStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter / blank→all).
    if status is not None:
        key = (status or "").strip().lower()
        if not key:
            status = None
        elif key not in TRANSFER_REPORT_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid transfer status '{key}'. "
                    f"Allowed: {sorted(TRANSFER_REPORT_STATUSES)}"
                ),
            )
        else:
            status = key

    store_name = None
    if store_id:
        store = (
            await db.execute(
                select(m.Store).where(
                    m.Store.tenant_id == tenant_id,
                    m.Store.id == store_id,
                )
            )
        ).scalar_one_or_none()
        if not store:
            raise HTTPException(status_code=404, detail="Store not found")
        store_id = store.id
        store_name = store.name

    stores = {
        s.id: s
        for s in (
            await db.execute(select(m.Store).where(m.Store.tenant_id == tenant_id))
        ).scalars().all()
    }
    stmt = (
        select(m.StockTransfer)
        .where(m.StockTransfer.tenant_id == tenant_id)
        .order_by(m.StockTransfer.created_at.desc())
    )
    if status:
        stmt = stmt.where(m.StockTransfer.status == status)
    if store_id:
        stmt = stmt.where(
            or_(
                m.StockTransfer.from_store_id == store_id,
                m.StockTransfer.to_store_id == store_id,
            )
        )
    elif store_ids is not None:
        if not store_ids:
            stmt = stmt.where(sql_false())
        else:
            stmt = stmt.where(
                or_(
                    m.StockTransfer.from_store_id.in_(store_ids),
                    m.StockTransfer.to_store_id.in_(store_ids),
                )
            )
    if from_store_id:
        stmt = stmt.where(m.StockTransfer.from_store_id == from_store_id)
    if to_store_id:
        stmt = stmt.where(m.StockTransfer.to_store_id == to_store_id)
    if from_date:
        stmt = stmt.where(m.StockTransfer.created_at >= from_date)
    if to_date:
        stmt = stmt.where(m.StockTransfer.created_at <= to_date)

    rows = (await db.execute(stmt)).scalars().all()
    by_status: dict[str, int] = defaultdict(int)
    by_route: dict[str, dict] = {}
    transfers: list[dict] = []
    total_qty = 0.0

    for xfer in rows:
        from_store = stores.get(xfer.from_store_id)
        to_store = stores.get(xfer.to_store_id)
        from_name = from_store.name if from_store else "Unknown"
        to_name = to_store.name if to_store else "Unknown"
        from_code = from_store.code if from_store else None
        to_code = to_store.code if to_store else None
        items = (
            await db.execute(
                select(m.StockTransferItem).where(
                    m.StockTransferItem.tenant_id == tenant_id,
                    m.StockTransferItem.transfer_id == xfer.id,
                )
            )
        ).scalars().all()
        qty = money_json(round(sum(money_json(i.quantity) for i in items), 3))
        shipped_qty = money_json(round(sum(money_json(i.shipped_qty) for i in items), 3))
        received_qty = money_json(round(sum(money_json(i.received_qty) for i in items), 3))
        total_qty += qty
        by_status[xfer.status] += 1
        route_key = f"{xfer.from_store_id}->{xfer.to_store_id}"
        route = by_route.setdefault(
            route_key,
            {
                "from_store_id": xfer.from_store_id,
                "to_store_id": xfer.to_store_id,
                "from_store_code": from_code,
                "to_store_code": to_code,
                "from_store_name": from_name,
                "to_store_name": to_name,
                "transfer_count": 0,
                "quantity": 0.0,
            },
        )
        route["transfer_count"] += 1
        route["quantity"] = money_json(round(route["quantity"] + qty, 3))

        transfers.append(
            {
                "id": xfer.id,
                "transfer_number": xfer.transfer_number,
                "from_store_id": xfer.from_store_id,
                "to_store_id": xfer.to_store_id,
                "from_store_code": from_code,
                "to_store_code": to_code,
                "from_store_name": from_name,
                "to_store_name": to_name,
                "from_warehouse_id": xfer.from_warehouse_id,
                "to_warehouse_id": xfer.to_warehouse_id,
                "status": xfer.status,
                "quantity": qty,
                "shipped_qty": shipped_qty,
                "received_qty": received_qty,
                "line_count": len(items),
                "shipped_at": xfer.shipped_at,
                "received_at": xfer.received_at,
                "created_at": xfer.created_at,
                "notes": xfer.notes,
            }
        )

    routes = sorted(by_route.values(), key=lambda x: x["transfer_count"], reverse=True)
    for row in routes:
        row["quantity"] = money_json(round(row["quantity"], 3))
    return {
        "from_date": from_date,
        "to_date": to_date,
        "status": status,
        "store_id": store_id,
        "store_name": store_name,
        "from_store_id": from_store_id,
        "to_store_id": to_store_id,
        "transfer_count": len(transfers),
        "total_quantity": money_json(round(total_qty, 3)),
        "by_status": dict(by_status),
        "by_route": routes,
        "transfers": transfers,
    }


async def inventory_stock_counts(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
    variance_only: bool = True,
    status: str | None = "completed",
    limit: int = 50,
) -> dict:
    """Physical stock count variance report (BR-5.2 / BR-14.2).

    Defaults to completed counts. ``variance_only`` (default True) omits zero-
    variance lines from each count's item list and from flat export lines.
    """
    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )
    # Schema StockCountReportStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter / blank→all).
    from app.stock_counts import COUNT_STATUSES

    if status is not None:
        status_key = (status or "").strip().lower()
        if not status_key:
            status = None
        elif status_key not in COUNT_STATUSES:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail=f"status must be one of: {', '.join(sorted(COUNT_STATUSES))}",
            )
        else:
            status = status_key

    stmt = select(m.StockCount).where(m.StockCount.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(m.StockCount.status == status)
    if from_date:
        stmt = stmt.where(
            (m.StockCount.completed_at >= from_date)
            | (
                (m.StockCount.completed_at == None)  # noqa: E711
                & (m.StockCount.created_at >= from_date)
            )
        )
    if to_date:
        stmt = stmt.where(
            (m.StockCount.completed_at <= to_date)
            | (
                (m.StockCount.completed_at == None)  # noqa: E711
                & (m.StockCount.created_at <= to_date)
            )
        )
    if warehouse_ids is not None:
        if not warehouse_ids:
            stmt = stmt.where(m.StockCount.id == None)  # noqa: E711
        else:
            stmt = stmt.where(m.StockCount.warehouse_id.in_(warehouse_ids))
    stmt = stmt.order_by(
        m.StockCount.completed_at.desc().nullslast(),
        m.StockCount.created_at.desc(),
    ).limit(max(1, min(int(limit), 200)))
    counts = (await db.execute(stmt)).scalars().all()

    wh_ids = {c.warehouse_id for c in counts if c.warehouse_id}
    warehouses: dict[str, m.Warehouse] = {}
    if wh_ids:
        warehouses = {
            w.id: w
            for w in (
                await db.execute(
                    select(m.Warehouse).where(
                        m.Warehouse.tenant_id == tenant_id,
                        m.Warehouse.id.in_(wh_ids),
                    )
                )
            ).scalars().all()
        }

    from app.stock_counts import list_count_items, serialize_item

    count_rows: list[dict] = []
    flat_lines: list[dict] = []
    total_lines = 0
    total_variance_lines = 0
    total_variance_qty = 0.0

    for count in counts:
        items = await list_count_items(db, tenant_id, count.id)
        product_ids = [i.product_id for i in items]
        products: dict[str, m.Product] = {}
        if product_ids:
            products = {
                p.id: p
                for p in (
                    await db.execute(
                        select(m.Product).where(
                            m.Product.tenant_id == tenant_id,
                            m.Product.id.in_(product_ids),
                        )
                    )
                ).scalars().all()
            }
        serialized_items = []
        lines_counted = 0
        lines_with_variance = 0
        variance_qty = 0.0
        for item in items:
            product = products.get(item.product_id)
            row = serialize_item(item, product=product)
            if row["counted_qty"] is not None:
                lines_counted += 1
            variance = row["variance"]
            if variance is not None and abs(money_json(variance)) > 1e-9:
                lines_with_variance += 1
                variance_qty += money_json(variance)
            if variance_only and (variance is None or abs(money_json(variance)) < 1e-9):
                continue
            serialized_items.append(row)
            flat_lines.append(
                {
                    "count_id": count.id,
                    "count_number": count.count_number,
                    "warehouse_id": count.warehouse_id,
                    "warehouse_name": (
                        warehouses[count.warehouse_id].name
                        if count.warehouse_id in warehouses
                        else None
                    ),
                    "status": count.status,
                    "completed_at": count.completed_at,
                    "product_id": row["product_id"],
                    "sku": row["product_sku"],
                    "name": row["product_name"],
                    "expected_qty": row["expected_qty"],
                    "counted_qty": row["counted_qty"],
                    "variance": row["variance"],
                    "notes": row["notes"],
                }
            )

        total_lines += len(items)
        total_variance_lines += lines_with_variance
        total_variance_qty += variance_qty
        wh = warehouses.get(count.warehouse_id)
        count_rows.append(
            {
                "id": count.id,
                "count_number": count.count_number,
                "warehouse_id": count.warehouse_id,
                "warehouse_name": wh.name if wh else None,
                "warehouse_code": wh.code if wh else None,
                "status": count.status,
                "notes": count.notes,
                "created_by": count.created_by,
                "completed_by": count.completed_by,
                "completed_at": count.completed_at,
                "created_at": count.created_at,
                "item_count": len(items),
                "lines_counted": lines_counted,
                "lines_with_variance": lines_with_variance,
                "total_variance_qty": money_json(round(variance_qty, 3)),
                "items": serialized_items,
            }
        )

    return {
        "from_date": from_date,
        "to_date": to_date,
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "status": status,
        "variance_only": variance_only,
        "count_sessions": len(count_rows),
        "total_lines": total_lines,
        "lines_with_variance": total_variance_lines,
        "total_variance_qty": money_json(round(total_variance_qty, 3)),
        "counts": count_rows,
        "lines": flat_lines,
    }


async def _resolve_purchase_location_filters(
    db: AsyncSession,
    tenant_id: str,
    *,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    limit_store_ids: list[str] | None = None,
) -> tuple[str | None, str | None, str | None, str | None, list[str] | None]:
    """Validate optional warehouse/store filters for purchase reports.

    Returns (warehouse_id, warehouse_name, store_id, store_name, warehouse_ids).
    ``warehouse_ids`` is None when no location filter; otherwise the PO.warehouse_id
    values that match (empty list means no matching warehouses / no rows).
    """
    from fastapi import HTTPException

    warehouse_name = None
    store_name = None
    warehouse_ids: list[str] | None = None

    if warehouse_id:
        wh = (
            await db.execute(
                select(m.Warehouse).where(
                    m.Warehouse.tenant_id == tenant_id,
                    m.Warehouse.id == warehouse_id,
                )
            )
        ).scalar_one_or_none()
        if not wh:
            raise HTTPException(status_code=404, detail="Warehouse not found")
        if store_id and wh.store_id and wh.store_id != store_id:
            raise HTTPException(
                status_code=400,
                detail="Warehouse does not belong to the selected store",
            )
        if (
            limit_store_ids is not None
            and wh.store_id
            and wh.store_id not in set(limit_store_ids)
        ):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "STORE_ACCESS_DENIED",
                    "message": "Warehouse is outside your store assignment",
                },
            )
        warehouse_id = wh.id
        warehouse_name = wh.name
        if wh.store_id and not store_id:
            store_id = wh.store_id
        warehouse_ids = [wh.id]

    if store_id:
        store = (
            await db.execute(
                select(m.Store).where(
                    m.Store.tenant_id == tenant_id,
                    m.Store.id == store_id,
                )
            )
        ).scalar_one_or_none()
        if not store:
            raise HTTPException(status_code=404, detail="Store not found")
        store_id = store.id
        store_name = store.name
        if warehouse_ids is None:
            whs = (
                await db.execute(
                    select(m.Warehouse).where(
                        m.Warehouse.tenant_id == tenant_id,
                        m.Warehouse.store_id == store_id,
                    )
                )
            ).scalars().all()
            warehouse_ids = [w.id for w in whs]
    elif limit_store_ids is not None and warehouse_ids is None:
        if not limit_store_ids:
            warehouse_ids = []
        else:
            whs = (
                await db.execute(
                    select(m.Warehouse).where(
                        m.Warehouse.tenant_id == tenant_id,
                        m.Warehouse.store_id.in_(list(limit_store_ids)),
                    )
                )
            ).scalars().all()
            warehouse_ids = [w.id for w in whs]

    return warehouse_id, warehouse_name, store_id, store_name, warehouse_ids


async def purchases_summary(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )
    stmt = select(m.PurchaseOrder).where(
        m.PurchaseOrder.tenant_id == tenant_id,
        m.PurchaseOrder.status != "cancelled",
    )
    if from_date:
        stmt = stmt.where(m.PurchaseOrder.created_at >= from_date)
    if to_date:
        stmt = stmt.where(m.PurchaseOrder.created_at <= to_date)
    if warehouse_ids is not None:
        if not warehouse_ids:
            stmt = stmt.where(m.PurchaseOrder.id == None)  # noqa: E711
        else:
            stmt = stmt.where(m.PurchaseOrder.warehouse_id.in_(warehouse_ids))
    orders = (await db.execute(stmt)).scalars().all()
    by_status: dict[str, int] = defaultdict(int)
    total = 0.0
    pending = 0.0
    for po in orders:
        by_status[po.status] += 1
        total += money_json(po.total_amount)
        pending += max(money_json(po.total_amount) - money_json(po.paid_amount), 0)
    return {
        "from_date": from_date,
        "to_date": to_date,
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "order_count": len(orders),
        "total_amount": money_json(round(total, 2)),
        "outstanding_amount": money_json(round(pending, 2)),
        "by_status": dict(by_status),
    }


PENDING_PO_STATUSES = frozenset({"draft", "sent", "partially_received"})


async def purchases_pending_orders(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    supplier_id: str | None = None,
    status: str | None = None,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """POs not yet fully received (BR-14.3 Pending Orders).

    Includes draft / sent / partially_received. Excludes received and cancelled.
    """
    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )
    # Schema PendingPoReportStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all pending statuses).
    statuses = PENDING_PO_STATUSES
    if status is not None:
        key = (status or "").strip().lower()
        if not key:
            statuses = PENDING_PO_STATUSES
        elif key not in PENDING_PO_STATUSES:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid pending status '{key}'. "
                    f"Allowed: {sorted(PENDING_PO_STATUSES)}"
                ),
            )
        else:
            statuses = frozenset({key})

    stmt = (
        select(m.PurchaseOrder, m.Party)
        .join(m.Party, m.Party.id == m.PurchaseOrder.supplier_id)
        .where(
            m.PurchaseOrder.tenant_id == tenant_id,
            m.PurchaseOrder.status.in_(tuple(statuses)),
        )
        .order_by(m.PurchaseOrder.created_at.desc())
    )
    if supplier_id:
        stmt = stmt.where(m.PurchaseOrder.supplier_id == supplier_id)
    if from_date:
        stmt = stmt.where(m.PurchaseOrder.created_at >= from_date)
    if to_date:
        stmt = stmt.where(m.PurchaseOrder.created_at <= to_date)
    if warehouse_ids is not None:
        if not warehouse_ids:
            stmt = stmt.where(m.PurchaseOrder.id == None)  # noqa: E711
        else:
            stmt = stmt.where(m.PurchaseOrder.warehouse_id.in_(warehouse_ids))

    rows = (await db.execute(stmt)).all()
    orders: list[dict] = []
    by_status: dict[str, int] = defaultdict(int)
    total_amount = 0.0
    total_outstanding_qty = 0.0

    for po, party in rows:
        items = (
            await db.execute(
                select(m.PurchaseOrderItem).where(
                    m.PurchaseOrderItem.tenant_id == tenant_id,
                    m.PurchaseOrderItem.purchase_order_id == po.id,
                )
            )
        ).scalars().all()
        ordered_qty = money_json(round(sum(money_json(i.quantity) for i in items), 3))
        received_qty = money_json(round(sum(money_json(i.received_qty) for i in items), 3))
        outstanding_qty = money_json(round(max(ordered_qty - received_qty, 0), 3))
        amount = money_json(po.total_amount)
        by_status[po.status] += 1
        total_amount += amount
        total_outstanding_qty += outstanding_qty
        orders.append(
            {
                "id": po.id,
                "po_number": po.po_number,
                "supplier_id": party.id,
                "supplier_name": party.name,
                "status": po.status,
                "warehouse_id": po.warehouse_id,
                "total_amount": amount,
                "ordered_qty": ordered_qty,
                "received_qty": received_qty,
                "outstanding_qty": outstanding_qty,
                "due_date": po.due_date,
                "created_at": po.created_at,
                "line_count": len(items),
            }
        )

    return {
        "from_date": from_date,
        "to_date": to_date,
        "supplier_id": supplier_id,
        "status": status,
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "order_count": len(orders),
        "total_amount": money_json(round(total_amount, 2)),
        "total_outstanding_qty": money_json(round(total_outstanding_qty, 3)),
        "by_status": dict(by_status),
        "orders": orders,
    }


async def purchases_returns_summary(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    supplier_id: str | None = None,
    reason: str | None = None,
    status: str | None = None,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Purchase return summary by period / reason / supplier (BR-14.3).

    Optional ``warehouse_id`` / ``store_id`` scopes by ``PurchaseReturn.warehouse_id``
    (same location resolver as other purchase reports).
    """
    from app.purchasing import PURCHASE_RETURN_REASONS

    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )

    # Schema PurchaseReturnReportReasonValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter / blank→all).
    if reason is not None:
        key = (reason or "").strip().lower()
        if not key:
            reason = None
        elif key not in PURCHASE_RETURN_REASONS:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail=f"reason must be one of {sorted(PURCHASE_RETURN_REASONS)}",
            )
        else:
            reason = key
    # Schema ReturnReportStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty equality filter / blank→all).
    if status is not None:
        key = (status or "").strip().lower()
        if not key:
            status = None
        elif key not in RETURN_REPORT_STATUSES:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail="status must be draft, posted, or cancelled",
            )
        else:
            status = key

    stmt = (
        select(m.PurchaseReturn, m.Party)
        .join(m.Party, m.Party.id == m.PurchaseReturn.supplier_id)
        .where(m.PurchaseReturn.tenant_id == tenant_id)
        .order_by(m.PurchaseReturn.created_at.desc())
    )
    if supplier_id:
        stmt = stmt.where(m.PurchaseReturn.supplier_id == supplier_id)
    if reason:
        stmt = stmt.where(m.PurchaseReturn.reason == reason)
    if status:
        stmt = stmt.where(m.PurchaseReturn.status == status)
    if from_date:
        stmt = stmt.where(m.PurchaseReturn.created_at >= from_date)
    if to_date:
        stmt = stmt.where(m.PurchaseReturn.created_at <= to_date)
    if warehouse_ids is not None:
        if not warehouse_ids:
            stmt = stmt.where(m.PurchaseReturn.id == None)  # noqa: E711
        else:
            stmt = stmt.where(m.PurchaseReturn.warehouse_id.in_(warehouse_ids))

    rows = (await db.execute(stmt)).all()
    invoices = await _linked_purchase_invoices_by_po(
        db, tenant_id, {ret.purchase_order_id for ret, _ in rows}
    )
    by_reason: dict[str, dict] = {}
    by_status: dict[str, int] = defaultdict(int)
    by_supplier: dict[str, dict] = {}
    returns: list[dict] = []
    total_amount = 0.0
    posted_amount = 0.0
    total_qty = 0.0

    for ret, party in rows:
        items = (
            await db.execute(
                select(m.PurchaseReturnItem).where(
                    m.PurchaseReturnItem.tenant_id == tenant_id,
                    m.PurchaseReturnItem.purchase_return_id == ret.id,
                )
            )
        ).scalars().all()
        qty = money_json(round(sum(money_json(i.quantity) for i in items), 3))
        fx_src = invoices.get(str(ret.purchase_order_id or ""))
        amount = _amount_base(fx_src, ret.total_amount)
        subtotal = _amount_base(fx_src, ret.subtotal)
        tax_amount = _amount_base(fx_src, ret.tax_amount)
        total_amount += amount
        total_qty += qty
        by_status[ret.status] += 1
        if ret.status == "posted":
            posted_amount += amount

        reason_row = by_reason.setdefault(
            ret.reason or "other",
            {"reason": ret.reason or "other", "return_count": 0, "total_amount": 0.0, "quantity": 0.0},
        )
        reason_row["return_count"] += 1
        reason_row["total_amount"] = money_json(round(reason_row["total_amount"] + amount, 2))
        reason_row["quantity"] = money_json(round(reason_row["quantity"] + qty, 3))

        sup = by_supplier.setdefault(
            party.id,
            {
                "supplier_id": party.id,
                "name": party.name,
                "return_count": 0,
                "total_amount": 0.0,
                "quantity": 0.0,
            },
        )
        sup["return_count"] += 1
        sup["total_amount"] = money_json(round(sup["total_amount"] + amount, 2))
        sup["quantity"] = money_json(round(sup["quantity"] + qty, 3))

        returns.append(
            {
                "id": ret.id,
                "return_number": ret.return_number,
                "debit_note_number": ret.debit_note_number,
                "supplier_id": party.id,
                "supplier_name": party.name,
                "status": ret.status,
                "reason": ret.reason,
                "quantity": qty,
                "subtotal": subtotal,
                "tax_amount": tax_amount,
                "total_amount": amount,
                "goods_receipt_id": ret.goods_receipt_id,
                "purchase_order_id": ret.purchase_order_id,
                "posted_at": ret.posted_at,
                "created_at": ret.created_at,
            }
        )

    reasons = sorted(by_reason.values(), key=lambda x: x["total_amount"], reverse=True)
    suppliers = sorted(by_supplier.values(), key=lambda x: x["total_amount"], reverse=True)
    for row in reasons:
        row["total_amount"] = money_json(round(row["total_amount"], 2))
        row["quantity"] = money_json(round(row["quantity"], 3))
    for row in suppliers:
        row["total_amount"] = money_json(round(row["total_amount"], 2))
        row["quantity"] = money_json(round(row["quantity"], 3))
    return {
        "from_date": from_date,
        "to_date": to_date,
        "supplier_id": supplier_id,
        "reason": reason,
        "status": status,
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "return_count": len(returns),
        "total_amount": money_json(round(total_amount, 2)),
        "posted_amount": money_json(round(posted_amount, 2)),
        "total_quantity": money_json(round(total_qty, 3)),
        "by_status": dict(by_status),
        "by_reason": reasons,
        "by_supplier": suppliers,
        "returns": returns,
    }


async def purchases_by_supplier(
    db: AsyncSession,
    tenant_id: str,
    *,
    supplier_id: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    warehouse_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    (
        warehouse_id,
        warehouse_name,
        store_id,
        store_name,
        warehouse_ids,
    ) = await _resolve_purchase_location_filters(
        db,
        tenant_id,
        warehouse_id=warehouse_id,
        store_id=store_id,
        limit_store_ids=store_ids,
    )
    stmt = select(m.PurchaseOrder, m.Party).join(m.Party, m.Party.id == m.PurchaseOrder.supplier_id).where(
        m.PurchaseOrder.tenant_id == tenant_id,
        m.PurchaseOrder.status != "cancelled",
    )
    if supplier_id:
        stmt = stmt.where(m.PurchaseOrder.supplier_id == supplier_id)
    if from_date:
        stmt = stmt.where(m.PurchaseOrder.created_at >= from_date)
    if to_date:
        stmt = stmt.where(m.PurchaseOrder.created_at <= to_date)
    if warehouse_ids is not None:
        if not warehouse_ids:
            stmt = stmt.where(m.PurchaseOrder.id == None)  # noqa: E711
        else:
            stmt = stmt.where(m.PurchaseOrder.warehouse_id.in_(warehouse_ids))
    rows = (await db.execute(stmt)).all()
    agg: dict[str, dict] = {}
    for po, party in rows:
        row = agg.setdefault(
            party.id,
            {"supplier_id": party.id, "name": party.name, "order_count": 0, "total_amount": 0.0},
        )
        row["order_count"] += 1
        row["total_amount"] = money_json(round(row["total_amount"] + money_json(po.total_amount), 2))
    suppliers = sorted(agg.values(), key=lambda x: x["total_amount"], reverse=True)
    for row in suppliers:
        row["total_amount"] = money_json(round(row["total_amount"], 2))
    return {
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "store_id": store_id,
        "store_name": store_name,
        "suppliers": suppliers,
        "total_amount": money_json(round(sum(s["total_amount"] for s in suppliers), 2)),
    }


async def expenses_summary(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    category_id: str | None = None,
    branch_id: str | None = None,
    department_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    (
        branch_id,
        branch_name,
        department_id,
        department_name,
        store_id,
        store_name,
    ) = await _resolve_expense_org_filters(
        db,
        tenant_id,
        branch_id=branch_id,
        department_id=department_id,
        store_id=store_id,
    )
    stmt = select(m.Expense).where(
        m.Expense.tenant_id == tenant_id,
        m.Expense.status == "approved",
    )
    if category_id:
        stmt = stmt.where(m.Expense.category_id == category_id)
    if from_date:
        stmt = stmt.where(m.Expense.expense_date >= from_date)
    if to_date:
        stmt = stmt.where(m.Expense.expense_date <= to_date)
    if branch_id:
        stmt = stmt.where(m.Expense.branch_id == branch_id)
    if department_id:
        stmt = stmt.where(m.Expense.department_id == department_id)
    stmt = apply_store_scope(stmt, m.Expense.store_id, store_id, store_ids)
    rows = (await db.execute(stmt)).scalars().all()
    by_category: dict[str, float] = defaultdict(float)
    for e in rows:
        by_category[e.category or "Uncategorized"] += money_json(e.amount)
    categories = [
        {"category": k, "amount": money_json(round(v, 2))}
        for k, v in sorted(by_category.items(), key=lambda x: x[1], reverse=True)
    ]
    return {
        "count": len(rows),
        "total_amount": money_json(round(sum(money_json(e.amount) for e in rows), 2)),
        "by_category": categories,
        "branch_id": branch_id,
        "branch_name": branch_name,
        "department_id": department_id,
        "department_name": department_name,
        "store_id": store_id,
        "store_name": store_name,
    }


async def _resolve_expense_org_filters(
    db: AsyncSession,
    tenant_id: str,
    *,
    branch_id: str | None = None,
    department_id: str | None = None,
    store_id: str | None = None,
) -> tuple[str | None, str | None, str | None, str | None, str | None, str | None]:
    """Validate optional branch/department/store filters.

    Returns (branch_id, branch_name, dept_id, dept_name, store_id, store_name).
    """
    from fastapi import HTTPException

    branch_name = None
    dept_name = None
    store_name = None
    if branch_id:
        branch = (
            await db.execute(
                select(m.Branch).where(
                    m.Branch.tenant_id == tenant_id,
                    m.Branch.id == branch_id,
                )
            )
        ).scalar_one_or_none()
        if not branch:
            raise HTTPException(status_code=404, detail="Branch not found")
        branch_id = branch.id
        branch_name = branch.name
    if department_id:
        dept = (
            await db.execute(
                select(m.Department).where(
                    m.Department.tenant_id == tenant_id,
                    m.Department.id == department_id,
                )
            )
        ).scalar_one_or_none()
        if not dept:
            raise HTTPException(status_code=404, detail="Department not found")
        if branch_id and dept.branch_id and dept.branch_id != branch_id:
            raise HTTPException(
                status_code=400,
                detail="Department does not belong to the selected branch",
            )
        department_id = dept.id
        dept_name = dept.name
    if store_id:
        store = (
            await db.execute(
                select(m.Store).where(
                    m.Store.tenant_id == tenant_id,
                    m.Store.id == store_id,
                )
            )
        ).scalar_one_or_none()
        if not store:
            raise HTTPException(status_code=404, detail="Store not found")
        if branch_id and store.branch_id and store.branch_id != branch_id:
            raise HTTPException(
                status_code=400,
                detail="Store does not belong to the selected branch",
            )
        store_id = store.id
        store_name = store.name
    return branch_id, branch_name, department_id, dept_name, store_id, store_name


def _expense_period_days(
    from_date: datetime | None, to_date: datetime | None
) -> int:
    if from_date and to_date:
        return max(1, (to_date.date() - from_date.date()).days + 1)
    return 30


async def budget_vs_actual(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    category_id: str | None = None,
    branch_id: str | None = None,
    department_id: str | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Monthly category budgets scaled to the period vs approved spend (BR-9.1 / BR-14.4)."""
    from app.expenses import ensure_default_categories, scale_monthly_budget

    await ensure_default_categories(db, tenant_id)
    period_days = _expense_period_days(from_date, to_date)
    (
        branch_id,
        branch_name,
        department_id,
        department_name,
        store_id,
        store_name,
    ) = await _resolve_expense_org_filters(
        db,
        tenant_id,
        branch_id=branch_id,
        department_id=department_id,
        store_id=store_id,
    )

    cat_stmt = select(m.ExpenseCategory).where(m.ExpenseCategory.tenant_id == tenant_id)
    if category_id:
        cat_stmt = cat_stmt.where(m.ExpenseCategory.id == category_id)
    categories = (await db.execute(cat_stmt.order_by(m.ExpenseCategory.name))).scalars().all()

    exp_stmt = select(m.Expense).where(
        m.Expense.tenant_id == tenant_id,
        m.Expense.status == "approved",
    )
    if category_id:
        exp_stmt = exp_stmt.where(m.Expense.category_id == category_id)
    if from_date:
        exp_stmt = exp_stmt.where(m.Expense.expense_date >= from_date)
    if to_date:
        exp_stmt = exp_stmt.where(m.Expense.expense_date <= to_date)
    if branch_id:
        exp_stmt = exp_stmt.where(m.Expense.branch_id == branch_id)
    if department_id:
        exp_stmt = exp_stmt.where(m.Expense.department_id == department_id)
    exp_stmt = apply_store_scope(exp_stmt, m.Expense.store_id, store_id, store_ids)
    expenses = (await db.execute(exp_stmt)).scalars().all()

    actual_by_id: dict[str, float] = defaultdict(float)
    uncategorized = 0.0
    for e in expenses:
        amt = money_json(e.amount)
        if e.category_id:
            actual_by_id[e.category_id] += amt
        else:
            uncategorized += amt

    rows_out: list[dict] = []
    total_budget = 0.0
    total_actual = 0.0
    for cat in categories:
        budget_monthly = money_json(cat.budget_amount)
        scaled = scale_monthly_budget(budget_monthly, period_days)
        actual = money_json(actual_by_id.get(cat.id, 0))
        if not cat.is_active and actual <= 0 and budget_monthly <= 0:
            continue
        if budget_monthly <= 0:
            status = "no_budget"
            variance = money_json(actual)
            variance_pct = None
        else:
            variance = money_json(round(actual - scaled, 2))
            variance_pct = (
                money_json(round((variance / scaled) * 100.0, 1)) if scaled else money_json(0)
            )
            if abs(variance) < 0.01:
                status = "on_budget"
            elif variance > 0:
                status = "over_budget"
            else:
                status = "under_budget"
        total_budget += scaled if budget_monthly > 0 else 0.0
        total_actual += actual
        rows_out.append(
            {
                "category_id": cat.id,
                "code": cat.code,
                "category": cat.name,
                "budget_monthly": money_json(round(budget_monthly, 2)),
                "budget_scaled": money_json(round(scaled, 2)) if budget_monthly > 0 else money_json(0),
                "actual": money_json(round(actual, 2)),
                "variance": money_json(round(variance, 2)),
                "variance_pct": variance_pct,
                "status": status,
                "is_active": bool(cat.is_active),
            }
        )

    if uncategorized > 0 and not category_id:
        total_actual += uncategorized
        rows_out.append(
            {
                "category_id": None,
                "code": None,
                "category": "Uncategorized",
                "budget_monthly": money_json(0),
                "budget_scaled": money_json(0),
                "actual": money_json(round(uncategorized, 2)),
                "variance": money_json(round(uncategorized, 2)),
                "variance_pct": None,
                "status": "no_budget",
                "is_active": True,
            }
        )

    rows_out.sort(key=lambda r: (-money_json(r["actual"]), r["category"] or ""))
    top_categories = rows_out[:5]
    total_variance = money_json(round(total_actual - total_budget, 2))
    return {
        "from_date": from_date.isoformat() if from_date else None,
        "to_date": to_date.isoformat() if to_date else None,
        "period_days": period_days,
        "total_budget_scaled": money_json(round(total_budget, 2)),
        "total_actual": money_json(round(total_actual, 2)),
        "total_variance": money_json(round(total_variance, 2)),
        "top_categories": top_categories,
        "rows": rows_out,
        "branch_id": branch_id,
        "branch_name": branch_name,
        "department_id": department_id,
        "department_name": department_name,
        "store_id": store_id,
        "store_name": store_name,
    }


_CF_FINANCING_TYPES = frozenset({"coa_opening"})
_CF_INVESTING_TYPES = frozenset()  # reserved for CapEx / fixed-asset sources


def _empty_cf_bucket() -> dict:
    return {"inflows": 0.0, "outflows": 0.0, "net": 0.0}


def _round_cf_bucket(bucket: dict) -> dict:
    return {
        "inflows": money_json(round(money_json(bucket["inflows"]), 2)),
        "outflows": money_json(round(money_json(bucket["outflows"]), 2)),
        "net": money_json(
            round(money_json(bucket["inflows"]) - money_json(bucket["outflows"]), 2)
        ),
    }


def cash_flow_activity(
    source_type: str | None,
    *,
    transfer_kind: str | None = None,
) -> str:
    """Classify a liquid-GL journal into operating|investing|financing|transfers (BR-10.6)."""
    st = (source_type or "").strip().lower()
    if st == "cash_transfer":
        kind = (transfer_kind or "transfer").strip().lower()
        if kind in {"deposit", "withdrawal"}:
            return "financing"
        return "transfers"
    if st in _CF_FINANCING_TYPES:
        return "financing"
    if st in _CF_INVESTING_TYPES:
        return "investing"
    # Default unknown/blank to operating (conservative for working-capital cash)
    return "operating"


async def cash_flow(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    store_id: str | None = None,
    branch_id: str | None = None,
    limit_store_ids: list[str] | None = None,
) -> dict:
    """Cash flow from cash + bank GL accounts with O/I/F sections (BR-10.6 / BR-14.5).

    Optional ``store_id`` / ``branch_id`` restrict lines to journals attributable to that
    location (expenses, POS, sales returns, customer payments on store invoices). Unlocated
    financing/transfers (e.g. ``cash_transfer``, ``coa_opening``) are omitted when filtered.
    """
    from app.accounting import (
        _pnl_journal_ids_for_stores,
        _pnl_store_ids,
        ensure_default_accounts,
    )

    empty_sections = {
        "operating": _round_cf_bucket(_empty_cf_bucket()),
        "investing": _round_cf_bucket(_empty_cf_bucket()),
        "financing": _round_cf_bucket(_empty_cf_bucket()),
        "transfers": _round_cf_bucket(_empty_cf_bucket()),
    }
    store_ids = await _pnl_store_ids(
        db, tenant_id, store_id=store_id, branch_id=branch_id, limit_store_ids=limit_store_ids
    )
    location_filter = store_ids is not None
    allowed_journal_ids: set[str] | None = None
    if location_filter:
        allowed_journal_ids = await _cf_journal_ids_for_location(
            db,
            tenant_id,
            store_ids or [],
            branch_id=branch_id,
            pnl_helper=_pnl_journal_ids_for_stores,
        )

    await ensure_default_accounts(db, tenant_id)
    liquid = (
        await db.execute(
            select(m.Account).where(
                m.Account.tenant_id == tenant_id,
                (m.Account.is_cash_account.is_(True)) | (m.Account.is_bank_account.is_(True)),
            )
        )
    ).scalars().all()
    if not liquid:
        # Fallback for pre-flag DBs mid-migration
        cash = (
            await db.execute(
                select(m.Account).where(m.Account.tenant_id == tenant_id, m.Account.code == "1000")
            )
        ).scalar_one_or_none()
        liquid = [cash] if cash else []
    if not liquid:
        return {
            "inflows": 0,
            "outflows": 0,
            "net": 0,
            **empty_sections,
            "lines": [],
            "accounts": [],
            "from_date": from_date.isoformat() if from_date else None,
            "to_date": to_date.isoformat() if to_date else None,
            "store_id": store_id,
            "branch_id": branch_id,
            "mode": "journals" if location_filter or from_date or to_date else "all",
        }

    account_ids = [a.id for a in liquid]
    by_id = {a.id: a for a in liquid}
    stmt = (
        select(m.JournalEntryLine, m.JournalEntry)
        .join(m.JournalEntry, m.JournalEntry.id == m.JournalEntryLine.journal_entry_id)
        .where(
            m.JournalEntryLine.tenant_id == tenant_id,
            m.JournalEntry.tenant_id == tenant_id,
            m.JournalEntry.status == "posted",
            m.JournalEntryLine.account_id.in_(account_ids),
        )
    )
    if from_date:
        stmt = stmt.where(m.JournalEntry.entry_date >= from_date)
    if to_date:
        stmt = stmt.where(m.JournalEntry.entry_date <= to_date)
    if allowed_journal_ids is not None:
        if not allowed_journal_ids:
            return {
                "inflows": 0,
                "outflows": 0,
                "net": 0,
                **empty_sections,
                "lines": [],
                "accounts": [{"id": a.id, "code": a.code, "name": a.name} for a in liquid],
                "from_date": from_date.isoformat() if from_date else None,
                "to_date": to_date.isoformat() if to_date else None,
                "store_id": store_id,
                "branch_id": branch_id,
                "mode": "journals",
            }
        stmt = stmt.where(m.JournalEntry.id.in_(allowed_journal_ids))
    rows = (await db.execute(stmt.order_by(m.JournalEntry.entry_date.asc()))).all()

    transfer_ids = {
        entry.source_id
        for _line, entry in rows
        if (entry.source_type or "").strip().lower() == "cash_transfer" and entry.source_id
    }
    transfer_kinds: dict[str, str] = {}
    if transfer_ids:
        for tid, kind in (
            await db.execute(
                select(m.CashTransfer.id, m.CashTransfer.kind).where(
                    m.CashTransfer.tenant_id == tenant_id,
                    m.CashTransfer.id.in_(transfer_ids),
                )
            )
        ).all():
            transfer_kinds[tid] = kind

    buckets = {
        "operating": _empty_cf_bucket(),
        "investing": _empty_cf_bucket(),
        "financing": _empty_cf_bucket(),
        "transfers": _empty_cf_bucket(),
    }
    inflows = 0.0
    outflows = 0.0
    lines = []
    for line, entry in rows:
        debit = money_json(line.debit)
        credit = money_json(line.credit)
        inflows += debit
        outflows += credit
        activity = cash_flow_activity(
            entry.source_type,
            transfer_kind=transfer_kinds.get(entry.source_id or ""),
        )
        buckets[activity]["inflows"] += debit
        buckets[activity]["outflows"] += credit
        acct = by_id.get(line.account_id)
        lines.append(
            {
                "date": entry.entry_date,
                "entry_number": entry.entry_number,
                "description": entry.description,
                "account_code": acct.code if acct else None,
                "account_name": acct.name if acct else None,
                "inflow": money_json(debit),
                "outflow": money_json(credit),
                "source_type": entry.source_type,
                "activity": activity,
            }
        )
    return {
        "inflows": money_json(round(money_json(inflows), 2)),
        "outflows": money_json(round(money_json(outflows), 2)),
        "net": money_json(round(money_json(inflows) - money_json(outflows), 2)),
        "operating": _round_cf_bucket(buckets["operating"]),
        "investing": _round_cf_bucket(buckets["investing"]),
        "financing": _round_cf_bucket(buckets["financing"]),
        "transfers": _round_cf_bucket(buckets["transfers"]),
        "lines": lines,
        "accounts": [{"id": a.id, "code": a.code, "name": a.name} for a in liquid],
        "from_date": from_date.isoformat() if from_date else None,
        "to_date": to_date.isoformat() if to_date else None,
        "store_id": store_id,
        "branch_id": branch_id,
        "mode": "journals" if location_filter or from_date or to_date else "all",
    }


async def _cf_journal_ids_for_location(
    db: AsyncSession,
    tenant_id: str,
    store_ids: list[str],
    *,
    branch_id: str | None,
    pnl_helper,
) -> set[str]:
    """Posted journals whose liquid lines are attributable to store/branch (BR-14.5)."""
    ids: set[str] = set(
        await pnl_helper(db, tenant_id, store_ids, branch_id=branch_id)
    )
    # Customer payments against invoices at these stores
    if store_ids:
        pay_ids = set(
            (
                await db.execute(
                    select(m.CustomerPayment.id)
                    .join(
                        m.SalesInvoice,
                        m.SalesInvoice.id == m.CustomerPayment.sales_invoice_id,
                    )
                    .where(
                        m.CustomerPayment.tenant_id == tenant_id,
                        m.SalesInvoice.tenant_id == tenant_id,
                        m.SalesInvoice.store_id.in_(store_ids),
                    )
                )
            ).scalars().all()
        )
        if pay_ids:
            rows = (
                await db.execute(
                    select(m.JournalEntry.id).where(
                        m.JournalEntry.tenant_id == tenant_id,
                        m.JournalEntry.status == "posted",
                        m.JournalEntry.source_type == "customer_payment",
                        m.JournalEntry.source_id.in_(pay_ids),
                    )
                )
            ).scalars().all()
            ids.update(rows)
    return ids


def _prior_period_end(as_of_day) -> datetime:
    """Last calendar day of the month before as_of."""
    first = as_of_day.replace(day=1)
    prior = first - timedelta(days=1)
    return datetime(prior.year, prior.month, prior.day, 23, 59, 59, 999999)


def _prior_year_end(as_of_day) -> datetime:
    try:
        prior = as_of_day.replace(year=as_of_day.year - 1)
    except ValueError:
        prior = as_of_day.replace(year=as_of_day.year - 1, day=28)
    return datetime(prior.year, prior.month, prior.day, 23, 59, 59, 999999)


def _pack_balance_sheet(
    *,
    as_of_day,
    mode: str,
    assets: list[dict],
    liabilities: list[dict],
    equity: list[dict],
    compare: dict | None = None,
    store_id: str | None = None,
    branch_id: str | None = None,
    limit_store_ids: list[str] | None = None,
) -> dict:
    total_assets = money_json(round(sum(money_json(r["balance"]) for r in assets), 2))
    total_liabilities = money_json(
        round(sum(money_json(r["balance"]) for r in liabilities), 2)
    )
    total_equity = money_json(round(sum(money_json(r["balance"]) for r in equity), 2))
    total_le = money_json(round(total_liabilities + total_equity, 2))
    payload = {
        "as_of": as_of_day.isoformat() if hasattr(as_of_day, "isoformat") else str(as_of_day),
        "mode": mode,
        "store_id": store_id,
        "branch_id": branch_id,
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "total_equity": total_equity,
        "total_liabilities_and_equity": total_le,
        "balanced": abs(total_assets - total_le) < 0.01,
        "compare": compare,
    }
    return payload


def _merge_bs_compare(current: dict, prior: dict, compare_mode: str) -> dict:
    """Attach prior balances / deltas onto current BS sections."""

    def merge_section(cur_rows: list[dict], prior_rows: list[dict]) -> list[dict]:
        prior_by = {r["code"]: money_json(r["balance"]) for r in prior_rows}
        seen = set()
        out = []
        for r in cur_rows:
            code = r["code"]
            seen.add(code)
            prior_bal = prior_by.get(code, 0.0)
            bal = money_json(r["balance"])
            out.append(
                {
                    **r,
                    "prior_balance": money_json(round(prior_bal, 2)),
                    "delta": money_json(round(bal - prior_bal, 2)),
                }
            )
        for r in prior_rows:
            if r["code"] in seen:
                continue
            prior_bal = money_json(r["balance"])
            out.append(
                {
                    "code": r["code"],
                    "name": r["name"],
                    "balance": 0.0,
                    "prior_balance": money_json(round(prior_bal, 2)),
                    "delta": money_json(round(0.0 - prior_bal, 2)),
                }
            )
        return out

    assets = merge_section(current["assets"], prior["assets"])
    liabilities = merge_section(current["liabilities"], prior["liabilities"])
    equity = merge_section(current["equity"], prior["equity"])
    compare = {
        "mode": compare_mode,
        "as_of": prior["as_of"],
        "total_assets": prior["total_assets"],
        "total_liabilities": prior["total_liabilities"],
        "total_equity": prior["total_equity"],
        "total_liabilities_and_equity": prior["total_liabilities_and_equity"],
        "deltas": {
            "total_assets": money_json(
                round(
                    money_json(current["total_assets"]) - money_json(prior["total_assets"]),
                    2,
                )
            ),
            "total_liabilities": money_json(
                round(
                    money_json(current["total_liabilities"])
                    - money_json(prior["total_liabilities"]),
                    2,
                )
            ),
            "total_equity": money_json(
                round(
                    money_json(current["total_equity"]) - money_json(prior["total_equity"]),
                    2,
                )
            ),
            "total_liabilities_and_equity": money_json(
                round(
                    money_json(current["total_liabilities_and_equity"])
                    - money_json(prior["total_liabilities_and_equity"]),
                    2,
                )
            ),
        },
    }
    return _pack_balance_sheet(
        as_of_day=current["as_of"],
        mode=current["mode"],
        assets=assets,
        liabilities=liabilities,
        equity=equity,
        compare=compare,
    )


async def _balance_sheet_at(
    db: AsyncSession,
    tenant_id: str,
    *,
    as_of: datetime | None,
    store_id: str | None = None,
    branch_id: str | None = None,
    limit_store_ids: list[str] | None = None,
) -> dict:
    """Build BS at as_of from posted journals, or live balances when as_of is None.

    Optional ``store_id`` / ``branch_id`` scopes to journals attributable to that
    location (same helper as P&L / cash-flow) and forces journal reconstruction.
    """
    from app.accounting import (
        _pnl_journal_ids_for_stores,
        _pnl_store_ids,
        _signed_balance_delta,
        ensure_default_accounts,
    )

    await ensure_default_accounts(db, tenant_id)
    accounts = (
        await db.execute(
            select(m.Account).where(m.Account.tenant_id == tenant_id).order_by(m.Account.code)
        )
    ).scalars().all()

    store_ids = await _pnl_store_ids(
        db, tenant_id, store_id=store_id, branch_id=branch_id, limit_store_ids=limit_store_ids
    )
    location_filter = store_ids is not None
    effective_as_of = as_of
    if location_filter and effective_as_of is None:
        today = datetime.utcnow().date()
        effective_as_of = datetime(
            today.year, today.month, today.day, 23, 59, 59, 999999
        )

    if effective_as_of is None:
        bal_by_id = {a.id: money_json(a.balance) for a in accounts}
        as_of_day = datetime.utcnow().date()
        mode = "balances"
    else:
        bal_by_id = {a.id: 0.0 for a in accounts}
        allowed_journal_ids: set[str] | None = None
        if location_filter:
            allowed_journal_ids = await _pnl_journal_ids_for_stores(
                db, tenant_id, store_ids or [], branch_id=branch_id
            )
        stmt = (
            select(m.JournalEntryLine, m.Account)
            .join(m.JournalEntry, m.JournalEntry.id == m.JournalEntryLine.journal_entry_id)
            .join(m.Account, m.Account.id == m.JournalEntryLine.account_id)
            .where(
                m.JournalEntryLine.tenant_id == tenant_id,
                m.JournalEntry.tenant_id == tenant_id,
                m.JournalEntry.status == "posted",
                m.JournalEntry.entry_date <= effective_as_of,
                m.Account.tenant_id == tenant_id,
            )
        )
        if allowed_journal_ids is not None:
            if not allowed_journal_ids:
                stmt = stmt.where(m.JournalEntry.id.in_([]))
            else:
                stmt = stmt.where(m.JournalEntry.id.in_(allowed_journal_ids))
        for line, account in (await db.execute(stmt)).all():
            bal_by_id[account.id] = money_json(bal_by_id.get(account.id, 0)) + _signed_balance_delta(
                account.account_type,
                money_json(line.debit),
                money_json(line.credit),
            )
        as_of_day = effective_as_of.date()
        mode = "journals"

    def rows_for(account_type: str) -> list[dict]:
        rows = []
        for a in accounts:
            if a.account_type != account_type:
                continue
            bal = money_json(round(money_json(bal_by_id.get(a.id, 0)), 2))
            # Live balances mode keeps zero rows (back-compat); journal as-of omits zeros.
            if mode == "journals" and abs(bal) < 0.0001:
                continue
            rows.append({"code": a.code, "name": a.name, "balance": bal})
        return rows

    assets = rows_for("asset")
    liabilities = rows_for("liability")
    equity = rows_for("equity")
    income = sum(
        money_json(bal_by_id.get(a.id, 0)) for a in accounts if a.account_type == "income"
    )
    expense = sum(
        money_json(bal_by_id.get(a.id, 0)) for a in accounts if a.account_type == "expense"
    )
    retained = money_json(round(income - expense, 2))
    if abs(retained) > 0.0001:
        equity = [
            *equity,
            {"code": "RE", "name": "Retained earnings (computed)", "balance": retained},
        ]

    return _pack_balance_sheet(
        as_of_day=as_of_day,
        mode=mode,
        assets=assets,
        liabilities=liabilities,
        equity=equity,
        compare=None,
        store_id=store_id,
        branch_id=branch_id,
    )


async def balance_sheet(
    db: AsyncSession,
    tenant_id: str,
    *,
    as_of: datetime | None = None,
    compare: str | None = None,
    store_id: str | None = None,
    branch_id: str | None = None,
    limit_store_ids: list[str] | None = None,
) -> dict:
    """Point-in-time balance sheet (BR-14.5).

    - No ``as_of`` / compare / location: live ``Account.balance`` (back-compat, ``mode=balances``).
    - With ``as_of``: reconstruct from posted journal lines through that timestamp.
    - Optional ``store_id`` / ``branch_id``: attributable journals only (forces journals mode).
    - ``compare=prior_period|prior_year``: side-by-side prior balances and deltas.
      When compare is set without ``as_of``, uses end of today.
    """
    compare_mode = (compare or "").strip().lower() or None
    # Defense in depth: BalanceSheetCompareValue Query Literal rejects blank/unknown with 422.
    if compare_mode and compare_mode not in {"prior_period", "prior_year"}:
        from fastapi import HTTPException

        raise HTTPException(
            status_code=400,
            detail="compare must be prior_period or prior_year",
        )

    effective_as_of = as_of
    if compare_mode and effective_as_of is None:
        today = datetime.utcnow().date()
        effective_as_of = datetime(
            today.year, today.month, today.day, 23, 59, 59, 999999
        )

    current = await _balance_sheet_at(
        db,
        tenant_id,
        as_of=effective_as_of,
        store_id=store_id,
        branch_id=branch_id,
        limit_store_ids=limit_store_ids,
    )
    if not compare_mode:
        return current

    as_of_day = parse_date(current["as_of"])
    if as_of_day is None:
        as_of_day = datetime.utcnow()
    day = as_of_day.date() if isinstance(as_of_day, datetime) else as_of_day
    if compare_mode == "prior_year":
        prior_dt = _prior_year_end(day)
    else:
        prior_dt = _prior_period_end(day)
    prior = await _balance_sheet_at(
        db,
        tenant_id,
        as_of=prior_dt,
        store_id=store_id,
        branch_id=branch_id,
        limit_store_ids=limit_store_ids,
    )
    return _merge_bs_compare(current, prior, compare_mode)
