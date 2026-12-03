"""Bakery production orders: plan a bake, check ingredients, bake it, record yield, labour and quality.

Completing an order runs the one real bake (`bakery.bake`), so stock, cost and best-before behave
exactly as a direct bake. Labour is costed here for reports only; it is not added to stock value
(wages are booked through payroll), so no extra journal is posted.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import bakery as base
from app import models as m
from app.honesty import money_json, optional_honest_narrative

OPEN = ("planned", "in_progress")


async def _order(db: AsyncSession, tenant_id: str, order_id: str, *, lock: bool = False) -> m.BakeryProductionOrder:
    q = select(m.BakeryProductionOrder).where(
        m.BakeryProductionOrder.id == order_id, m.BakeryProductionOrder.tenant_id == tenant_id
    )
    if lock:
        q = q.with_for_update()
    row = (await db.execute(q)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Production order not found")
    return row


async def requirements(db: AsyncSession, tenant_id: str, row: m.BakeryProductionOrder) -> list[dict]:
    """Ingredients this order needs against what is on hand now."""
    out = []
    for line in await base._recipe_lines(db, row.recipe_id):
        item = await db.get(m.Product, line.ingredient_id)
        need = base._qty(float(line.quantity) * float(row.planned_batches))
        have = base._qty(item.stock_qty) if item else 0.0
        out.append(
            {
                "ingredient_id": line.ingredient_id,
                "name": item.name if item else "Unknown",
                "need": need,
                "have": have,
                "short": base._qty(max(need - have, 0)),
                "cost": base._money(need * float(item.cost_price or 0)) if item else 0.0,
            }
        )
    return out


async def present(db: AsyncSession, row: m.BakeryProductionOrder, *, with_needs: bool = True) -> dict:
    product = await db.get(m.Product, row.product_id)
    needs = await requirements(db, row.tenant_id, row) if with_needs and row.status in OPEN else []
    actual = float(row.actual_qty) if row.actual_qty is not None else None
    full_cost = float(row.ingredient_cost or 0) + float(row.labour_cost or 0)
    return {
        "id": row.id,
        "order_number": row.order_number,
        "recipe_id": row.recipe_id,
        "product_id": row.product_id,
        "product_name": product.name if product else None,
        "planned_date": row.planned_date.isoformat(),
        "planned_batches": base._qty(row.planned_batches),
        "planned_qty": base._qty(row.planned_qty),
        "status": row.status,
        "assigned_to": row.assigned_to,
        "actual_qty": base._qty(actual) if actual is not None else None,
        "yield_pct": money_json(row.yield_pct) if row.yield_pct is not None else None,
        "labour_minutes": money_json(row.labour_minutes or 0),
        "labour_cost": base._money(row.labour_cost),
        "ingredient_cost": base._money(row.ingredient_cost),
        "full_unit_cost": base._money(full_cost / actual) if actual else None,
        "qc_status": row.qc_status,
        "qc_notes": row.qc_notes,
        "batch_id": row.batch_id,
        "notes": row.notes,
        "oven": row.oven,
        "oven_start_at": row.oven_start_at.isoformat() if row.oven_start_at else None,
        "oven_minutes": row.oven_minutes,
        "oven_end_at": (row.oven_start_at + timedelta(minutes=row.oven_minutes)).isoformat()
        if row.oven_start_at and row.oven_minutes
        else None,
        "needs": needs,
        "can_start": all(n["short"] <= 0 for n in needs) if needs else row.status in OPEN,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
    }


async def create(
    db: AsyncSession,
    tenant_id: str,
    *,
    recipe_id: str,
    batches: float,
    planned_date: date,
    assigned_to: str | None,
    notes: str | None,
    user_id: str | None,
) -> m.BakeryProductionOrder:
    recipe = await base._recipe(db, tenant_id, recipe_id)
    if not recipe.is_active:
        raise HTTPException(status_code=409, detail="This recipe is switched off")
    if assigned_to:
        user = await db.get(m.User, assigned_to)
        if user is None or user.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Baker not found")
    row = m.BakeryProductionOrder(
        tenant_id=tenant_id,
        order_number=await base._next_number(db, tenant_id, m.BakeryProductionOrder, "PO"),
        recipe_id=recipe.id,
        product_id=recipe.product_id,
        planned_date=planned_date,
        planned_batches=base._qty(batches),
        planned_qty=base._qty(float(recipe.yield_qty) * float(batches)),
        assigned_to=assigned_to,
        notes=optional_honest_narrative(notes, label="notes", max_length=500),
        created_by=user_id,
    )
    db.add(row)
    await db.flush()
    await base._audit(
        db, tenant_id, user_id, "bakery_production_planned", "bakery_production_order", row.id,
        {"order_number": row.order_number, "planned_qty": row.planned_qty},
    )
    return row


async def start(db: AsyncSession, tenant_id: str, order_id: str, *, user_id: str | None) -> m.BakeryProductionOrder:
    row = await _order(db, tenant_id, order_id, lock=True)
    if row.status != "planned":
        raise HTTPException(status_code=409, detail="Only a planned order can be started")
    short = [n for n in await requirements(db, tenant_id, row) if n["short"] > 0]
    if short:
        raise HTTPException(
            status_code=409,
            detail={"code": "INGREDIENT_SHORT", "message": "Not enough ingredients to start", "short": short},
        )
    row.status = "in_progress"
    row.started_at = datetime.utcnow()
    await base._audit(db, tenant_id, user_id, "bakery_production_started", "bakery_production_order", row.id, {})
    return row


async def complete(
    db: AsyncSession,
    tenant_id: str,
    order_id: str,
    *,
    actual_qty: float | None,
    labour_minutes: float,
    labour_rate_per_hour: float,
    qc_status: str,
    qc_notes: str | None,
    user_id: str | None,
) -> m.BakeryProductionOrder:
    row = await _order(db, tenant_id, order_id, lock=True)
    if row.status not in OPEN:
        raise HTTPException(status_code=409, detail="This order is already finished")
    notes = optional_honest_narrative(qc_notes, label="qc_notes", max_length=500)
    if qc_status == "failed" and not notes:
        raise HTTPException(status_code=422, detail="Say what failed the quality check")
    made = float(actual_qty) if actual_qty is not None else float(row.planned_qty)
    batch = await base.bake(
        db,
        tenant_id,
        recipe_id=row.recipe_id,
        batches=float(row.planned_batches),
        user_id=user_id,
        notes=f"Production {row.order_number}",
        made_qty=made,
    )
    row.batch_id = batch.id
    row.actual_qty = base._qty(made)
    row.yield_pct = money_json(round(made / float(row.planned_qty) * 100, 2)) if float(row.planned_qty) else None
    row.ingredient_cost = batch.total_cost
    row.labour_minutes = money_json(labour_minutes)
    row.labour_cost = base._money(float(labour_minutes) / 60.0 * float(labour_rate_per_hour))
    row.qc_status = qc_status
    row.qc_notes = notes
    row.status = "completed"
    row.completed_at = datetime.utcnow()
    await base._audit(
        db, tenant_id, user_id, "bakery_production_completed", "bakery_production_order", row.id,
        {"order_number": row.order_number, "actual_qty": row.actual_qty, "yield_pct": row.yield_pct, "qc": qc_status},
    )
    await db.flush()
    return row


async def cancel(
    db: AsyncSession, tenant_id: str, order_id: str, *, reason: str, user_id: str | None
) -> m.BakeryProductionOrder:
    row = await _order(db, tenant_id, order_id, lock=True)
    if row.status not in OPEN:
        raise HTTPException(status_code=409, detail="Only an open order can be cancelled")
    from app.honesty import require_honest_narrative

    why = require_honest_narrative(reason, label="reason", max_length=500)
    row.status = "cancelled"
    row.notes = f"{row.notes + chr(10) if row.notes else ''}Cancelled: {why}"
    await base._audit(db, tenant_id, user_id, "bakery_production_cancelled", "bakery_production_order", row.id, {"reason": why})
    return row


async def list_orders(
    db: AsyncSession, tenant_id: str, *, status: str | None = None, start: date | None = None, end: date | None = None
) -> list[m.BakeryProductionOrder]:
    q = select(m.BakeryProductionOrder).where(m.BakeryProductionOrder.tenant_id == tenant_id)
    if status:
        q = q.where(m.BakeryProductionOrder.status == status)
    if start:
        q = q.where(m.BakeryProductionOrder.planned_date >= start)
    if end:
        q = q.where(m.BakeryProductionOrder.planned_date <= end)
    q = q.order_by(m.BakeryProductionOrder.planned_date.desc(), m.BakeryProductionOrder.created_at.desc()).limit(300)
    return list((await db.execute(q)).scalars())


async def report(db: AsyncSession, tenant_id: str, *, start: date, end: date) -> dict:
    """Completed orders by product: yield, ingredient + labour cost, failed checks, and waste."""
    rows = (
        await db.execute(
            select(m.BakeryProductionOrder).where(
                m.BakeryProductionOrder.tenant_id == tenant_id,
                m.BakeryProductionOrder.status == "completed",
                m.BakeryProductionOrder.planned_date >= start,
                m.BakeryProductionOrder.planned_date <= end,
            )
        )
    ).scalars().all()
    by: dict[str, dict] = {}
    for r in rows:
        d = by.setdefault(
            r.product_id,
            {"product_id": r.product_id, "orders": 0, "planned_qty": 0.0, "actual_qty": 0.0,
             "ingredient_cost": 0.0, "labour_cost": 0.0, "qc_failed": 0},
        )
        d["orders"] += 1
        d["planned_qty"] += float(r.planned_qty)
        d["actual_qty"] += float(r.actual_qty or 0)
        d["ingredient_cost"] += float(r.ingredient_cost or 0)
        d["labour_cost"] += float(r.labour_cost or 0)
        d["qc_failed"] += 1 if r.qc_status == "failed" else 0
    waste = {
        pid: float(q or 0)
        for pid, q in (
            await db.execute(
                select(m.BakeryWaste.product_id, func.sum(m.BakeryWaste.quantity))
                .where(
                    m.BakeryWaste.tenant_id == tenant_id,
                    func.date(m.BakeryWaste.created_at) >= start,
                    func.date(m.BakeryWaste.created_at) <= end,
                )
                .group_by(m.BakeryWaste.product_id)
            )
        ).all()
    }
    items = []
    for pid, d in by.items():
        product = await db.get(m.Product, pid)
        full = d["ingredient_cost"] + d["labour_cost"]
        items.append(
            {
                "product_id": pid,
                "product_name": product.name if product else None,
                "orders": d["orders"],
                "planned_qty": base._qty(d["planned_qty"]),
                "actual_qty": base._qty(d["actual_qty"]),
                "yield_pct": money_json(round(d["actual_qty"] / d["planned_qty"] * 100, 2)) if d["planned_qty"] else None,
                "ingredient_cost": base._money(d["ingredient_cost"]),
                "labour_cost": base._money(d["labour_cost"]),
                "full_unit_cost": base._money(full / d["actual_qty"]) if d["actual_qty"] else None,
                "selling_price": base._money(product.selling_price) if product else 0.0,
                "qc_failed": d["qc_failed"],
                "waste_qty": base._qty(waste.get(pid, 0)),
            }
        )
    items.sort(key=lambda r: r["product_name"] or "")
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "orders": sum(i["orders"] for i in items),
        "items": items,
    }


async def suggestions(db: AsyncSession, tenant_id: str, *, target: date, weeks: int = 4) -> dict:
    """What to bake on `target`: average units sold on the same weekday over the last `weeks` weeks,
    less what is already planned for that day, in whole batches. A rule of thumb from sales
    history, not a forecast; it knows nothing about holidays or promotions."""
    import math

    weeks = max(1, min(12, int(weeks)))
    days = [target - timedelta(days=7 * i) for i in range(1, weeks + 1)]
    lo = datetime.combine(min(days), datetime.min.time())
    hi = datetime.combine(max(days) + timedelta(days=1), datetime.min.time())
    sold_rows = (
        await db.execute(
            select(
                m.BakerySaleLine.product_id,
                m.BakerySale.created_at,
                m.BakerySaleLine.quantity,
                m.BakerySaleLine.refunded_qty,
            )
            .join(m.BakerySale, m.BakerySale.id == m.BakerySaleLine.sale_id)
            .where(
                m.BakerySale.tenant_id == tenant_id,
                m.BakerySale.status.in_(base.SOLD),
                m.BakerySale.created_at >= lo,
                m.BakerySale.created_at < hi,
            )
        )
    ).all()
    wanted = set(days)
    sold: dict[str, float] = {}
    for product_id, at, qty, refunded in sold_rows:
        if at.date() in wanted:
            sold[product_id] = sold.get(product_id, 0.0) + float(qty or 0) - float(refunded or 0)
    planned_rows = (
        await db.execute(
            select(m.BakeryProductionOrder.recipe_id, func.coalesce(func.sum(m.BakeryProductionOrder.planned_qty), 0))
            .where(
                m.BakeryProductionOrder.tenant_id == tenant_id,
                m.BakeryProductionOrder.planned_date == target,
                m.BakeryProductionOrder.status != "cancelled",
            )
            .group_by(m.BakeryProductionOrder.recipe_id)
        )
    ).all()
    planned = {r: float(q) for r, q in planned_rows}
    recipes = (
        await db.execute(
            select(m.BakeryRecipe, m.Product.name)
            .join(m.Product, m.Product.id == m.BakeryRecipe.product_id)
            .where(m.BakeryRecipe.tenant_id == tenant_id, m.BakeryRecipe.is_active.is_(True))
            .order_by(m.Product.name)
        )
    ).all()
    items = []
    for recipe, name in recipes:
        avg = max(0.0, sold.get(recipe.product_id, 0.0)) / weeks
        already = planned.get(recipe.id, 0.0)
        gap = max(0.0, avg - already)
        yield_qty = float(recipe.yield_qty) or 1.0
        batches = math.ceil(gap / yield_qty - 1e-9) if gap > 0 else 0
        items.append(
            {
                "recipe_id": recipe.id,
                "recipe_name": recipe.name,
                "product_name": name,
                "average_sold": round(avg, 1),
                "already_planned": round(already, 1),
                "yield_per_batch": yield_qty,
                "suggested_batches": batches,
                "suggested_qty": round(batches * yield_qty, 1),
            }
        )
    return {
        "date": target.isoformat(),
        "weekday_basis": target.strftime("%A"),
        "weeks": weeks,
        "method": "Average sold on the same weekday over recent weeks, less what is already planned.",
        "items": items,
    }


async def schedule(
    db: AsyncSession,
    tenant_id: str,
    order_id: str,
    *,
    oven: str,
    start_at: datetime,
    minutes: int,
    user_id: str | None,
) -> m.BakeryProductionOrder:
    """Give a bake an oven and a time. Times are the shop's wall-clock time, stored as typed.
    An oven cannot hold two open bakes at once."""
    row = await _order(db, tenant_id, order_id, lock=True)
    if row.status not in OPEN:
        raise HTTPException(status_code=409, detail="Only a planned or running bake can be scheduled")
    oven = optional_honest_narrative(oven, label="oven", max_length=60)
    if not oven:
        raise HTTPException(status_code=422, detail="Oven name is required")
    end = start_at + timedelta(minutes=minutes)
    others = (
        await db.execute(
            select(m.BakeryProductionOrder).where(
                m.BakeryProductionOrder.tenant_id == tenant_id,
                m.BakeryProductionOrder.id != row.id,
                m.BakeryProductionOrder.status.in_(OPEN),
                func.lower(m.BakeryProductionOrder.oven) == oven.lower(),
                m.BakeryProductionOrder.oven_start_at.is_not(None),
            )
        )
    ).scalars().all()
    for o in others:
        o_end = o.oven_start_at + timedelta(minutes=o.oven_minutes or 0)
        if o.oven_start_at < end and start_at < o_end:
            raise HTTPException(
                status_code=409,
                detail=f"{o.oven} is already taken by {o.order_number} from {o.oven_start_at:%H:%M} to {o_end:%H:%M}",
            )
    row.oven, row.oven_start_at, row.oven_minutes = oven, start_at, minutes
    await base._audit(
        db, tenant_id, user_id, "bakery_production_scheduled", "bakery_production_order", row.id,
        {"order_number": row.order_number, "oven": oven, "start": start_at.isoformat(), "minutes": minutes},
    )
    return row


async def oven_day(db: AsyncSession, tenant_id: str, day: date) -> dict:
    """Open bakes planned for a day, by oven in time order, plus the ones with no oven yet."""
    rows = await list_orders(db, tenant_id, status=None, start=day, end=day)
    rows = [r for r in rows if r.status in OPEN]
    ovens: dict[str, list[dict]] = {}
    unscheduled = []
    for r in sorted(rows, key=lambda r: (r.oven_start_at or datetime.max, r.order_number)):
        item = await present(db, r, with_needs=False)
        if r.oven and r.oven_start_at:
            ovens.setdefault(r.oven, []).append(item)
        else:
            unscheduled.append(item)
    return {
        "date": day.isoformat(),
        "ovens": [{"oven": k, "bakes": v} for k, v in sorted(ovens.items(), key=lambda kv: kv[0].lower())],
        "unscheduled": unscheduled,
    }
