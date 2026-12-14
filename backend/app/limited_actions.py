"""The work behind the actions a company can put a limit on.

Each is used twice: by its own route, and when an approver releases a request from the approval
queue. Nothing here commits, and nothing here decides about limits.
"""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app import accounting as accounting_svc
from app import catalog as catalog_svc
from app import reports as reports_svc
from app import store_access as store_access_svc
from app.honesty import money_json
from app.inventory import STOCK_ADJUSTMENT_REASONS, STOCK_OUT_REFERENCE_TYPES, apply_stock_change


async def check_stock_adjust(db: AsyncSession, claims: dict, payload) -> None:
    reason = (payload.reason or "").strip().lower()
    if reason not in STOCK_ADJUSTMENT_REASONS:
        raise HTTPException(
            status_code=400,
            detail=f"reason must be one of {sorted(STOCK_ADJUSTMENT_REASONS)}",
        )
    await store_access_svc.require_location_warehouse(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=payload.warehouse_id or None,
    )


async def stock_adjust(db: AsyncSession, claims: dict, product_id: str, payload):
    reason = (payload.reason or "").strip().lower()
    product = await apply_stock_change(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        quantity_delta=money_json(payload.quantity),
        movement_type="adjustment",
        user_id=claims["sub"],
        notes=payload.notes,
        reason=reason,
        warehouse_id=payload.warehouse_id or None,
        allow_negative=True,
        reference_type="stock_adjustment",
    )
    await accounting_svc.post_stock_adjustment_journal(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        product_id=product_id,
        quantity_delta=money_json(payload.quantity),
        reason=reason,
    )
    return product


async def check_stock_out(db: AsyncSession, claims: dict, payload) -> tuple[str, str | None]:
    # Defense in depth — schema Literal already rejects omit/blank/invalid
    ref = (payload.reference_type or "").strip().lower()
    if ref not in STOCK_OUT_REFERENCE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"reference_type must be one of {sorted(STOCK_OUT_REFERENCE_TYPES)}",
        )
    # OpenAPI StockMovementReferenceIdValue → 422; catalog also defends → 400.
    from app.honesty import optional_honest_narrative

    ref_id = optional_honest_narrative(
        payload.reference_id, label="stock movement reference id", max_length=36
    )
    await store_access_svc.require_location_warehouse(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=payload.warehouse_id,
    )
    return ref, ref_id


async def stock_out(db: AsyncSession, claims: dict, payload, ref: str, ref_id: str | None) -> dict:
    result = await catalog_svc.stock_out_with_batch(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        product_id=payload.product_id,
        quantity=money_json(payload.quantity),
        unit_id=payload.unit_id,
        notes=payload.notes,
        warehouse_id=payload.warehouse_id,
        variant_id=payload.variant_id,
        batch_id=payload.batch_id,
        reference_type=ref,
        reference_id=ref_id,
    )
    result["reference_type"] = ref
    result["reference_id"] = ref_id
    # Sales/transfers are booked by their own documents; every other manual
    # stock-out is a write-off/internal use and must relieve GL inventory.
    if ref not in {"sale", "transfer"}:
        await accounting_svc.post_stock_adjustment_journal(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            product_id=payload.product_id,
            quantity_delta=-money_json(result.get("quantity_base") or 0),
            reason=f"stock_out_{ref}",
            variant_id=payload.variant_id,
        )
    return result


async def journal(db: AsyncSession, claims: dict, payload):
    return await accounting_svc.post_journal_entry(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        description=payload.description,
        reference=payload.reference,
        entry_date=reports_svc.parse_date(payload.entry_date),
        lines=[ln.model_dump() for ln in payload.lines],
    )
