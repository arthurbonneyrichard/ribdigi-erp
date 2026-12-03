"""Product catalog: categories (parent), brands, units of measure, product image helpers."""

from __future__ import annotations

import re
import time

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import schema_compat
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative

DEFAULT_UNITS = (
    ("PCS", "Pieces"),
    ("KG", "Kilogram"),
    ("G", "Gram"),
    ("L", "Litre"),
    ("BOX", "Box"),
)

DEFAULT_CATEGORIES = (
    ("GEN", "General", None),
    ("BEV", "Beverages", None),
    ("FOOD", "Food", None),
)

_CAT_CODE_RE = re.compile(r"^CAT-(\d+)$", re.IGNORECASE)
_BRD_CODE_RE = re.compile(r"^BRD-(\d+)$", re.IGNORECASE)
_UNT_CODE_RE = re.compile(r"^UNT-(\d+)$", re.IGNORECASE)


def serialize_category(row: m.ProductCategory) -> dict:
    return {
        "id": row.id,
        "parent_id": row.parent_id,
        "code": row.code,
        "name": row.name,
        "tax_rate_id": getattr(row, "tax_rate_id", None),
        "is_active": bool(row.is_active),
        "prep_station": getattr(row, "prep_station", None),
        "created_at": row.created_at,
    }


def serialize_categories_tree(rows: list[m.ProductCategory]) -> list[dict]:
    """Serialize categories in tree order with depth + path (BR-5.1)."""
    items = [serialize_category(r) for r in rows]
    children: dict[str | None, list[dict]] = {}
    for item in items:
        children.setdefault(item.get("parent_id"), []).append(item)
    for bucket in children.values():
        bucket.sort(key=lambda x: ((x.get("name") or "").lower(), x.get("code") or ""))

    ordered: list[dict] = []

    def walk(parent_id: str | None, depth: int, ancestors: list[str]) -> None:
        for item in children.get(parent_id, []):
            path_names = ancestors + [item["name"]]
            item["depth"] = depth
            item["path"] = " › ".join(path_names)
            ordered.append(item)
            walk(item["id"], depth + 1, path_names)

    walk(None, 0, [])
    # Orphans whose parent is missing (inactive/deleted FK) still appear
    seen = {i["id"] for i in ordered}
    for item in items:
        if item["id"] in seen:
            continue
        item["depth"] = 0
        item["path"] = item["name"]
        ordered.append(item)
    return ordered


async def _assert_category_parent_ok(
    db: AsyncSession,
    *,
    tenant_id: str,
    category_id: str,
    parent_id: str,
) -> None:
    """Reject self-parent and cycles (parent is self or a descendant)."""
    if parent_id == category_id:
        raise HTTPException(status_code=400, detail="Category cannot be its own parent")
    parent = await db.get(m.ProductCategory, parent_id)
    if not parent or parent.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Parent category not found")
    seen: set[str] = set()
    current_id: str | None = parent_id
    while current_id:
        if current_id == category_id:
            raise HTTPException(
                status_code=400,
                detail="Category parent would create a cycle",
            )
        if current_id in seen:
            break
        seen.add(current_id)
        node = await db.get(m.ProductCategory, current_id)
        if not node or node.tenant_id != tenant_id:
            break
        current_id = node.parent_id


def serialize_brand(row: m.Brand) -> dict:
    logo = getattr(row, "logo_url", None)
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "description": row.description,
        "logo_url": logo,
        "has_logo": bool(logo),
        "is_active": bool(row.is_active),
        "created_at": row.created_at,
    }


async def get_brand(db: AsyncSession, tenant_id: str, brand_id: str) -> m.Brand:
    row = await db.get(m.Brand, brand_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Brand not found")
    return row


def serialize_unit(row: m.UnitOfMeasure, *, base: m.UnitOfMeasure | None = None) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "base_unit_id": getattr(row, "base_unit_id", None),
        "conversion_ratio": money_json(getattr(row, "conversion_ratio", None), default=1.0),
        "base_unit_code": base.code if base else None,
        "is_active": bool(row.is_active),
        "created_at": row.created_at,
    }


# Near-reorder band: yellow while qty is above reorder but ≤ this factor × reorder (BR-5.5).
STOCK_STATUS_YELLOW_FACTOR = 1.5


