"""Product CSV bulk import (validate + all-or-nothing commit)."""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import barcodes as barcodes_svc
from app import catalog_meta as catalog_meta_svc
from app import models as m
from app.spreadsheet import restore_text, safe_text
from app.honesty import money_json
from app.inventory import apply_stock_change
from app.tax import normalize_supply_class
from pydantic import TypeAdapter, ValidationError

from app.schemas import (
    ProductBarcodeValue,
    ProductDescriptionValue,
    ProductNameValue,
    ProductSkuValue,
)


def _csv_money(value: Any, *, places: int = 4) -> str:
    """Format money/qty for CSV text columns via money_json (no bare float)."""
    n = money_json(value or 0)
    return f"{n:.{places}f}".rstrip("0").rstrip(".") or "0"


def _csv_dim(value: Any) -> str:
    """Format optional product dimension via money_json (no bare float)."""
    if value is None:
        return ""
    return str(money_json(value))

TEMPLATE_HEADERS = (
    "name",
    "sku",
    "barcode",
    "description",
    "category",
    "brand",
    "unit",
    "cost_price",
    "selling_price",
    "weight",
    "length",
    "width",
    "height",
    "stock_qty",
    "reorder_level",
    "tax_exempt",
    "tax_supply_class",
    "tracks_batches",
)

SAMPLE_ROW = {
    "name": "Bottled Water 500ml",
    "sku": "WATER-500",
    "barcode": "WATER-500",
    "description": "Still water 500ml PET",
    "category": "Beverages",
    "brand": "",
    "unit": "PCS",
    "cost_price": "2.00",
    "selling_price": "5.00",
    "weight": "0.520",
    "length": "6.5",
    "width": "6.5",
    "height": "22",
    "stock_qty": "100",
    "reorder_level": "20",
    "tax_exempt": "false",
    "tax_supply_class": "standard",
    "tracks_batches": "false",
}


def template_csv() -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(TEMPLATE_HEADERS))
    writer.writeheader()
    writer.writerow(SAMPLE_ROW)
    return buf.getvalue()


def _plain_cells(row: dict) -> dict:
    return {key: safe_text(value) for key, value in row.items()}


def products_to_csv(
    products: list[m.Product],
    *,
    category_by_id: dict[str, m.ProductCategory] | None = None,
    brand_by_id: dict[str, m.Brand] | None = None,
    unit_by_id: dict[str, m.UnitOfMeasure] | None = None,
) -> str:
    """Serialize catalog products to the same columns as the import template (BR-18.2 export)."""
    cats = category_by_id or {}
    brands = brand_by_id or {}
    units = unit_by_id or {}
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(TEMPLATE_HEADERS))
    writer.writeheader()
    for p in products:
        cat = cats.get(getattr(p, "category_id", None) or "")
        brand = brands.get(getattr(p, "brand_id", None) or "")
        unit = units.get(getattr(p, "unit_id", None) or "")
        writer.writerow(
            _plain_cells({
                "name": p.name or "",
                "sku": p.sku or "",
                "barcode": p.barcode or "",
                "description": getattr(p, "description", None) or "",
                "category": (cat.name if cat else None) or (p.category or ""),
                "brand": (brand.name if brand else "") or "",
                "unit": (unit.code if unit else "") or "",
                "cost_price": _csv_money(p.cost_price, places=4),
                "selling_price": _csv_money(p.selling_price, places=4),
                "weight": _csv_dim(getattr(p, "weight", None)),
                "length": _csv_dim(getattr(p, "length", None)),
                "width": _csv_dim(getattr(p, "width", None)),
                "height": _csv_dim(getattr(p, "height", None)),
                "stock_qty": _csv_money(p.stock_qty, places=3),
                "reorder_level": _csv_money(p.reorder_level, places=3),
                "tax_exempt": "true" if p.tax_exempt else "false",
                "tax_supply_class": getattr(p, "tax_supply_class", None)
                or ("exempt" if p.tax_exempt else "standard"),
                "tracks_batches": "true" if p.tracks_batches else "false",
            })
        )
    return buf.getvalue()


