"""Warehouse bins (shelf positions) and personal dashboard widget choices.

Bins are a *location layer*. Warehouse stock stays the single source of truth for how much there
is; bins only say where it sits. Putting stock away can never locate more than the warehouse holds,
and a report shows what is still unlocated or over-located. Sales and stock moves do not change bins
on their own: use take-out/move, or the pick suggestion, to keep them in step.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import models as m
from app import warehouses as wh_svc
from app.db import get_db
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative
from app.schemas import PositiveQtyValue, UuidIdValue
from app.security import current_claims, require_permission

router = APIRouter(tags=["bins"])
Read = Depends(require_permission("inventory", "read"))
Write = Depends(require_permission("inventory", "write"))
Code = Annotated[str, Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,29}$")]

WIDGETS = (
    "sales_today", "sales_trend", "low_stock", "expiring_batches", "overdue_receivables",
    "pending_approvals", "follow_ups_due", "top_products", "payables_due", "recent_activity",
)


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


class BinCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    warehouse_id: UuidIdValue
    code: Code
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None


class BinUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    is_active: bool | None = None


class PutAway(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bin_id: UuidIdValue
    product_id: UuidIdValue
    quantity: PositiveQtyValue


class BinMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_bin_id: UuidIdValue
    to_bin_id: UuidIdValue
    product_id: UuidIdValue
    quantity: PositiveQtyValue


class TakeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bin_id: UuidIdValue
    product_id: UuidIdValue
    quantity: PositiveQtyValue
    reason: Literal["picked", "damaged", "moved_out", "count_correction"]


class WidgetsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    widgets: Annotated[list[Literal[
        "sales_today", "sales_trend", "low_stock", "expiring_batches", "overdue_receivables",
        "pending_approvals", "follow_ups_due", "top_products", "payables_due", "recent_activity",
    ]], Field(max_length=len(WIDGETS))]


def _ser(b: m.WarehouseBin) -> dict:
    return {"id": b.id, "warehouse_id": b.warehouse_id, "code": b.code, "name": b.name, "is_active": bool(b.is_active)}


async def _bin(db: AsyncSession, tenant_id: str, bin_id: str, *, active: bool = False) -> m.WarehouseBin:
    row = (
        await db.execute(select(m.WarehouseBin).where(m.WarehouseBin.id == bin_id, m.WarehouseBin.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Bin not found")
    if active and not row.is_active:
        raise HTTPException(status_code=409, detail="This bin is switched off")
    return row


async def _product(db: AsyncSession, tenant_id: str, product_id: str) -> m.Product:
    row = (
        await db.execute(select(m.Product).where(m.Product.id == product_id, m.Product.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return row


async def _on_hand(db: AsyncSession, tenant_id: str, warehouse_id: str, product_id: str) -> float:
    v = (
        await db.execute(
            select(m.WarehouseStock.quantity).where(
                m.WarehouseStock.tenant_id == tenant_id,
                m.WarehouseStock.warehouse_id == warehouse_id,
                m.WarehouseStock.product_id == product_id,
            )
        )
    ).scalar_one_or_none()
    return float(v or 0)


async def _located(db: AsyncSession, tenant_id: str, warehouse_id: str, product_id: str) -> float:
    v = (
        await db.execute(
            select(func.coalesce(func.sum(m.WarehouseBinStock.quantity), 0))
            .join(m.WarehouseBin, m.WarehouseBin.id == m.WarehouseBinStock.bin_id)
            .where(
                m.WarehouseBinStock.tenant_id == tenant_id,
                m.WarehouseBin.warehouse_id == warehouse_id,
                m.WarehouseBinStock.product_id == product_id,
            )
        )
    ).scalar_one()
    return float(v or 0)


async def _slot(db: AsyncSession, tenant_id: str, bin_id: str, product_id: str, *, create: bool) -> m.WarehouseBinStock | None:
    row = (
        await db.execute(
            select(m.WarehouseBinStock)
            .where(
                m.WarehouseBinStock.tenant_id == tenant_id,
                m.WarehouseBinStock.bin_id == bin_id,
                m.WarehouseBinStock.product_id == product_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None and create:
        row = m.WarehouseBinStock(tenant_id=tenant_id, bin_id=bin_id, product_id=product_id, quantity=0)
        db.add(row)
        await db.flush()
    return row


async def _audit(db, claims, action, entity_id, details=None):
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], module="inventory", action=action,
        entity="warehouse_bin", entity_id=entity_id, details=details or {},
    )


@router.get("/inventory/bins")
async def list_bins(
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    status: Annotated[Literal["active", "inactive"] | None, Query()] = None,
    claims=Read, db: AsyncSession = Depends(get_db),
):
    q = select(m.WarehouseBin).where(m.WarehouseBin.tenant_id == claims["tenant_id"])
    if warehouse_id:
        q = q.where(m.WarehouseBin.warehouse_id == warehouse_id)
    if status:
        q = q.where(m.WarehouseBin.is_active == (status == "active"))
    rows = (await db.execute(q.order_by(m.WarehouseBin.code))).scalars().all()
    return _env([_ser(r) for r in rows])


@router.post("/inventory/bins")
async def create_bin(payload: BinCreate, claims=Write, db: AsyncSession = Depends(get_db)):
    await wh_svc.require_active_warehouse(db, claims["tenant_id"], payload.warehouse_id)
    row = m.WarehouseBin(
        tenant_id=claims["tenant_id"], warehouse_id=payload.warehouse_id, code=payload.code.upper(),
        name=optional_honest_narrative(payload.name, label="bin name", max_length=120),
    )
    db.add(row)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="That bin code is already used in this warehouse")
    await _audit(db, claims, "bin_created", row.id, {"code": row.code})
    await db.commit()
    return _env(_ser(row), "Bin created")


@router.patch("/inventory/bins/{bin_id}")
async def update_bin(bin_id: UuidIdValue, payload: BinUpdate, claims=Write, db: AsyncSession = Depends(get_db)):
    row = await _bin(db, claims["tenant_id"], bin_id)
    if payload.name is not None:
        row.name = require_honest_narrative(payload.name, label="bin name", max_length=120)
    if payload.is_active is False:
        left = (
            await db.execute(
                select(func.coalesce(func.sum(m.WarehouseBinStock.quantity), 0)).where(
                    m.WarehouseBinStock.tenant_id == claims["tenant_id"], m.WarehouseBinStock.bin_id == row.id
                )
            )
        ).scalar_one()
        if float(left or 0) > 0:
            raise HTTPException(status_code=409, detail="Move or take out the stock in this bin before switching it off")
    if payload.is_active is not None:
        row.is_active = payload.is_active
    await db.commit()
    return _env(_ser(row), "Bin saved")


@router.get("/inventory/bins/{bin_id}/stock")
async def bin_stock(bin_id: UuidIdValue, claims=Read, db: AsyncSession = Depends(get_db)):
    row = await _bin(db, claims["tenant_id"], bin_id)
    rows = (
        await db.execute(
            select(m.WarehouseBinStock, m.Product.name, m.Product.sku)
            .join(m.Product, m.Product.id == m.WarehouseBinStock.product_id)
            .where(m.WarehouseBinStock.tenant_id == claims["tenant_id"], m.WarehouseBinStock.bin_id == row.id,
                   m.WarehouseBinStock.quantity > 0)
            .order_by(m.Product.name)
        )
    ).all()
    return _env({"bin": _ser(row), "items": [
        {"product_id": s.product_id, "product_name": n, "sku": sku, "quantity": money_json(s.quantity)} for s, n, sku in rows
    ]})


@router.post("/inventory/bins/put-away")
async def put_away(payload: PutAway, claims=Write, db: AsyncSession = Depends(get_db)):
    tenant_id = claims["tenant_id"]
    b = await _bin(db, tenant_id, payload.bin_id, active=True)
    await _product(db, tenant_id, payload.product_id)
    on_hand = await _on_hand(db, tenant_id, b.warehouse_id, payload.product_id)
    located = await _located(db, tenant_id, b.warehouse_id, payload.product_id)
    free = round(on_hand - located, 3)
    if payload.quantity > free + 1e-9:
        raise HTTPException(status_code=409, detail={
            "code": "NOT_ENOUGH_UNLOCATED_STOCK", "unlocated": money_json(max(free, 0)), "requested": money_json(payload.quantity)})
    slot = await _slot(db, tenant_id, b.id, payload.product_id, create=True)
    slot.quantity = round(float(slot.quantity) + payload.quantity, 3)
    await _audit(db, claims, "bin_put_away", b.id, {"product_id": payload.product_id, "quantity": money_json(payload.quantity)})
    await db.commit()
    return _env({"bin_id": b.id, "product_id": payload.product_id, "quantity": money_json(slot.quantity)}, "Put away")


@router.post("/inventory/bins/move")
async def move_between_bins(payload: BinMove, claims=Write, db: AsyncSession = Depends(get_db)):
    tenant_id = claims["tenant_id"]
    if payload.from_bin_id == payload.to_bin_id:
        raise HTTPException(status_code=422, detail="Choose two different bins")
    src = await _bin(db, tenant_id, payload.from_bin_id)
    dst = await _bin(db, tenant_id, payload.to_bin_id, active=True)
    if src.warehouse_id != dst.warehouse_id:
        raise HTTPException(status_code=409, detail="Bins must be in the same warehouse; use a stock transfer between warehouses")
    from_slot = await _slot(db, tenant_id, src.id, payload.product_id, create=False)
    have = float(from_slot.quantity) if from_slot else 0.0
    if payload.quantity > have + 1e-9:
        raise HTTPException(status_code=409, detail={"code": "NOT_ENOUGH_IN_BIN", "available": money_json(have)})
    to_slot = await _slot(db, tenant_id, dst.id, payload.product_id, create=True)
    from_slot.quantity = round(have - payload.quantity, 3)
    to_slot.quantity = round(float(to_slot.quantity) + payload.quantity, 3)
    await _audit(db, claims, "bin_moved", src.id, {"to": dst.id, "product_id": payload.product_id, "quantity": money_json(payload.quantity)})
    await db.commit()
    return _env({"from_quantity": money_json(from_slot.quantity), "to_quantity": money_json(to_slot.quantity)}, "Moved")


@router.post("/inventory/bins/take-out")
async def take_out(payload: TakeOut, claims=Write, db: AsyncSession = Depends(get_db)):
    tenant_id = claims["tenant_id"]
    b = await _bin(db, tenant_id, payload.bin_id)
    slot = await _slot(db, tenant_id, b.id, payload.product_id, create=False)
    have = float(slot.quantity) if slot else 0.0
    if payload.quantity > have + 1e-9:
        raise HTTPException(status_code=409, detail={"code": "NOT_ENOUGH_IN_BIN", "available": money_json(have)})
    slot.quantity = round(have - payload.quantity, 3)
    await _audit(db, claims, "bin_take_out", b.id, {"product_id": payload.product_id, "quantity": money_json(payload.quantity), "reason": payload.reason})
    await db.commit()
    return _env({"quantity": money_json(slot.quantity)}, "Taken out of the bin (warehouse stock is unchanged)")


@router.get("/inventory/bins/unlocated")
async def unlocated(
    warehouse_id: Annotated[UuidIdValue, Query()], claims=Read, db: AsyncSession = Depends(get_db)
):
    """Per product: on hand, located in bins, and the difference. Negative = more in bins than on hand."""
    tenant_id = claims["tenant_id"]
    await wh_svc.get_warehouse(db, tenant_id, warehouse_id)
    stock = (
        await db.execute(
            select(m.WarehouseStock.product_id, m.WarehouseStock.quantity, m.Product.name)
            .join(m.Product, m.Product.id == m.WarehouseStock.product_id)
            .where(m.WarehouseStock.tenant_id == tenant_id, m.WarehouseStock.warehouse_id == warehouse_id)
        )
    ).all()
    located = dict(
        (
            await db.execute(
                select(m.WarehouseBinStock.product_id, func.sum(m.WarehouseBinStock.quantity))
                .join(m.WarehouseBin, m.WarehouseBin.id == m.WarehouseBinStock.bin_id)
                .where(m.WarehouseBinStock.tenant_id == tenant_id, m.WarehouseBin.warehouse_id == warehouse_id)
                .group_by(m.WarehouseBinStock.product_id)
            )
        ).all()
    )
    seen, items = set(), []
    for pid, qty, name in stock:
        seen.add(pid)
        loc = float(located.get(pid) or 0)
        diff = round(float(qty or 0) - loc, 3)
        if diff != 0:
            items.append({"product_id": pid, "product_name": name, "on_hand": money_json(qty or 0),
                          "located": money_json(loc), "difference": money_json(diff)})
    for pid, loc in located.items():  # located with no warehouse stock row at all
        if pid not in seen and float(loc or 0) > 0:
            items.append({"product_id": pid, "product_name": None, "on_hand": 0, "located": money_json(loc), "difference": money_json(-float(loc))})
    items.sort(key=lambda x: x["difference"])
    return _env({"warehouse_id": warehouse_id, "items": items})


@router.get("/inventory/bins/pick-suggestion")
async def pick_suggestion(
    warehouse_id: Annotated[UuidIdValue, Query()],
    product_id: Annotated[UuidIdValue, Query()],
    quantity: Annotated[float, Query(gt=0, le=1e9, allow_inf_nan=False)],
    claims=Read, db: AsyncSession = Depends(get_db),
):
    """Which bins to pick from: smallest stock first, so bins empty out and free up."""
    tenant_id = claims["tenant_id"]
    await wh_svc.get_warehouse(db, tenant_id, warehouse_id)
    rows = (
        await db.execute(
            select(m.WarehouseBin.id, m.WarehouseBin.code, m.WarehouseBinStock.quantity)
            .join(m.WarehouseBinStock, m.WarehouseBinStock.bin_id == m.WarehouseBin.id)
            .where(m.WarehouseBin.tenant_id == tenant_id, m.WarehouseBin.warehouse_id == warehouse_id,
                   m.WarehouseBinStock.product_id == product_id, m.WarehouseBinStock.quantity > 0)
            .order_by(m.WarehouseBinStock.quantity, m.WarehouseBin.code)
        )
    ).all()
    left, picks = quantity, []
    for bid, code, have in rows:
        if left <= 1e-9:
            break
        take = min(left, float(have))
        picks.append({"bin_id": bid, "bin_code": code, "take": money_json(take), "in_bin": money_json(have)})
        left = round(left - take, 3)
    return _env({"picks": picks, "short": money_json(max(left, 0))})


# ---- personal dashboard widgets ------------------------------------------------------------

@router.get("/me/dashboard-widgets")
async def get_widgets(claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    row = (
        await db.execute(
            select(m.UserDashboardPref).where(
                m.UserDashboardPref.tenant_id == claims["tenant_id"], m.UserDashboardPref.user_id == claims["sub"]
            )
        )
    ).scalar_one_or_none()
    return _env({"available": list(WIDGETS), "widgets": list(row.widgets) if row else [], "customised": row is not None})


@router.put("/me/dashboard-widgets")
async def save_widgets(payload: WidgetsBody, claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    if len(set(payload.widgets)) != len(payload.widgets):
        raise HTTPException(status_code=422, detail="Each widget can appear once")
    row = (
        await db.execute(
            select(m.UserDashboardPref).where(
                m.UserDashboardPref.tenant_id == claims["tenant_id"], m.UserDashboardPref.user_id == claims["sub"]
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = m.UserDashboardPref(tenant_id=claims["tenant_id"], user_id=claims["sub"], widgets=list(payload.widgets))
        db.add(row)
    else:
        row.widgets = list(payload.widgets)
        row.updated_at = datetime.utcnow()
    await db.commit()
    return _env({"widgets": list(row.widgets)}, "Dashboard saved")


@router.delete("/me/dashboard-widgets")
async def reset_widgets(claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    row = (
        await db.execute(
            select(m.UserDashboardPref).where(
                m.UserDashboardPref.tenant_id == claims["tenant_id"], m.UserDashboardPref.user_id == claims["sub"]
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        await db.delete(row)
        await db.commit()
    return _env({"widgets": []}, "Dashboard reset to the default")