def compute_stock_status(
    stock_qty: float,
    reorder_level: float,
    minimum_stock: float | None = None,
) -> dict:
    """Traffic-light stock status for product list (BR-5.5).

    - out: on-hand ≤ 0 (never called low stock)
    - red: floor > 0 and 0 < on-hand ≤ floor (floor = max(minimum_stock, reorder_level))
    - yellow: floor > 0 and floor < on-hand ≤ floor × 1.5
    - green: otherwise
    """
    qty = money_json(stock_qty or 0)
    reorder = money_json(reorder_level or 0)
    floor = low_stock_floor(minimum_stock, reorder)
    if qty <= 0:
        return {"status": "out", "label": "out_of_stock"}
    if floor > 0 and qty <= floor:
        return {"status": "red", "label": "low"}
    if floor > 0 and qty <= floor * STOCK_STATUS_YELLOW_FACTOR:
        return {"status": "yellow", "label": "near_reorder"}
    return {"status": "green", "label": "ok"}


def low_stock_floor(minimum_stock: float | None = None, reorder_level: float | None = None) -> float:
    """Policy floor: max(minimum_stock, reorder_level). Missing values treat as 0."""
    return max(money_json(minimum_stock or 0), money_json(reorder_level or 0))


def qty_is_out_of_stock(qty: float) -> bool:
    return money_json(qty or 0) <= 0


def qty_is_low_stock(
    qty: float,
    *,
    minimum_stock: float | None = None,
    reorder_level: float | None = None,
) -> bool:
    """True when 0 < on-hand ≤ policy floor. Qty ≤ 0 is out of stock, not low."""
    on_hand = money_json(qty or 0)
    if on_hand <= 0:
        return False
    floor = low_stock_floor(minimum_stock, reorder_level)
    return floor > 0 and on_hand <= floor


def location_policy_floor(
    *,
    product_minimum_stock: float | None = None,
    product_reorder_level: float | None = None,
    location_minimum_stock: float | None = None,
    location_reorder_level: float | None = None,
) -> float:
    """Location max(minimum_stock, reorder_level) when set; otherwise the product floor."""
    loc = low_stock_floor(location_minimum_stock, location_reorder_level)
    if loc > 0:
        return loc
    return low_stock_floor(product_minimum_stock, product_reorder_level)


def serialize_location_stock(
    *,
    product: m.Product,
    warehouse: m.Warehouse,
    stock: m.WarehouseStock | None,
) -> dict:
    """On-hand + low/OOS flags for one product at one warehouse.

    Missing ``warehouse_stocks`` is quantity 0. Low stock uses the location
    floor when that location has a threshold; otherwise the product floor.
    Qty ≤ 0 is out of stock, never low.
    """
    qty = money_json(stock.quantity if stock is not None else 0)
    loc_min = money_json(getattr(stock, "minimum_stock", 0) if stock is not None else 0)
    loc_reorder = money_json(getattr(stock, "reorder_level", 0) if stock is not None else 0)
    reorder_qty = money_json(getattr(stock, "reorder_qty", 0) if stock is not None else 0)
    prod_min = money_json(getattr(product, "minimum_stock", 0) or 0)
    prod_reorder = money_json(getattr(product, "reorder_level", 0) or 0)
    floor = location_policy_floor(
        product_minimum_stock=prod_min,
        product_reorder_level=prod_reorder,
        location_minimum_stock=loc_min,
        location_reorder_level=loc_reorder,
    )
    flags = pos_stock_flags(qty, minimum_stock=floor, reorder_level=floor)
    low = flags["is_low_stock"]
    return {
        "product_id": product.id,
        "name": product.name,
        "sku": product.sku,
        "category": getattr(product, "category", None) or None,
        "quantity": qty,
        "reorder_level": loc_reorder,
        "minimum_stock": loc_min,
        "product_reorder_level": prod_reorder,
        "product_minimum_stock": prod_min,
        "low_stock_floor": floor,
        "reorder_qty": reorder_qty,
        "is_out_of_stock": flags["is_out_of_stock"],
        "is_low_stock": low,
        "below_reorder": low,
        "stock_status": flags["stock_status"],
        "stock_status_label": flags["stock_status_label"],
        "suggested_order_qty": (
            money_json(max(reorder_qty, money_json(round(floor - qty, 3))))
            if low
            else reorder_qty
        ),
        "warehouse_id": warehouse.id,
        "warehouse_code": warehouse.code,
        "warehouse_name": warehouse.name,
        "store_id": warehouse.store_id,
        "consolidated_stock": money_json(getattr(product, "stock_qty", 0) or 0),
        "scope": "warehouse",
    }