async def export_tenant_products_csv(db: AsyncSession, tenant_id: str) -> str:
    products = (
        await db.execute(
            select(m.Product)
            .where(m.Product.tenant_id == tenant_id)
            .order_by(m.Product.sku, m.Product.name)
        )
    ).scalars().all()
    cat_ids = {p.category_id for p in products if p.category_id}
    brand_ids = {p.brand_id for p in products if p.brand_id}
    unit_ids = {p.unit_id for p in products if p.unit_id}
    cats: dict[str, m.ProductCategory] = {}
    brands: dict[str, m.Brand] = {}
    units: dict[str, m.UnitOfMeasure] = {}
    if cat_ids:
        rows = (
            await db.execute(
                select(m.ProductCategory).where(
                    m.ProductCategory.tenant_id == tenant_id,
                    m.ProductCategory.id.in_(cat_ids),
                )
            )
        ).scalars().all()
        cats = {r.id: r for r in rows}
    if brand_ids:
        rows = (
            await db.execute(
                select(m.Brand).where(
                    m.Brand.tenant_id == tenant_id,
                    m.Brand.id.in_(brand_ids),
                )
            )
        ).scalars().all()
        brands = {r.id: r for r in rows}
    if unit_ids:
        rows = (
            await db.execute(
                select(m.UnitOfMeasure).where(
                    m.UnitOfMeasure.tenant_id == tenant_id,
                    m.UnitOfMeasure.id.in_(unit_ids),
                )
            )
        ).scalars().all()
        units = {r.id: r for r in rows}
    return products_to_csv(products, category_by_id=cats, brand_by_id=brands, unit_by_id=units)


def _truthy(value: str | None) -> bool:
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "t"}


def _parse_float(value: str | None, *, field: str, default: float = 0.0) -> float:
    text = (value or "").strip()
    if not text:
        return money_json(default)
    try:
        return money_json(float(text))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{field} must be a number") from exc


def _norm_header(name: str) -> str:
    return (name or "").strip().lower().replace(" ", "_")


def parse_csv_rows(content: str) -> list[dict[str, str]]:
    text = (content or "").lstrip("\ufeff")
    if not text.strip():
        raise HTTPException(status_code=400, detail="Empty CSV")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV is missing a header row")
    mapping = {_norm_header(h): h for h in reader.fieldnames if h}
    if "name" not in mapping or "sku" not in mapping:
        raise HTTPException(
            status_code=400,
            detail="CSV must include name and sku columns",
        )
    rows: list[dict[str, str]] = []
    for raw in reader:
        if not any((v or "").strip() for v in raw.values()):
            continue
        rows.append(
            {
                key: restore_text((raw.get(mapping[key]) or "").strip()) if key in mapping else ""
                for key in TEMPLATE_HEADERS
            }
        )
    if not rows:
        raise HTTPException(status_code=400, detail="CSV has no data rows")
    if len(rows) > 2000:
        raise HTTPException(status_code=400, detail="CSV exceeds 2000 row limit")
    return rows


