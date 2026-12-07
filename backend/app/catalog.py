"""Product variants and batch/expiry inventory helpers."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import schema_compat
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative
from app.inventory import apply_stock_change

_SKU_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def normalize_sku(value: str | None) -> str | None:
    sku = (value or "").strip().upper()
    if not sku:
        return None
    if not _SKU_RE.fullmatch(sku):
        raise HTTPException(
            status_code=400,
            detail="SKU must be 1–100 chars: letters, digits, . _ - (start alphanumeric)",
        )
    return sku


async def sku_in_use(
    db: AsyncSession,
    tenant_id: str,
    sku: str,
    *,
    exclude_product_id: str | None = None,
    exclude_variant_id: str | None = None,
) -> bool:
    if await schema_compat.tenant_value_in_use(
        db, "products", tenant_id, "sku", sku, exclude_id=exclude_product_id
    ):
        return True
    return await schema_compat.tenant_value_in_use(
        db, "product_variants", tenant_id, "sku", sku, exclude_id=exclude_variant_id
    )


async def assert_sku_available(
    db: AsyncSession,
    tenant_id: str,
    sku: str,
    *,
    exclude_product_id: str | None = None,
    exclude_variant_id: str | None = None,
) -> None:
    if await sku_in_use(
        db,
        tenant_id,
        sku,
        exclude_product_id=exclude_product_id,
        exclude_variant_id=exclude_variant_id,
    ):
        raise HTTPException(status_code=409, detail="SKU already in use")


# Services quoted from the Ribdigi House CRM. They carry no stock, so they are never low or out of it.
SERVICE_CATEGORY, SERVICE_SKU_PREFIX = "CRM services", "SVC"


def is_service_item(product) -> bool:
    return product.category == SERVICE_CATEGORY and str(product.sku or "").startswith(f"{SERVICE_SKU_PREFIX}-")


async def allocate_sku(db: AsyncSession, tenant_id: str, *, prefix: str = "SKU") -> str:
    """Allocate a unique tenant SKU: PREFIX-YYYY-NNNN."""
    year = datetime.utcnow().year
    head = f"{prefix}-{year}-"
    product_count = await schema_compat.count_tenant_rows(db, "products", tenant_id)
    variant_count = await schema_compat.count_tenant_rows(db, "product_variants", tenant_id)
    start = int(product_count or 0) + int(variant_count or 0) + 1
    for n in range(start, start + 10_000):
        candidate = f"{head}{n:04d}"
        if not await sku_in_use(db, tenant_id, candidate):
            return candidate
    raise HTTPException(status_code=500, detail="Unable to allocate SKU")


def serialize_variant(v: m.ProductVariant) -> dict:
    return {
        "id": v.id,
        "product_id": v.product_id,
        "name": v.name,
        "sku": v.sku,
        "barcode": v.barcode,
        "size": v.size,
        "color": v.color,
        "flavor": v.flavor,
        "dosage": getattr(v, "dosage", None),
        "cost_price": money_json(v.cost_price),
        "selling_price": money_json(v.selling_price),
        "stock_qty": money_json(v.stock_qty),
        "is_active": bool(v.is_active),
        "created_at": v.created_at,
    }


def serialize_batch(b: m.ProductBatch) -> dict:
    return {
        "id": b.id,
        "product_id": b.product_id,
        "variant_id": b.variant_id,
        "warehouse_id": b.warehouse_id,
        "batch_number": b.batch_number,
        "manufacturing_date": b.manufacturing_date,
        "expiry_date": b.expiry_date,
        "quantity": money_json(b.quantity),
        "created_at": b.created_at,
        "updated_at": b.updated_at,
    }


async def get_product(db: AsyncSession, tenant_id: str, product_id: str) -> m.Product:
    product = await schema_compat.get_mapped(db, m.Product, product_id)
    if not product or product.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


async def get_variant(db: AsyncSession, tenant_id: str, variant_id: str) -> m.ProductVariant:
    row = await schema_compat.get_mapped(db, m.ProductVariant, variant_id)
    if not row or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Variant not found")
    return row


async def resolve_sale_line(
    db: AsyncSession,
    tenant_id: str,
    item: dict,
    *,
    customer_id: str | None = None,
    sales_channel: str | None = None,
) -> tuple[m.Product, m.ProductVariant | None, float]:
    """Validate product/variant and resolve unit price (variant price wins when set).

    When ``unit_price`` is omitted, list/variant price is used. Wholesale channel
    then applies qty/group price tiers. If ``customer_id`` is set and that
    customer belongs to an active group, the group's discount percent is applied
    (BR-7.1). Explicit ``unit_price`` is treated as an override.
    """
    product = await get_product(db, tenant_id, item["product_id"])
    if not product.is_active:
        raise HTTPException(status_code=400, detail="Product is inactive")
    variant = None
    variant_id = item.get("variant_id")
    if variant_id:
        variant = await get_variant(db, tenant_id, variant_id)
        if variant.product_id != product.id:
            raise HTTPException(status_code=400, detail="Variant does not belong to product")
        if not variant.is_active:
            raise HTTPException(status_code=409, detail="Variant is inactive")
    if item.get("unit_price") is not None:
        unit_price = money_json(item["unit_price"])
    else:
        if variant is not None:
            unit_price = money_json(variant.selling_price or 0)
        else:
            unit_price = money_json(product.selling_price or 0)
        group_id = None
        group_pct = 0.0
        if customer_id:
            from app.customer_groups import apply_discount, customer_group_discount

            group_pct, group = await customer_group_discount(db, tenant_id, customer_id)
            group_id = getattr(group, "id", None) if group else None
        from app.trade import best_tier_price

        is_wholesale = (sales_channel or "").strip().lower() == "wholesale"

        qty = money_json(item.get("quantity") or 0)
        tier = await best_tier_price(
            db,
            tenant_id=tenant_id,
            product_id=product.id,
            quantity=qty,
            customer_group_id=group_id,
            retail=not is_wholesale,
        )
        if tier is not None:
            unit_price = tier
        if group_pct:
            from app.customer_groups import apply_discount

            unit_price = apply_discount(unit_price, group_pct)
    return product, variant, unit_price


async def _live_product_company_id(
    db: AsyncSession, tenant_id: str, product_id: str
) -> str | None:
    """Copy the parent product's company_id when the live table has that column.

    Do not invent a second company via LIMIT 1 — that drops rows on company joins.
    """
    names = await schema_compat.table_column_names(db, "products")
    if "company_id" not in names:
        return None
    rows = await schema_compat.fetch_live_dicts(
        db,
        "products",
        "id = :id AND tenant_id = :tid",
        {"id": product_id, "tid": tenant_id},
    )
    if not rows:
        return None
    cid = rows[0].get("company_id")
    return str(cid) if cid else None


async def list_variants(
    db: AsyncSession,
    tenant_id: str,
    product_id: str | None = None,
    *,
    is_active: bool | None = None,
    q: str | None = None,
    limit: int | None = None,
) -> list[m.ProductVariant]:
    """List variants for one product, or the whole tenant when product_id is omitted.

    Tenant isolation is tenant_id only. Do not INNER JOIN products/companies —
    NULL company_id (legacy rows) and variants of other products must remain.
    """
    extra_parts: list[str] = []
    params: dict = {}
    if product_id:
        await get_product(db, tenant_id, product_id)
        extra_parts.append("product_id = :pid")
        params["pid"] = product_id
    names = await schema_compat.table_column_names(db, "product_variants")
    if is_active is not None and "is_active" in names:
        extra_parts.append("is_active = :ia")
        params["ia"] = bool(is_active)
    q_clean = (q or "").strip()
    if q_clean:
        extra_parts.append(
            "(name ILIKE :q OR sku ILIKE :q OR COALESCE(barcode, '') ILIKE :q)"
        )
        params["q"] = f"%{q_clean}%"
    extra = " AND ".join(extra_parts)
    rows = await schema_compat.list_mapped(
        db,
        m.ProductVariant,
        tenant_id=tenant_id,
        extra=extra,
        extra_params=params,
        order_by="name" if "name" in names else None,
        limit=limit,
    )
    seen: set[str] = set()
    unique: list[m.ProductVariant] = []
    for row in rows:
        if not row.id or row.id in seen:
            continue
        seen.add(row.id)
        unique.append(row)
    return unique


def _clean_attr(value: str | None) -> str | None:
    """Strip blank → None; non-blank garbage → **400** (VariantAttrValue defense)."""
    return optional_honest_narrative(value, label="variant attribute", max_length=80)


async def create_variant(
    db: AsyncSession,
    *,
    tenant_id: str,
    product_id: str,
    name: str,
    sku: str | None = None,
    barcode: str | None = None,
    size: str | None = None,
    color: str | None = None,
    flavor: str | None = None,
    dosage: str | None = None,
    cost_price: float | None = None,
    selling_price: float | None = None,
) -> m.ProductVariant:
    product = await get_product(db, tenant_id, product_id)
    name = require_honest_narrative(name, label="variant name", max_length=120)
    sku_norm = normalize_sku(sku)
    if not sku_norm:
        sku_norm = await allocate_sku(db, tenant_id, prefix="VAR")
    else:
        await assert_sku_available(db, tenant_id, sku_norm)
    sku = sku_norm

    from app import barcodes as barcodes_svc

    barcode_norm = barcodes_svc.normalize_barcode(barcode)
    if barcode_norm:
        await barcodes_svc.assert_barcode_unique(
            db, tenant_id=tenant_id, barcode_value=barcode_norm
        )

    values = {
        "tenant_id": tenant_id,
        "product_id": product.id,
        "name": name,
        "sku": sku,
        "barcode": barcode_norm,
        "size": _clean_attr(size),
        "color": _clean_attr(color),
        "flavor": _clean_attr(flavor),
        "dosage": _clean_attr(dosage),
        "cost_price": money_json(cost_price if cost_price is not None else product.cost_price or 0),
        "selling_price": money_json(
            selling_price if selling_price is not None else product.selling_price or 0
        ),
        "stock_qty": 0,
        "is_active": True,
    }
    var_names = await schema_compat.table_column_names(db, "product_variants")
    if "company_id" in var_names:
        company_id = await _live_product_company_id(db, tenant_id, product.id)
        if company_id:
            values["company_id"] = company_id
    variant = await schema_compat.insert_and_get(
        db,
        m.ProductVariant,
        values,
    )
    if variant is None:
        raise HTTPException(status_code=500, detail="The server could not complete this request.")
    return variant


async def update_variant(
    db: AsyncSession,
    *,
    tenant_id: str,
    product_id: str,
    variant_id: str,
    name: str | None = None,
    sku: str | None = None,
    barcode: str | None = None,
    size: str | None = None,
    color: str | None = None,
    flavor: str | None = None,
    dosage: str | None = None,
    cost_price: float | None = None,
    selling_price: float | None = None,
    is_active: bool | None = None,
    clear_barcode: bool = False,
    clear_size: bool = False,
    clear_color: bool = False,
    clear_flavor: bool = False,
    clear_dosage: bool = False,
) -> m.ProductVariant:
    await get_product(db, tenant_id, product_id)
    variant = await get_variant(db, tenant_id, variant_id)
    if variant.product_id != product_id:
        raise HTTPException(status_code=404, detail="Variant not found")

    fields: dict = {}
    if name is not None:
        fields["name"] = require_honest_narrative(
            name, label="variant name", max_length=120
        )
    if sku is not None:
        sku_norm = normalize_sku(sku)
        if not sku_norm:
            raise HTTPException(status_code=400, detail="Variant sku is required")
        await assert_sku_available(
            db, tenant_id, sku_norm, exclude_variant_id=variant.id
        )
        fields["sku"] = sku_norm
    if clear_barcode:
        fields["barcode"] = None
    elif barcode is not None:
        from app import barcodes as barcodes_svc

        barcode_norm = barcodes_svc.normalize_barcode(barcode)
        if barcode_norm:
            await barcodes_svc.assert_barcode_unique(
                db,
                tenant_id=tenant_id,
                barcode_value=barcode_norm,
                exclude_variant_id=variant.id,
            )
        fields["barcode"] = barcode_norm
    if clear_size:
        fields["size"] = None
    elif size is not None:
        fields["size"] = _clean_attr(size)
    if clear_color:
        fields["color"] = None
    elif color is not None:
        fields["color"] = _clean_attr(color)
    if clear_flavor:
        fields["flavor"] = None
    elif flavor is not None:
        fields["flavor"] = _clean_attr(flavor)
    if clear_dosage:
        fields["dosage"] = None
    elif dosage is not None:
        fields["dosage"] = _clean_attr(dosage)
    if cost_price is not None:
        fields["cost_price"] = money_json(cost_price)
    if selling_price is not None:
        fields["selling_price"] = money_json(selling_price)
    if is_active is not None:
        fields["is_active"] = bool(is_active)
    if not fields:
        return variant
    row = await schema_compat.apply_updates(db, m.ProductVariant, variant.id, fields)
    return row or variant


async def deactivate_variant(
    db: AsyncSession, *, tenant_id: str, product_id: str, variant_id: str
) -> m.ProductVariant:
    return await update_variant(
        db,
        tenant_id=tenant_id,
        product_id=product_id,
        variant_id=variant_id,
        is_active=False,
    )


async def list_batches(
    db: AsyncSession,
    tenant_id: str,
    *,
    product_id: str | None = None,
    include_empty: bool = False,
) -> list[m.ProductBatch]:
    stmt = select(m.ProductBatch).where(m.ProductBatch.tenant_id == tenant_id)
    if product_id:
        stmt = stmt.where(m.ProductBatch.product_id == product_id)
    if not include_empty:
        stmt = stmt.where(m.ProductBatch.quantity > 0)
    stmt = stmt.order_by(
        m.ProductBatch.expiry_date.asc().nulls_last(),
        m.ProductBatch.created_at.asc(),
    )
    return (await db.execute(stmt)).scalars().all()


async def list_expiring_batches(
    db: AsyncSession,
    tenant_id: str,
    *,
    within_days: int = 30,
) -> list[m.ProductBatch]:
    within_days = max(0, min(int(within_days), 3650))
    horizon = datetime.utcnow() + timedelta(days=within_days)
    return (
        await db.execute(
            select(m.ProductBatch)
            .where(
                m.ProductBatch.tenant_id == tenant_id,
                m.ProductBatch.quantity > 0,
                m.ProductBatch.expiry_date.is_not(None),
                m.ProductBatch.expiry_date <= horizon,
            )
            .order_by(m.ProductBatch.expiry_date.asc())
        )
    ).scalars().all()


async def nearest_saleable_expiry_map(
    db: AsyncSession,
    tenant_id: str,
    product_ids: set[str],
    *,
    pharmacy: bool,
) -> dict[str, str]:
    """Earliest unexpired, unheld lot date per product. Pharmacy POS only."""
    if not pharmacy or not product_ids:
        return {}
    now = datetime.utcnow()
    rows = list(
        (
            await db.execute(
                select(m.ProductBatch)
                .where(
                    m.ProductBatch.tenant_id == tenant_id,
                    m.ProductBatch.product_id.in_(list(product_ids)),
                    m.ProductBatch.quantity > 0,
                    m.ProductBatch.expiry_date.is_not(None),
                    m.ProductBatch.expiry_date >= now,
                )
                .order_by(m.ProductBatch.expiry_date.asc())
            )
        ).scalars().all()
    )
    from app import pharmacy as pharmacy_svc

    held = await pharmacy_svc.open_hold_batch_ids(db, tenant_id, [b.id for b in rows])
    out: dict[str, str] = {}
    for batch in rows:
        if batch.product_id in out or batch.id in held:
            continue
        exp = batch.expiry_date
        out[batch.product_id] = exp.date().isoformat() if exp else exp.isoformat()
    return out


def allocate_lot_number(when: datetime | None = None) -> str:
    """Lot id for dated stock when the caller omitted batch_number (1–80, alphanumeric)."""
    stamp = (when or datetime.utcnow()).strftime("%Y%m%d")
    return f"LOT-{stamp}-{uuid.uuid4().hex[:4].upper()}"


async def _find_batch(
    db: AsyncSession,
    *,
    tenant_id: str,
    product_id: str,
    batch_number: str,
    variant_id: str | None,
) -> m.ProductBatch | None:
    stmt = select(m.ProductBatch).where(
        m.ProductBatch.tenant_id == tenant_id,
        m.ProductBatch.product_id == product_id,
        m.ProductBatch.batch_number == batch_number,
    )
    if variant_id:
        stmt = stmt.where(m.ProductBatch.variant_id == variant_id)
    else:
        stmt = stmt.where(m.ProductBatch.variant_id.is_(None))
    return (await db.execute(stmt)).scalar_one_or_none()


async def stock_in_with_batch(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    product_id: str,
    quantity: float,
    unit_id: str | None = None,
    notes: str | None = None,
    warehouse_id: str | None = None,
    variant_id: str | None = None,
    batch_number: str | None = None,
    manufacturing_date: datetime | None = None,
    expiry_date: datetime | None = None,
    movement_type: str = "stock_in",
    reference_type: str | None = None,
    reference_id: str | None = None,
) -> dict:
    from app.uom import to_stock_qty

    entered_qty = money_json(quantity)
    if entered_qty <= 0:
        raise HTTPException(status_code=400, detail="quantity must be positive")
    product = await get_product(db, tenant_id, product_id)
    quantity_base, entered_unit_id, entered_qty = await to_stock_qty(
        db,
        tenant_id=tenant_id,
        quantity=entered_qty,
        from_unit_id=unit_id,
        product=product,
    )
    variant = None
    if variant_id:
        variant = await get_variant(db, tenant_id, variant_id)
        if variant.product_id != product.id:
            raise HTTPException(status_code=400, detail="Variant does not belong to product")

    # OpenAPI BatchNumberValue → 422; service defense-in-depth → 400.
    batch_number = optional_honest_narrative(
        batch_number, label="batch number", max_length=80
    )
    if not batch_number and (expiry_date or manufacturing_date):
        # Expiry lives on ProductBatch, not Product. Dates without a lot were dropped.
        batch_number = allocate_lot_number(expiry_date or manufacturing_date)
    if product.tracks_batches and not (batch_number or "").strip():
        raise HTTPException(status_code=400, detail="batch_number required for batch-tracked products")
    # OpenAPI StockInReferenceTypeValue / StockMovementReferenceIdValue → 422.
    reference_type = optional_honest_narrative(
        reference_type, label="stock-in reference type", max_length=50
    )
    if reference_type is not None:
        reference_type = reference_type.lower()
    reference_id = optional_honest_narrative(
        reference_id, label="stock movement reference id", max_length=36
    )

    batch = None
    if batch_number:
        batch = await _find_batch(
            db,
            tenant_id=tenant_id,
            product_id=product.id,
            batch_number=batch_number,
            variant_id=variant.id if variant else None,
        )
        if not batch:
            batch = m.ProductBatch(
                tenant_id=tenant_id,
                product_id=product.id,
                variant_id=variant.id if variant else None,
                warehouse_id=warehouse_id,
                batch_number=batch_number,
                manufacturing_date=manufacturing_date,
                expiry_date=expiry_date,
                quantity=0,
            )
            db.add(batch)
            await db.flush()
        else:
            if manufacturing_date:
                batch.manufacturing_date = manufacturing_date
            if expiry_date:
                batch.expiry_date = expiry_date
            if warehouse_id:
                batch.warehouse_id = warehouse_id
        batch.quantity = money_json(batch.quantity or 0) + quantity_base
        batch.updated_at = datetime.utcnow()

    notes = optional_honest_narrative(notes, label="stock movement notes")
    note_text = notes
    if entered_unit_id and product.unit_id and entered_unit_id != product.unit_id:
        suffix = f"entered {entered_qty:g} (unit {entered_unit_id[:8]}) → {quantity_base:g} stock"
        note_text = f"{notes}; {suffix}" if notes else suffix

    product = await apply_stock_change(
        db,
        tenant_id=tenant_id,
        product_id=product.id,
        quantity_delta=quantity_base,
        movement_type=movement_type,
        user_id=user_id,
        notes=note_text,
        warehouse_id=warehouse_id,
        variant_id=variant.id if variant else None,
        batch_id=batch.id if batch else None,
        reference_type=reference_type,
        reference_id=reference_id,
    )
    if variant:
        variant.stock_qty = money_json(variant.stock_qty or 0) + quantity_base

    return {
        "product_id": product.id,
        "stock_qty": money_json(product.stock_qty),
        "quantity_entered": money_json(entered_qty),
        "quantity_base": money_json(quantity_base),
        "unit_id": entered_unit_id,
        "stock_unit_id": product.unit_id,
        "cost_price": money_json(product.cost_price),
        "variant": serialize_variant(variant) if variant else None,
        "batch": serialize_batch(batch) if batch else None,
    }


async def stock_out_with_batch(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    product_id: str,
    quantity: float,
    unit_id: str | None = None,
    notes: str | None = None,
    warehouse_id: str | None = None,
    variant_id: str | None = None,
    batch_id: str | None = None,
    reference_type: str | None = None,
    reference_id: str | None = None,
) -> dict:
    from app.uom import to_stock_qty

    entered_qty = money_json(quantity)
    if entered_qty <= 0:
        raise HTTPException(status_code=400, detail="quantity must be positive")
    product = await get_product(db, tenant_id, product_id)
    quantity, entered_unit_id, entered_qty = await to_stock_qty(
        db,
        tenant_id=tenant_id,
        quantity=entered_qty,
        from_unit_id=unit_id,
        product=product,
    )
    variant = None
    if variant_id:
        variant = await get_variant(db, tenant_id, variant_id)
        if variant.product_id != product.id:
            raise HTTPException(status_code=400, detail="Variant does not belong to product")
        if money_json(variant.stock_qty or 0) + 1e-9 < quantity:
            raise HTTPException(status_code=409, detail="Insufficient variant stock")

    remaining = quantity
    consumed: list[dict] = []
    now = datetime.utcnow()
    tenant = (
        await db.execute(select(m.Tenant).where(m.Tenant.id == tenant_id))
    ).scalar_one_or_none()
    from app.packages import canonicalize_industry
    from app import pharmacy as pharmacy_svc

    hard_expiry = canonicalize_industry(getattr(tenant, "industry", None) if tenant else None) in {"pharmacy", "fmcg"}

    def _blocked(batch: m.ProductBatch, held: set[str]) -> str | None:
        if batch.id in held:
            return "BATCH_ON_HOLD"
        exp = batch.expiry_date
        if exp:
            exp_day = exp.date() if hasattr(exp, "date") else exp
            if exp_day < now.date():
                return "BATCH_EXPIRED"
        return None

    if batch_id:
        batch = (
            await db.execute(
                select(m.ProductBatch)
                .where(
                    m.ProductBatch.id == batch_id,
                    m.ProductBatch.tenant_id == tenant_id,
                    m.ProductBatch.product_id == product.id,
                )
                .with_for_update(of=m.ProductBatch)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        held = await pharmacy_svc.open_hold_batch_ids(db, tenant_id, [batch.id])
        blocked = _blocked(batch, held)
        if blocked:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": blocked,
                    "message": (
                        "Lot is quarantined or recalled"
                        if blocked == "BATCH_ON_HOLD"
                        else "Lot has expired and cannot be sold"
                    ),
                    "batch_id": batch.id,
                },
            )
        avail = money_json(batch.quantity or 0)
        if avail + 1e-9 < quantity:
            raise HTTPException(status_code=409, detail="Insufficient batch quantity")
        batch.quantity = money_json(round(avail - quantity, 6))
        batch.updated_at = datetime.utcnow()
        consumed.append({"batch_id": batch.id, "quantity": money_json(quantity)})
        remaining = 0
        primary_batch_id = batch.id
    else:
        # FEFO across open batches (optionally scoped to variant)
        stmt = (
            select(m.ProductBatch)
            .where(
                m.ProductBatch.tenant_id == tenant_id,
                m.ProductBatch.product_id == product.id,
                m.ProductBatch.quantity > 0,
            )
            .order_by(
                m.ProductBatch.expiry_date.asc().nulls_last(),
                m.ProductBatch.created_at.asc(),
            )
            .with_for_update(of=m.ProductBatch)
            .execution_options(populate_existing=True)
        )
        if variant:
            stmt = stmt.where(m.ProductBatch.variant_id == variant.id)
        if warehouse_id:
            strict = bool(tenant and getattr(tenant, "fefo_strict_warehouse", False))
            if strict:
                stmt = stmt.where(m.ProductBatch.warehouse_id == warehouse_id)
            else:
                stmt = stmt.where(
                    (m.ProductBatch.warehouse_id == warehouse_id)
                    | (m.ProductBatch.warehouse_id.is_(None))
                )
        batches = list((await db.execute(stmt)).scalars().all())
        held = await pharmacy_svc.open_hold_batch_ids(db, tenant_id, [b.id for b in batches])
        saleable = [b for b in batches if not _blocked(b, held)]
        primary_batch_id = None
        if saleable:
            for batch in saleable:
                if remaining <= 1e-9:
                    break
                take = min(money_json(batch.quantity or 0), remaining)
                if take <= 0:
                    continue
                batch.quantity = money_json(batch.quantity or 0) - take
                batch.updated_at = datetime.utcnow()
                consumed.append({"batch_id": batch.id, "quantity": money_json(take)})
                if primary_batch_id is None:
                    primary_batch_id = batch.id
                remaining = money_json(round(remaining - take, 6))
            if remaining > 1e-9 and (product.tracks_batches or consumed):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "INSUFFICIENT_BATCH_STOCK",
                        "message": "Not enough batch quantity (FEFO)",
                        "shortfall": money_json(remaining),
                    },
                )
        elif batches and not saleable and (product.tracks_batches or hard_expiry or consumed):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "NO_SALEABLE_BATCH",
                    "message": "Lots exist but all are expired, quarantined, or recalled",
                },
            )

    notes = optional_honest_narrative(notes, label="stock movement notes")
    # OpenAPI StockMovementReferenceIdValue → 422; stock-out type is Literal at schema.
    reference_id = optional_honest_narrative(
        reference_id, label="stock movement reference id", max_length=36
    )
    note_text = notes
    if entered_unit_id and product.unit_id and entered_unit_id != product.unit_id:
        suffix = f"entered {entered_qty:g} (unit {entered_unit_id[:8]}) → {quantity:g} stock"
        note_text = f"{notes}; {suffix}" if notes else suffix

    product = await apply_stock_change(
        db,
        tenant_id=tenant_id,
        product_id=product.id,
        quantity_delta=-quantity,
        movement_type="stock_out",
        user_id=user_id,
        notes=note_text,
        warehouse_id=warehouse_id,
        variant_id=variant.id if variant else None,
        batch_id=primary_batch_id,
        reference_type=reference_type,
        reference_id=reference_id,
    )
    if variant:
        variant.stock_qty = max(money_json(variant.stock_qty or 0) - quantity, 0)

    return {
        "product_id": product.id,
        "stock_qty": money_json(product.stock_qty),
        "quantity_entered": money_json(entered_qty),
        "quantity_base": money_json(quantity),
        "unit_id": entered_unit_id,
        "stock_unit_id": product.unit_id,
        "variant": serialize_variant(variant) if variant else None,
        "batches_consumed": consumed,
        "warehouse_id": warehouse_id,
        "reference_type": reference_type,
        "reference_id": reference_id,
    }