def pos_stock_flags(
    qty: float,
    *,
    minimum_stock: float | None = None,
    reorder_level: float | None = None,
) -> dict:
    status = compute_stock_status(qty, reorder_level or 0, minimum_stock)
    return {
        "is_out_of_stock": qty_is_out_of_stock(qty),
        "is_low_stock": qty_is_low_stock(
            qty, minimum_stock=minimum_stock, reorder_level=reorder_level
        ),
        "stock_status": status["status"],
        "stock_status_label": status["label"],
    }


def serialize_product(row: m.Product) -> dict:
    def _opt_float(value) -> float | None:
        return None if value is None else money_json(value)

    stock_qty = money_json(row.stock_qty)
    reorder_level = money_json(row.reorder_level)
    minimum_stock = money_json(getattr(row, "minimum_stock", 0) or 0)
    status = compute_stock_status(stock_qty, reorder_level, minimum_stock)
    return {
        "id": row.id,
        "name": row.name,
        "sku": row.sku,
        "barcode": row.barcode,
        "description": getattr(row, "description", None),
        "category": row.category,
        "category_id": row.category_id,
        "brand_id": row.brand_id,
        "unit_id": row.unit_id,
        "image_url": row.image_url,
        "has_image": bool(row.image_url),
        "cost_price": money_json(row.cost_price),
        "selling_price": money_json(row.selling_price),
        "weight": _opt_float(getattr(row, "weight", None)),
        "length": _opt_float(getattr(row, "length", None)),
        "width": _opt_float(getattr(row, "width", None)),
        "height": _opt_float(getattr(row, "height", None)),
        "stock_qty": stock_qty,
        "reorder_level": reorder_level,
        "minimum_stock": minimum_stock,
        "low_stock_floor": low_stock_floor(minimum_stock, reorder_level),
        "stock_status": status["status"],
        "stock_status_label": status["label"],
        "tax_rate_id": row.tax_rate_id,
        "tax_exempt": bool(row.tax_exempt),
        "tax_supply_class": getattr(row, "tax_supply_class", None)
        or ("exempt" if row.tax_exempt else "standard"),
        "tracks_batches": bool(row.tracks_batches),
        "tracks_serials": bool(getattr(row, "tracks_serials", False)),
        "dosage_instructions": getattr(row, "dosage_instructions", None),
        "rx_only": bool(getattr(row, "rx_only", False)),
        "min_order_qty": money_json(getattr(row, "min_order_qty", 0) or 0),
        "is_active": bool(row.is_active),
        "prep_station": getattr(row, "prep_station", None),
        "created_by": getattr(row, "created_by", None),
        "unit_name": None,
        "unit_code": None,
        "brand": None,
        "created_by_name": None,
        "created_by_email": None,
    }


async def serialize_products_list(
    db: AsyncSession, tenant_id: str, rows: list[m.Product]
) -> list[dict]:
    payloads = [serialize_product(p) for p in rows]
    if not payloads:
        return payloads
    unit_ids = {p.unit_id for p in rows if p.unit_id}
    brand_ids = {p.brand_id for p in rows if p.brand_id}
    user_ids = {getattr(p, "created_by", None) for p in rows if getattr(p, "created_by", None)}
    units: dict[str, m.UnitOfMeasure] = {}
    brands: dict[str, m.Brand] = {}
    users: dict[str, m.User] = {}
    if unit_ids:
        for u in (
            await db.execute(select(m.UnitOfMeasure).where(m.UnitOfMeasure.id.in_(unit_ids)))
        ).scalars():
            units[u.id] = u
    if brand_ids:
        for b in (await db.execute(select(m.Brand).where(m.Brand.id.in_(brand_ids)))).scalars():
            brands[b.id] = b
    if user_ids:
        for u in (await db.execute(select(m.User).where(m.User.id.in_(user_ids)))).scalars():
            users[u.id] = u
    for p, payload in zip(rows, payloads):
        unit = units.get(p.unit_id) if p.unit_id else None
        brand = brands.get(p.brand_id) if p.brand_id else None
        creator = users.get(getattr(p, "created_by", None) or "")
        payload["unit_name"] = unit.name if unit else None
        payload["unit_code"] = unit.code if unit else None
        payload["brand"] = brand.name if brand else None
        payload["created_by_name"] = creator.full_name if creator else None
        payload["created_by_email"] = creator.email if creator else None
    return payloads


