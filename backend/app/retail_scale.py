"""Weighing-scale barcodes on the retail till.

A shop scale prints an EAN-13 label: two digits starting with 2, the item code, the weight, and a
check digit. The company says which prefixes its scale uses and how long the item code is; the
rest of the digits are the weight. The item code is the barcode saved on the product.

Labels that carry a price instead of a weight are not read: turning a price back into a weight can
be a few pesewas out from what the label says.
"""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.barcodes import validate_ean13

SCALE_KEY = "retail_scale"
PREFIXES = tuple(str(n) for n in range(20, 30))
DEFAULTS = {"enabled": False, "prefixes": ["20"], "item_digits": 5, "decimals": 3}


def settings_of(tenant: m.Tenant | None) -> dict:
    raw = tenant.document_numbering if tenant is not None and isinstance(tenant.document_numbering, dict) else {}
    saved = raw.get(SCALE_KEY)
    return {**DEFAULTS, **saved} if isinstance(saved, dict) else dict(DEFAULTS)


async def save_settings(db: AsyncSession, tenant_id: str, *, enabled: bool, prefixes: list[str], item_digits: int, decimals: int) -> dict:
    tenant = await db.get(m.Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Company not found")
    chosen = sorted({p for p in prefixes if p in PREFIXES})
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose at least one prefix from 20 to 29.")
    clean = {"enabled": bool(enabled), "prefixes": chosen, "item_digits": item_digits, "decimals": decimals}
    data = dict(tenant.document_numbering) if isinstance(tenant.document_numbering, dict) else {}
    data[SCALE_KEY] = clean
    tenant.document_numbering = data
    await db.flush()
    return clean


def split_label(code: str, config: dict) -> tuple[str, float] | None:
    """(item code, weight) when the barcode is one of this shop's scale labels, else None."""
    text = str(code or "").strip()
    if not config.get("enabled") or len(text) != 13 or not text.isdigit() or text[:2] not in config.get("prefixes", []):
        return None
    try:
        validate_ean13(text)
    except HTTPException:
        return None
    end = 2 + int(config["item_digits"])
    return text[2:end], int(text[end:12]) / (10 ** int(config["decimals"]))


async def read_label(db: AsyncSession, tenant_id: str, code: str) -> dict:
    """The product and weight on a label. ``matched`` false means treat it as an ordinary barcode."""
    tenant = await db.get(m.Tenant, tenant_id)
    parts = split_label(code, settings_of(tenant))
    if parts is None:
        return {"matched": False}
    # A product that carries this exact 13-digit barcode wins over reading it as a label.
    exact = (
        await db.execute(select(m.Product.id).where(m.Product.tenant_id == tenant_id, m.Product.barcode == code.strip()))
    ).first()
    if exact:
        return {"matched": False}
    item_code, weight = parts
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.tenant_id == tenant_id, m.Product.barcode == item_code, m.Product.is_active.is_(True)
            ).limit(1)
        )
    ).scalar_one_or_none()
    if product is None:
        raise HTTPException(
            status_code=404,
            detail=f"No product has the scale item code {item_code}. Save that number as the product's barcode.",
        )
    if weight <= 0:
        raise HTTPException(status_code=422, detail="That label shows no weight. Weigh the item again.")
    return {"matched": True, "product_id": product.id, "item_code": item_code, "quantity": round(weight, 3)}