async def _lookup_category(
    db: AsyncSession, tenant_id: str, value: str
) -> tuple[str | None, str]:
    text = value.strip()
    if not text:
        return None, "General"
    row = (
        await db.execute(
            select(m.ProductCategory).where(
                m.ProductCategory.tenant_id == tenant_id,
                m.ProductCategory.is_active == True,  # noqa: E712
                (func.lower(m.ProductCategory.name) == text.lower())
                | (func.lower(m.ProductCategory.code) == text.lower()),
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise ValueError(f"Unknown category '{text}'")
    return row.id, row.name


async def _lookup_brand(db: AsyncSession, tenant_id: str, value: str) -> str | None:
    text = value.strip()
    if not text:
        return None
    row = (
        await db.execute(
            select(m.Brand).where(
                m.Brand.tenant_id == tenant_id,
                m.Brand.is_active == True,  # noqa: E712
                (func.lower(m.Brand.name) == text.lower())
                | (func.lower(m.Brand.code) == text.lower()),
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise ValueError(f"Unknown brand '{text}'")
    return row.id


async def _lookup_unit(db: AsyncSession, tenant_id: str, value: str) -> str | None:
    text = value.strip()
    if not text:
        return None
    row = (
        await db.execute(
            select(m.UnitOfMeasure).where(
                m.UnitOfMeasure.tenant_id == tenant_id,
                m.UnitOfMeasure.is_active == True,  # noqa: E712
                (func.lower(m.UnitOfMeasure.code) == text.lower())
                | (func.lower(m.UnitOfMeasure.name) == text.lower()),
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise ValueError(f"Unknown unit '{text}'")
    return row.id


async def _sku_exists(db: AsyncSession, tenant_id: str, sku: str) -> bool:
    hit = (
        await db.execute(
            select(m.Product.id).where(
                m.Product.tenant_id == tenant_id,
                func.lower(m.Product.sku) == sku.lower(),
            )
        )
    ).scalar_one_or_none()
    return hit is not None


async def _barcode_exists(db: AsyncSession, tenant_id: str, barcode: str) -> bool:
    hit = (
        await db.execute(
            select(m.Product.id).where(
                m.Product.tenant_id == tenant_id,
                m.Product.barcode == barcode,
            )
        )
    ).scalar_one_or_none()
    if hit:
        return True
    vhit = (
        await db.execute(
            select(m.ProductVariant.id).where(
                m.ProductVariant.tenant_id == tenant_id,
                m.ProductVariant.barcode == barcode,
            )
        )
    ).scalar_one_or_none()
    return vhit is not None


async def validate_import_rows(
    db: AsyncSession,
    *,
    tenant_id: str,
    rows: list[dict[str, str]],
) -> dict[str, Any]:
    report_rows: list[dict[str, Any]] = []
    seen_skus: set[str] = set()
    seen_barcodes: set[str] = set()
    prepared: list[dict[str, Any]] = []

    for idx, raw in enumerate(rows, start=2):  # header is line 1
        errors: list[str] = []
        name = (raw.get("name") or "").strip()
        sku = (raw.get("sku") or "").strip()
        if not name:
            errors.append("name is required")
        else:
            try:
                name = TypeAdapter(ProductNameValue).validate_python(name)
            except ValidationError:
                errors.append("name must be a plain product label (no URL/punctuation-only)")
        if not sku:
            errors.append("sku is required")
        else:
            try:
                sku = TypeAdapter(ProductSkuValue).validate_python(sku)
            except ValidationError:
                errors.append("sku must be a valid product SKU")
        sku_key = sku.lower()
        if sku and sku_key in seen_skus:
            errors.append("duplicate sku in file")
        if sku:
            seen_skus.add(sku_key)

        barcode = None
        raw_barcode = (raw.get("barcode") or "").strip()
        if raw_barcode:
            try:
                # OpenAPI ProductBarcodeValue → 422; CSV TypeAdapter defense → row error.
                TypeAdapter(ProductBarcodeValue).validate_python(raw_barcode)
            except ValidationError:
                errors.append(
                    "barcode must be 4–48 characters (letters, numbers, - . _)"
                )
            else:
                try:
                    barcode = barcodes_svc.normalize_barcode(raw_barcode)
                except HTTPException as exc:
                    errors.append(str(exc.detail))
        if barcode:
            if barcode in seen_barcodes:
                errors.append("duplicate barcode in file")
            seen_barcodes.add(barcode)

        cost_price = selling_price = stock_qty = reorder_level = 0.0
        weight = length = width = height = None
        try:
            cost_price = _parse_float(raw.get("cost_price"), field="cost_price")
            selling_price = _parse_float(raw.get("selling_price"), field="selling_price")
            stock_qty = _parse_float(raw.get("stock_qty"), field="stock_qty")
            reorder_level = _parse_float(raw.get("reorder_level"), field="reorder_level")
            if (raw.get("weight") or "").strip():
                weight = _parse_float(raw.get("weight"), field="weight")
            if (raw.get("length") or "").strip():
                length = _parse_float(raw.get("length"), field="length")
            if (raw.get("width") or "").strip():
                width = _parse_float(raw.get("width"), field="width")
            if (raw.get("height") or "").strip():
                height = _parse_float(raw.get("height"), field="height")
            dims = [v for v in (weight, length, width, height) if v is not None]
            if cost_price < 0 or selling_price < 0 or stock_qty < 0 or reorder_level < 0:
                errors.append("prices and quantities must be >= 0")
            if any(v < 0 for v in dims):
                errors.append("weight and dimensions must be >= 0")
        except ValueError as exc:
            errors.append(str(exc))
        description = (raw.get("description") or "").strip() or None
        if description is not None:
            try:
                description = TypeAdapter(ProductDescriptionValue).validate_python(description)
            except ValidationError:
                errors.append("description must be a plain product narrative (no URL/punctuation-only)")

        category_id = None
        category_label = "General"
        brand_id = None
        unit_id = None
        try:
            category_id, category_label = await _lookup_category(
                db, tenant_id, raw.get("category") or ""
            )
            brand_id = await _lookup_brand(db, tenant_id, raw.get("brand") or "")
            unit_id = await _lookup_unit(db, tenant_id, raw.get("unit") or "")
        except ValueError as exc:
            errors.append(str(exc))

        if sku and await _sku_exists(db, tenant_id, sku):
            errors.append("sku already exists")
        if barcode and await _barcode_exists(db, tenant_id, barcode):
            errors.append("barcode already exists")

        ok = not errors
        report_rows.append(
            {
                "line": idx,
                "sku": sku,
                "name": name,
                "ok": ok,
                "errors": errors,
            }
        )
        if ok:
            prepared.append(
                {
                    "name": name,
                    "sku": sku,
                    "barcode": barcode,
                    "description": description,
                    "category": category_label,
                    "category_id": category_id,
                    "brand_id": brand_id,
                    "unit_id": unit_id,
                    "cost_price": cost_price,
                    "selling_price": selling_price,
                    "weight": weight,
                    "length": length,
                    "width": width,
                    "height": height,
                    "stock_qty": stock_qty,
                    "reorder_level": reorder_level,
                    "tax_exempt": _truthy(raw.get("tax_exempt")),
                    "tax_supply_class": normalize_supply_class(
                        raw.get("tax_supply_class"),
                        tax_exempt=_truthy(raw.get("tax_exempt")),
                    ),
                    "tracks_batches": _truthy(raw.get("tracks_batches")),
                }
            )

    error_count = sum(1 for r in report_rows if not r["ok"])
    return {
        "total_rows": len(report_rows),
        "valid_rows": len(prepared),
        "error_rows": error_count,
        "can_commit": error_count == 0 and len(prepared) > 0,
        "rows": report_rows,
        "_prepared": prepared,
    }


async def commit_import(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    prepared: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    created: list[dict[str, Any]] = []
    for data in prepared:
        stock_qty = money_json(data.get("stock_qty") or 0)
        product = m.Product(
            tenant_id=tenant_id,
            name=data["name"],
            sku=data["sku"],
            barcode=data.get("barcode"),
            description=data.get("description"),
            category=data.get("category") or "General",
            category_id=data.get("category_id"),
            brand_id=data.get("brand_id"),
            unit_id=data.get("unit_id"),
            cost_price=money_json(data.get("cost_price") or 0),
            selling_price=money_json(data.get("selling_price") or 0),
            weight=None if data.get("weight") is None else money_json(data.get("weight")),
            length=None if data.get("length") is None else money_json(data.get("length")),
            width=None if data.get("width") is None else money_json(data.get("width")),
            height=None if data.get("height") is None else money_json(data.get("height")),
            stock_qty=0,
            reorder_level=money_json(data.get("reorder_level") or 0),
            tax_exempt=bool(data.get("tax_supply_class") == "exempt" or data.get("tax_exempt")),
            tax_supply_class=data.get("tax_supply_class") or "standard",
            tracks_batches=bool(data.get("tracks_batches")),
        )
        db.add(product)
        await db.flush()
        if stock_qty > 0:
            product = await apply_stock_change(
                db,
                tenant_id=tenant_id,
                product_id=product.id,
                quantity_delta=stock_qty,
                movement_type="opening_stock",
                user_id=user_id,
                reference_type="product_import",
                reference_id=product.id,
                notes="Opening stock from CSV import",
            )
        else:
            await db.refresh(product)
        created.append(catalog_meta_svc.serialize_product(product))
    return created