_ENSURED_AT: dict[str, float] = {}
_ENSURE_TTL_S = 120.0

async def ensure_default_catalog(db: AsyncSession, tenant_id: str) -> None:
    now = time.monotonic()
    if now - _ENSURED_AT.get(tenant_id, 0.0) < _ENSURE_TTL_S:
        return
    try:
        # A savepoint: two first requests from a new company can both find nothing and both add
        # the defaults. The loser keeps going with the rows the winner saved.
        async with db.begin_nested():
            await _add_missing_defaults(db, tenant_id)
    except IntegrityError:
        pass
    _ENSURED_AT[tenant_id] = now


async def _add_missing_defaults(db: AsyncSession, tenant_id: str) -> None:
    unit_codes = await schema_compat.existing_codes(db, "units_of_measure", tenant_id)
    if not unit_codes:
        for code, name in DEFAULT_UNITS:
            await schema_compat.insert_matching_row(
                db,
                "units_of_measure",
                {
                    "tenant_id": tenant_id,
                    "code": code,
                    "name": name,
                    "is_active": True,
                    "conversion_ratio": 1,
                    "conversion_factor": 1,
                    "company_id": None,
                },
            )
    cat_codes = await schema_compat.existing_codes(db, "product_categories", tenant_id)
    if not cat_codes:
        for code, name, _parent in DEFAULT_CATEGORIES:
            await schema_compat.insert_matching_row(
                db,
                "product_categories",
                {
                    "tenant_id": tenant_id,
                    "code": code,
                    "name": name,
                    "parent_id": None,
                    "is_active": True,
                    "company_id": None,
                },
            )
    await db.flush()


async def list_categories(
    db: AsyncSession, tenant_id: str, *, is_active: bool | None = None
) -> list[m.ProductCategory]:
    extra = ""
    params: dict = {}
    if is_active is not None:
        extra = "is_active = :ia"
        params["ia"] = bool(is_active)
    return await schema_compat.list_mapped(
        db, m.ProductCategory, tenant_id=tenant_id, extra=extra, extra_params=params, order_by="name"
    )


async def _validate_category_tax_rate(
    db: AsyncSession, *, tenant_id: str, tax_rate_id: str | None
) -> str | None:
    if tax_rate_id is None:
        return None
    rate = await db.get(m.TaxRate, tax_rate_id)
    if rate is None or rate.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Tax rate not found")
    if not rate.is_active:
        raise HTTPException(status_code=400, detail="Tax rate is inactive")
    return rate.id


async def _allocate_prefixed_code(
    db: AsyncSession,
    tenant_id: str,
    *,
    table: str,
    prefix: str,
    pattern: re.Pattern[str],
) -> str:
    """Allocate PREFIX-NNNN under a tenant row lock. Existing codes are left unchanged."""
    await db.execute(select(m.Tenant).where(m.Tenant.id == tenant_id).with_for_update())
    taken = {
        str(c).strip().upper()
        for c in await schema_compat.existing_codes(db, table, tenant_id)
    }
    seq = 0
    for existing in taken:
        match = pattern.match(existing)
        if match:
            seq = max(seq, int(match.group(1)))
    n = seq + 1
    for _ in range(10_000):
        candidate = f"{prefix}-{n:04d}"
        if candidate not in taken:
            return candidate
        n += 1
    raise HTTPException(status_code=500, detail="The server could not complete this request.")


async def allocate_category_code(db: AsyncSession, tenant_id: str) -> str:
    """Allocate CAT-NNNN under a tenant row lock (same idea as POS numbers).

    Existing codes (GEN/BEV/FOOD and any client-supplied values) are left unchanged.
    """
    return await _allocate_prefixed_code(
        db, tenant_id, table="product_categories", prefix="CAT", pattern=_CAT_CODE_RE
    )


async def allocate_brand_code(db: AsyncSession, tenant_id: str) -> str:
    """Allocate BRD-NNNN under a tenant row lock. Existing codes are preserved."""
    return await _allocate_prefixed_code(
        db, tenant_id, table="brands", prefix="BRD", pattern=_BRD_CODE_RE
    )


async def allocate_unit_code(db: AsyncSession, tenant_id: str) -> str:
    """Allocate UNT-NNNN under a tenant row lock. Existing codes are preserved."""
    return await _allocate_prefixed_code(
        db, tenant_id, table="units_of_measure", prefix="UNT", pattern=_UNT_CODE_RE
    )


