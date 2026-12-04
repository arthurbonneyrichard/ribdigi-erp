"""Physical stock count sessions with variance adjustments."""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.locks import lock_row
from app.doc_numbers import next_stock_count_number
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative
from app.inventory import allocate_unlocated_stock, apply_stock_change, get_or_create_warehouse_stock

# Lifecycle statuses for StockCount (create → draft; complete → completed; cancel → cancelled).
COUNT_STATUSES = frozenset({"draft", "completed", "cancelled"})


async def get_warehouse(db: AsyncSession, tenant_id: str, warehouse_id: str) -> m.Warehouse:
    wh = (
        await db.execute(
            select(m.Warehouse).where(
                m.Warehouse.id == warehouse_id,
                m.Warehouse.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if not wh:
        raise HTTPException(status_code=404, detail="Warehouse not found")
    return wh


async def get_count(db: AsyncSession, tenant_id: str, count_id: str) -> m.StockCount:
    row = (
        await db.execute(
            select(m.StockCount).where(
                m.StockCount.id == count_id,
                m.StockCount.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Stock count not found")
    return row


async def list_count_items(
    db: AsyncSession, tenant_id: str, count_id: str
) -> list[m.StockCountItem]:
    return list(
        (
            await db.execute(
                select(m.StockCountItem)
                .where(
                    m.StockCountItem.tenant_id == tenant_id,
                    m.StockCountItem.stock_count_id == count_id,
                )
                .order_by(m.StockCountItem.created_at.asc())
            )
        )
        .scalars()
        .all()
    )


def serialize_item(item: m.StockCountItem, *, product: m.Product | None = None) -> dict:
    counted = None if item.counted_qty is None else money_json(item.counted_qty)
    expected = money_json(item.expected_qty)
    variance = None if counted is None else money_json(round(counted - expected, 3))
    return {
        "id": item.id,
        "product_id": item.product_id,
        "product_name": product.name if product else None,
        "product_sku": product.sku if product else None,
        "expected_qty": expected,
        "counted_qty": counted,
        "variance": variance,
        "notes": item.notes,
    }


async def serialize_count(db: AsyncSession, count: m.StockCount) -> dict:
    items = await list_count_items(db, count.tenant_id, count.id)
    product_ids = [i.product_id for i in items]
    products: dict[str, m.Product] = {}
    if product_ids:
        rows = (
            await db.execute(
                select(m.Product).where(
                    m.Product.tenant_id == count.tenant_id,
                    m.Product.id.in_(product_ids),
                )
            )
        ).scalars().all()
        products = {p.id: p for p in rows}
    counted_lines = sum(1 for i in items if i.counted_qty is not None)
    return {
        "id": count.id,
        "count_number": count.count_number,
        "warehouse_id": count.warehouse_id,
        "status": count.status,
        "notes": count.notes,
        "created_by": count.created_by,
        "completed_by": count.completed_by,
        "completed_at": count.completed_at,
        "created_at": count.created_at,
        "item_count": len(items),
        "counted_item_count": counted_lines,
        "can_cancel": count.status == "draft",
        "items": [serialize_item(i, product=products.get(i.product_id)) for i in items],
    }


async def list_counts(
    db: AsyncSession,
    tenant_id: str,
    *,
    status: str | None = None,
    limit: int = 50,
) -> list[m.StockCount]:
    stmt = (
        select(m.StockCount)
        .where(m.StockCount.tenant_id == tenant_id)
        .order_by(m.StockCount.created_at.desc())
        .limit(limit)
    )
    if status is not None:
        # Schema StockCountReportStatusValue rejects blank/invalid → 422;
        # keep allow-list defense-in-depth (no silent empty filter / blank→all).
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in COUNT_STATUSES:
            raise HTTPException(
                status_code=422,
                detail="status must be draft, completed, or cancelled",
            )
        else:
            stmt = stmt.where(m.StockCount.status == wanted)
    return list((await db.execute(stmt)).scalars().all())


async def _resolve_product_ids(
    db: AsyncSession,
    *,
    tenant_id: str,
    warehouse_id: str,
    product_ids: list[str] | None,
) -> list[str]:
    if product_ids:
        ids: list[str] = []
        for pid in product_ids:
            product = (
                await db.execute(
                    select(m.Product).where(
                        m.Product.id == pid,
                        m.Product.tenant_id == tenant_id,
                        m.Product.is_active == True,  # noqa: E712
                    )
                )
            ).scalar_one_or_none()
            if not product:
                raise HTTPException(status_code=404, detail=f"Product not found: {pid}")
            if pid not in ids:
                ids.append(pid)
        if not ids:
            raise HTTPException(status_code=400, detail="No valid products for stock count")
        return ids

    stock_rows = (
        await db.execute(
            select(m.WarehouseStock.product_id).where(
                m.WarehouseStock.tenant_id == tenant_id,
                m.WarehouseStock.warehouse_id == warehouse_id,
            )
        )
    ).scalars().all()
    ids = list(dict.fromkeys(stock_rows))

    # Include products with consolidated stock not yet located at this warehouse.
    active = (
        await db.execute(
            select(m.Product).where(
                m.Product.tenant_id == tenant_id,
                m.Product.is_active == True,  # noqa: E712
                m.Product.stock_qty > 0,
            )
        )
    ).scalars().all()
    for product in active:
        if product.id not in ids:
            ids.append(product.id)

    if not ids:
        # Empty warehouse: still allow a count of all active products at zero.
        ids = list(
            (
                await db.execute(
                    select(m.Product.id).where(
                        m.Product.tenant_id == tenant_id,
                        m.Product.is_active == True,  # noqa: E712
                    )
                )
            )
            .scalars()
            .all()
        )
    if not ids:
        raise HTTPException(status_code=400, detail="No products available for stock count")
    return ids


async def create_count(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    warehouse_id: str,
    notes: str | None = None,
    product_ids: list[str] | None = None,
) -> m.StockCount:
    await get_warehouse(db, tenant_id, warehouse_id)
    if user_id:
        from app import store_access as store_access_svc

        await store_access_svc.assert_warehouse_access(
            db, tenant_id=tenant_id, user_id=user_id, warehouse_id=warehouse_id
        )
    ids = await _resolve_product_ids(
        db, tenant_id=tenant_id, warehouse_id=warehouse_id, product_ids=product_ids
    )

    count = m.StockCount(
        tenant_id=tenant_id,
        warehouse_id=warehouse_id,
        count_number=await next_stock_count_number(db, tenant_id),
        status="draft",
        notes=optional_honest_narrative(notes, label="stock count notes"),
        created_by=user_id,
    )
    db.add(count)
    await db.flush()

    for product_id in ids:
        await allocate_unlocated_stock(
            db, tenant_id=tenant_id, warehouse_id=warehouse_id, product_id=product_id
        )
        stock = await get_or_create_warehouse_stock(
            db, tenant_id=tenant_id, warehouse_id=warehouse_id, product_id=product_id
        )
        db.add(
            m.StockCountItem(
                tenant_id=tenant_id,
                stock_count_id=count.id,
                product_id=product_id,
                expected_qty=money_json(stock.quantity or 0),
                counted_qty=None,
            )
        )
    await db.flush()
    return count


async def update_count_items(
    db: AsyncSession,
    *,
    tenant_id: str,
    count_id: str,
    items: list[dict],
) -> m.StockCount:
    count = await get_count(db, tenant_id, count_id)
    if count.status != "draft":
        raise HTTPException(status_code=409, detail=f"Cannot update count in status {count.status}")
    if not items:
        raise HTTPException(status_code=400, detail="items is required")

    existing = {i.product_id: i for i in await list_count_items(db, tenant_id, count_id)}
    for raw in items:
        product_id = str(raw.get("product_id") or "").strip()
        if not product_id or product_id not in existing:
            raise HTTPException(status_code=404, detail=f"Count line not found for product {product_id}")
        if "counted_qty" not in raw:
            raise HTTPException(status_code=400, detail="counted_qty is required for each item")
        try:
            qty = money_json(raw.get("counted_qty"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="counted_qty must be a number") from exc
        if qty < 0:
            raise HTTPException(status_code=400, detail="counted_qty cannot be negative")
        line = existing[product_id]
        line.counted_qty = money_json(round(qty, 3))
        # Schema StockCountItemNotesValue rejects blank/garbage → 422; explicit null clears.
        if "notes" in raw:
            notes_val = raw.get("notes")
            if notes_val is None:
                line.notes = None
            else:
                # Defense-in-depth vs OpenAPI StockCountItemNotesValue (**422**).
                line.notes = optional_honest_narrative(
                    str(notes_val), label="stock count line notes"
                )
    await db.flush()
    return count


async def complete_count(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    count_id: str,
) -> m.StockCount:
    await lock_row(db, m.StockCount, count_id, tenant_id)
    count = await get_count(db, tenant_id, count_id)
    await db.refresh(count, with_for_update=True)  # serialise concurrent post/approve (no double booking)
    if count.status != "draft":
        raise HTTPException(status_code=409, detail=f"Cannot complete count in status {count.status}")

    items = await list_count_items(db, tenant_id, count_id)
    if not items:
        raise HTTPException(status_code=400, detail="Stock count has no lines")
    missing = [i.product_id for i in items if i.counted_qty is None]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"counted_qty required for all lines ({len(missing)} remaining)",
        )

    for item in items:
        expected = money_json(item.expected_qty or 0)
        counted = money_json(item.counted_qty or 0)
        variance = money_json(round(counted - expected, 3))
        if abs(variance) < 1e-9:
            continue
        await apply_stock_change(
            db,
            tenant_id=tenant_id,
            product_id=item.product_id,
            quantity_delta=variance,
            movement_type="adjustment",
            user_id=user_id,
            reference_type="stock_count",
            reference_id=count.id,
            notes=f"Stock count {count.count_number} variance",
            warehouse_id=count.warehouse_id,
            allow_negative=True,
        )
        from app.accounting import post_stock_adjustment_journal

        await post_stock_adjustment_journal(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            product_id=item.product_id,
            quantity_delta=variance,
            reason="stock_count",
        )

    count.status = "completed"
    count.completed_by = user_id
    count.completed_at = datetime.utcnow()
    await db.flush()
    return count


async def cancel_count(
    db: AsyncSession,
    *,
    tenant_id: str,
    count_id: str,
    user_id: str | None = None,
    reason: str | None = None,
) -> m.StockCount:
    await lock_row(db, m.StockCount, count_id, tenant_id)
    reason_s = require_honest_narrative(reason, label="cancel reason")
    count = await get_count(db, tenant_id, count_id)
    if count.status != "draft":
        raise HTTPException(status_code=409, detail=f"Cannot cancel count in status {count.status}")
    count.status = "cancelled"
    count.notes = ((count.notes or "") + f"\nCancel: {reason_s}").strip()
    db.add(
        m.AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            action="stock_count_cancelled",
            entity="stock_count",
            entity_id=count.id,
            details={"count_number": count.count_number, "reason": reason_s},
        )
    )
    await db.flush()
    return count
