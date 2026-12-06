"""Warehouse setup helpers (BR-2.4)."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative

WAREHOUSE_TYPES = frozenset({"retail", "bulk", "cold_storage", "other"})


def serialize_warehouse(row: m.Warehouse) -> dict:
    cap = getattr(row, "capacity", None)
    return {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "store_id": row.store_id,
        "name": row.name,
        "code": row.code,
        "warehouse_type": getattr(row, "warehouse_type", None) or "retail",
        "manager_id": getattr(row, "manager_id", None),
        "address": getattr(row, "address", None),
        "capacity": money_json(cap) if cap is not None else None,
        "is_active": bool(getattr(row, "is_active", True)),
    }


def _normalize_type(value: str | None) -> str:
    wt = (value or "retail").strip().lower()
    if wt not in WAREHOUSE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid warehouse_type; expected one of {sorted(WAREHOUSE_TYPES)}",
        )
    return wt


async def _assert_tenant_user(db: AsyncSession, tenant_id: str, user_id: str | None) -> str | None:
    if not user_id:
        return None
    user = (
        await db.execute(
            select(m.User).where(m.User.id == user_id, m.User.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found in tenant")
    return user.id


async def _assert_store(db: AsyncSession, tenant_id: str, store_id: str | None) -> str | None:
    if not store_id:
        return None
    store = (
        await db.execute(
            select(m.Store).where(m.Store.id == store_id, m.Store.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    return store.id


async def _assert_store_warehouse_unique(
    db: AsyncSession,
    tenant_id: str,
    store_id: str | None,
    *,
    exclude_id: str | None = None,
) -> None:
    """A store may have at most one linked warehouse. POS `warehouse_for_store` needs one row.

    `create_store` adds a default `WH-<store code>` warehouse. Linking the owner's
    own warehouse replaces that default while it is still unused (no stock on hand,
    no movements): the default is unlinked and deactivated. Any other linked
    warehouse blocks the link.
    """
    if not store_id:
        return
    stmt = select(m.Warehouse).where(
        m.Warehouse.tenant_id == tenant_id,
        m.Warehouse.store_id == store_id,
    )
    if exclude_id:
        stmt = stmt.where(m.Warehouse.id != exclude_id)
    existing = (await db.execute(stmt)).scalars().all()
    if not existing:
        return
    store_code = (
        await db.execute(select(m.Store.code).where(m.Store.id == store_id, m.Store.tenant_id == tenant_id))
    ).scalar_one_or_none()
    default_code = f"WH-{store_code}".upper() if store_code else None
    for wh in existing:
        if not default_code or (wh.code or "").upper() != default_code or not await _warehouse_unused(db, tenant_id, wh.id):
            raise HTTPException(
                status_code=400,
                detail="This store already has a warehouse. Unlink the other warehouse first.",
            )
    for wh in existing:
        wh.store_id = None
        wh.is_active = False
    await db.flush()


async def _warehouse_unused(db: AsyncSession, tenant_id: str, warehouse_id: str) -> bool:
    on_hand = (
        await db.execute(
            select(m.WarehouseStock.id).where(
                m.WarehouseStock.tenant_id == tenant_id,
                m.WarehouseStock.warehouse_id == warehouse_id,
                m.WarehouseStock.quantity != 0,
            ).limit(1)
        )
    ).scalar_one_or_none()
    if on_hand:
        return False
    moved = (
        await db.execute(
            select(m.StockMovement.id).where(
                m.StockMovement.tenant_id == tenant_id,
                m.StockMovement.warehouse_id == warehouse_id,
            ).limit(1)
        )
    ).scalar_one_or_none()
    return moved is None


async def get_warehouse(db: AsyncSession, tenant_id: str, warehouse_id: str) -> m.Warehouse:
    row = (
        await db.execute(
            select(m.Warehouse).where(
                m.Warehouse.id == warehouse_id, m.Warehouse.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Warehouse not found")
    return row


async def require_active_warehouse(
    db: AsyncSession, tenant_id: str, warehouse_id: str
) -> m.Warehouse:
    """Resolve warehouse for new stock ops / PO assign; inactive warehouses cannot be newly used."""
    row = await get_warehouse(db, tenant_id, warehouse_id)
    if not bool(getattr(row, "is_active", True)):
        raise HTTPException(status_code=400, detail="Warehouse is inactive")
    return row


async def require_warehouse_headroom(db: AsyncSession, tenant_id: str) -> None:
    """Without extra warehouses in the package: one, or one per store the company already runs."""
    from sqlalchemy import func

    from app import entitlements

    if await entitlements.allowed_for(db, tenant_id, "multi_warehouse"):
        return
    active = (
        await db.execute(
            select(func.count()).select_from(m.Warehouse).where(
                m.Warehouse.tenant_id == tenant_id, m.Warehouse.is_active.is_(True)
            )
        )
    ).scalar_one()
    stores = (
        await db.execute(
            select(func.count()).select_from(m.Store).where(
                m.Store.tenant_id == tenant_id, m.Store.is_active.is_(True)
            )
        )
    ).scalar_one()
    if int(active or 0) >= max(1, int(stores or 0)):
        holder = await db.get(m.Tenant, tenant_id)
        raise entitlements.upgrade_error(getattr(holder, "industry", None), "multi_warehouse")


async def create_warehouse(
    db: AsyncSession,
    *,
    tenant_id: str,
    name: str,
    code: str,
    store_id: str | None = None,
    warehouse_type: str | None = "retail",
    manager_id: str | None = None,
    address: str | None = None,
    capacity: float | None = None,
) -> m.Warehouse:
    # OpenAPI WarehouseCodeValue → 422; service defense-in-depth → 400.
    code_clean = require_honest_narrative(
        (code or "").strip().upper(), label="warehouse code", max_length=50
    )
    # OpenAPI WarehouseNameValue → 422; service defense-in-depth → 400.
    name_clean = require_honest_narrative(name, label="warehouse name", max_length=150)
    existing = (
        await db.execute(
            select(m.Warehouse).where(
                m.Warehouse.tenant_id == tenant_id, m.Warehouse.code == code_clean
            )
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Warehouse code already in use")
    if capacity is not None and capacity < 0:
        raise HTTPException(status_code=400, detail="capacity must be >= 0")
    linked_store = await _assert_store(db, tenant_id, store_id)
    await _assert_store_warehouse_unique(db, tenant_id, linked_store)
    await require_warehouse_headroom(db, tenant_id)
    row = m.Warehouse(
        tenant_id=tenant_id,
        name=name_clean,
        code=code_clean,
        store_id=linked_store,
        warehouse_type=_normalize_type(warehouse_type),
        manager_id=await _assert_tenant_user(db, tenant_id, manager_id),
        address=optional_honest_narrative(address, label="warehouse address", max_length=500),
        capacity=capacity,
        is_active=True,
    )
    db.add(row)
    await db.flush()
    return row


async def update_warehouse(
    db: AsyncSession,
    *,
    tenant_id: str,
    warehouse_id: str,
    name: str | None = None,
    store_id: str | None = None,
    clear_store: bool = False,
    warehouse_type: str | None = None,
    manager_id: str | None = None,
    clear_manager: bool = False,
    address: str | None = None,
    capacity: float | None = None,
    clear_capacity: bool = False,
    is_active: bool | None = None,
) -> m.Warehouse:
    row = await get_warehouse(db, tenant_id, warehouse_id)
    if name is not None:
        # OpenAPI WarehouseNameValue → 422; service defense-in-depth → 400.
        row.name = require_honest_narrative(name, label="warehouse name", max_length=150)
    if clear_store:
        row.store_id = None
    elif store_id is not None:
        linked_store = await _assert_store(db, tenant_id, store_id)
        await _assert_store_warehouse_unique(db, tenant_id, linked_store, exclude_id=row.id)
        row.store_id = linked_store
    if warehouse_type is not None:
        row.warehouse_type = _normalize_type(warehouse_type)
    if clear_manager:
        row.manager_id = None
    elif manager_id is not None:
        row.manager_id = await _assert_tenant_user(db, tenant_id, manager_id)
    if address is not None:
        row.address = optional_honest_narrative(
            address, label="warehouse address", max_length=500
        )
    if clear_capacity:
        row.capacity = None
    elif capacity is not None:
        if capacity < 0:
            raise HTTPException(status_code=400, detail="capacity must be >= 0")
        row.capacity = capacity
    if is_active is not None:
        if is_active and not row.is_active:
            await require_warehouse_headroom(db, tenant_id)
        row.is_active = bool(is_active)
    await db.flush()
    return row