async def create_category(
    db: AsyncSession,
    *,
    tenant_id: str,
    code: str | None = None,
    name: str,
    parent_id: str | None = None,
    tax_rate_id: str | None = None,
    prep_station: str | None = None,
) -> m.ProductCategory:
    name = require_honest_narrative(name, label="category name", max_length=120)
    supplied = (code or "").strip()
    if supplied:
        # OpenAPI CategoryCodeValue → 422; service defense-in-depth → 400.
        code = require_honest_narrative(supplied, label="category code", max_length=40).upper()
    else:
        code = await allocate_category_code(db, tenant_id)
    if parent_id:
        parent = await schema_compat.get_mapped(db, m.ProductCategory, parent_id)
        if not parent or parent.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Parent category not found")
    tax_rate_id = await _validate_category_tax_rate(db, tenant_id=tenant_id, tax_rate_id=tax_rate_id)
    if prep_station is not None:
        from app.printers import normalize_prep_station

        prep_station = normalize_prep_station(prep_station)
    taken = {
        str(c).strip().upper()
        for c in await schema_compat.existing_codes(db, "product_categories", tenant_id)
    }
    if code in taken:
        raise HTTPException(status_code=409, detail="Category code exists")
    row = await schema_compat.insert_and_get(
        db,
        m.ProductCategory,
        {
            "tenant_id": tenant_id,
            "code": code,
            "name": name,
            "parent_id": parent_id,
            "tax_rate_id": tax_rate_id,
            "prep_station": prep_station,
            "is_active": True,
        },
    )
    if row is None:
        raise HTTPException(status_code=500, detail="The server could not complete this request.")
    return row


async def update_category(
    db: AsyncSession,
    *,
    tenant_id: str,
    category_id: str,
    code: str | None = None,
    name: str | None = None,
    parent_id: str | None = None,
    tax_rate_id: str | None = None,
    is_active: bool | None = None,
    clear_parent: bool = False,
    clear_tax_rate: bool = False,
    prep_station: str | None = None,
    clear_prep_station: bool = False,
) -> m.ProductCategory:
    row = await db.get(m.ProductCategory, category_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Category not found")
    if code is not None:
        # OpenAPI CategoryCodeValue → 422; service defense-in-depth → 400.
        code = require_honest_narrative(
            (code or "").strip().upper(), label="category code", max_length=40
        )
        dup = (
            await db.execute(
                select(m.ProductCategory).where(
                    m.ProductCategory.tenant_id == tenant_id,
                    m.ProductCategory.code == code,
                    m.ProductCategory.id != row.id,
                )
            )
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail="Category code exists")
        row.code = code
    if name is not None:
        row.name = require_honest_narrative(name, label="category name", max_length=120)
    if clear_parent:
        row.parent_id = None
    elif parent_id is not None:
        await _assert_category_parent_ok(
            db, tenant_id=tenant_id, category_id=row.id, parent_id=parent_id
        )
        row.parent_id = parent_id
    if clear_tax_rate:
        row.tax_rate_id = None
    elif tax_rate_id is not None:
        row.tax_rate_id = await _validate_category_tax_rate(
            db, tenant_id=tenant_id, tax_rate_id=tax_rate_id
        )
    if is_active is not None:
        row.is_active = bool(is_active)
    if clear_prep_station:
        row.prep_station = None
    elif prep_station is not None:
        from app.printers import normalize_prep_station

        row.prep_station = normalize_prep_station(prep_station)
    await db.flush()
    return row


async def deactivate_category(
    db: AsyncSession, *, tenant_id: str, category_id: str
) -> m.ProductCategory:
    return await update_category(
        db, tenant_id=tenant_id, category_id=category_id, is_active=False
    )


async def list_brands(
    db: AsyncSession, tenant_id: str, *, is_active: bool | None = None
) -> list[m.Brand]:
    extra = ""
    params: dict = {}
    if is_active is not None:
        extra = "is_active = :ia"
        params["ia"] = bool(is_active)
    return await schema_compat.list_mapped(
        db, m.Brand, tenant_id=tenant_id, extra=extra, extra_params=params, order_by="name"
    )


async def create_brand(
    db: AsyncSession,
    *,
    tenant_id: str,
    code: str | None = None,
    name: str,
    description: str | None = None,
) -> m.Brand:
    name = require_honest_narrative(name, label="brand name", max_length=120)
    supplied = (code or "").strip()
    if supplied:
        # OpenAPI BrandCodeValue → 422; service defense-in-depth → 400.
        code = require_honest_narrative(supplied, label="brand code", max_length=40).upper()
    else:
        code = await allocate_brand_code(db, tenant_id)
    if code in await schema_compat.existing_codes(db, "brands", tenant_id):
        raise HTTPException(status_code=409, detail="Brand code exists")
    row = await schema_compat.insert_and_get(
        db,
        m.Brand,
        {
            "tenant_id": tenant_id,
            "code": code,
            "name": name,
            "description": optional_honest_narrative(description, label="brand description"),
            "is_active": True,
        },
    )
    if row is None:
        raise HTTPException(status_code=500, detail="The server could not complete this request.")
    return row


async def update_brand(
    db: AsyncSession,
    *,
    tenant_id: str,
    brand_id: str,
    code: str | None = None,
    name: str | None = None,
    description: str | None = None,
    is_active: bool | None = None,
    clear_description: bool = False,
) -> m.Brand:
    row = await db.get(m.Brand, brand_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Brand not found")
    if code is not None:
        # OpenAPI BrandCodeValue → 422; service defense-in-depth → 400.
        code = require_honest_narrative(
            (code or "").strip().upper(), label="brand code", max_length=40
        )
        dup = (
            await db.execute(
                select(m.Brand).where(
                    m.Brand.tenant_id == tenant_id,
                    m.Brand.code == code,
                    m.Brand.id != row.id,
                )
            )
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail="Brand code exists")
        row.code = code
    if name is not None:
        row.name = require_honest_narrative(name, label="brand name", max_length=120)
    if clear_description:
        row.description = None
    elif description is not None:
        row.description = optional_honest_narrative(
            description, label="brand description"
        )
    if is_active is not None:
        row.is_active = bool(is_active)
    await db.flush()
    return row


async def deactivate_brand(db: AsyncSession, *, tenant_id: str, brand_id: str) -> m.Brand:
    return await update_brand(db, tenant_id=tenant_id, brand_id=brand_id, is_active=False)


async def list_units(
    db: AsyncSession, tenant_id: str, *, is_active: bool | None = None
) -> list[m.UnitOfMeasure]:
    extra = ""
    params: dict = {}
    if is_active is not None:
        extra = "is_active = :ia"
        params["ia"] = bool(is_active)
    return await schema_compat.list_mapped(
        db, m.UnitOfMeasure, tenant_id=tenant_id, extra=extra, extra_params=params, order_by="code"
    )


async def serialize_units(db: AsyncSession, tenant_id: str, rows: list[m.UnitOfMeasure]) -> list[dict]:
    base_ids = {r.base_unit_id for r in rows if r.base_unit_id}
    bases: dict[str, m.UnitOfMeasure] = {}
    if base_ids:
        bases = {}
        for bid in base_ids:
            unit = await schema_compat.get_mapped(db, m.UnitOfMeasure, bid)
            if unit and unit.tenant_id == tenant_id:
                bases[unit.id] = unit
    return [serialize_unit(r, base=bases.get(r.base_unit_id)) for r in rows]


async def create_unit(
    db: AsyncSession,
    *,
    tenant_id: str,
    code: str | None = None,
    name: str,
    base_unit_id: str | None = None,
    conversion_ratio: float | None = None,
) -> m.UnitOfMeasure:
    from app.uom import validate_unit_base

    name = require_honest_narrative(name, label="unit name", max_length=80)
    supplied = (code or "").strip()
    if supplied:
        # OpenAPI UnitCodeValue → 422; service defense-in-depth → 400.
        code = require_honest_narrative(supplied, label="unit code", max_length=20).upper()
    else:
        code = await allocate_unit_code(db, tenant_id)
    if code in await schema_compat.existing_codes(db, "units_of_measure", tenant_id):
        raise HTTPException(status_code=409, detail="Unit code exists")
    base_id, ratio = await validate_unit_base(
        db,
        tenant_id=tenant_id,
        unit_id=None,
        base_unit_id=base_unit_id,
        conversion_ratio=conversion_ratio,
    )
    row = await schema_compat.insert_and_get(
        db,
        m.UnitOfMeasure,
        {
            "tenant_id": tenant_id,
            "code": code,
            "name": name,
            "base_unit_id": base_id,
            "conversion_ratio": ratio,
            "conversion_factor": ratio,
            "is_active": True,
        },
    )
    if row is None:
        raise HTTPException(status_code=500, detail="The server could not complete this request.")
    return row


async def update_unit(
    db: AsyncSession,
    *,
    tenant_id: str,
    unit_id: str,
    code: str | None = None,
    name: str | None = None,
    is_active: bool | None = None,
    base_unit_id: str | None = None,
    conversion_ratio: float | None = None,
    clear_base: bool = False,
) -> m.UnitOfMeasure:
    from app.uom import validate_unit_base

    row = await db.get(m.UnitOfMeasure, unit_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Unit not found")
    if code is not None:
        # OpenAPI UnitCodeValue → 422; service defense-in-depth → 400.
        code = require_honest_narrative(
            (code or "").strip().upper(), label="unit code", max_length=20
        )
        dup = (
            await db.execute(
                select(m.UnitOfMeasure).where(
                    m.UnitOfMeasure.tenant_id == tenant_id,
                    m.UnitOfMeasure.code == code,
                    m.UnitOfMeasure.id != row.id,
                )
            )
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail="Unit code exists")
        row.code = code
    if name is not None:
        row.name = require_honest_narrative(name, label="unit name", max_length=80)
    if is_active is not None:
        row.is_active = bool(is_active)
    if clear_base:
        row.base_unit_id = None
        row.conversion_ratio = 1
    elif base_unit_id is not None or conversion_ratio is not None:
        # Reject setting this unit as base of something that already uses it as base while becoming non-root? depth-1 only.
        if base_unit_id is None and conversion_ratio is not None and not row.base_unit_id:
            row.conversion_ratio = 1
        else:
            target_base = base_unit_id if base_unit_id is not None else row.base_unit_id
            target_ratio = (
                conversion_ratio
                if conversion_ratio is not None
                else money_json(row.conversion_ratio or 1)
            )
            base_id, ratio = await validate_unit_base(
                db,
                tenant_id=tenant_id,
                unit_id=row.id,
                base_unit_id=target_base,
                conversion_ratio=target_ratio,
            )
            # Prevent cycles: no unit that already has children should become a non-root via pointing elsewhere
            # while being someone's base — if this unit is used as a base by others, it must stay root.
            child = (
                await db.execute(
                    select(m.UnitOfMeasure.id).where(
                        m.UnitOfMeasure.tenant_id == tenant_id,
                        m.UnitOfMeasure.base_unit_id == row.id,
                    ).limit(1)
                )
            ).scalar_one_or_none()
            if child and base_id:
                raise HTTPException(
                    status_code=400,
                    detail="Unit is already a base for other units; clear dependents first",
                )
            row.base_unit_id = base_id
            row.conversion_ratio = ratio
    await db.flush()
    return row


async def deactivate_unit(
    db: AsyncSession, *, tenant_id: str, unit_id: str
) -> m.UnitOfMeasure:
    return await update_unit(db, tenant_id=tenant_id, unit_id=unit_id, is_active=False)


async def resolve_product_refs(
    db: AsyncSession,
    tenant_id: str,
    *,
    category_id: str | None,
    brand_id: str | None,
    unit_id: str | None,
    category_name: str | None = None,
) -> tuple[str | None, str | None, str | None, str]:
    """Validate FKs and return (category_id, brand_id, unit_id, category_label)."""
    # OpenAPI ProductCategoryLabelValue → 422; service defense-in-depth → 400.
    # omit/`null`/blank → "General"; non-blank garbage still rejected.
    label = (
        optional_honest_narrative(
            category_name, label="product category label", max_length=100
        )
        or "General"
    )
    resolved_category_id = category_id
    if category_id:
        cat = await db.get(m.ProductCategory, category_id)
        if not cat or cat.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Category not found")
        if not bool(cat.is_active):
            raise HTTPException(status_code=400, detail="Category is inactive")
        label = cat.name
        resolved_category_id = cat.id
    if brand_id:
        brand = await db.get(m.Brand, brand_id)
        if not brand or brand.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Brand not found")
        if not bool(brand.is_active):
            raise HTTPException(status_code=400, detail="Brand is inactive")
    if unit_id:
        unit = await db.get(m.UnitOfMeasure, unit_id)
        if not unit or unit.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Unit not found")
        if not bool(unit.is_active):
            raise HTTPException(status_code=400, detail="Unit is inactive")
    return resolved_category_id, brand_id, unit_id, label
