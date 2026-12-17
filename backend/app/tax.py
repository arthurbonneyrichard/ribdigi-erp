"""Tax rate helpers, calculation, and period reporting."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative

SUPPLY_CLASSES = frozenset({"standard", "zero_rated", "exempt"})
TAX_TYPES = frozenset({"vat", "gst", "sales_tax", "custom"})
PRICING_MODES = frozenset({"exclusive", "inclusive"})


def normalize_tax_type(value: str | None, *, default: str = "vat") -> str:
    # Defense in depth: TaxCreate/Update Literals reject blank/unknown with 422
    # before create/patch. Empty used to store as-is / omit → vat.
    text = (value or default).strip().lower().replace("-", "_").replace(" ", "_")
    if text not in TAX_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"tax_type must be one of: {', '.join(sorted(TAX_TYPES))}",
        )
    return text


def normalize_pricing_mode(value: str | None, *, default: str = "exclusive") -> str:
    # Defense in depth: schema Literal rejects blank/unknown with 422 first.
    # compute_tax_breakdown used to treat any non-inclusive string as exclusive.
    text = (value or default).strip().lower()
    if text not in PRICING_MODES:
        raise HTTPException(
            status_code=400,
            detail=f"pricing_mode must be one of: {', '.join(sorted(PRICING_MODES))}",
        )
    return text


def normalize_supply_class(
    value: str | None,
    *,
    tax_exempt: bool | None = None,
    strict: bool = False,
) -> str:
    """Return standard | zero_rated | exempt.

    Soft mode (default) keeps legacy aliases and coerces unknown/blank for
    internal reads. API ProductCreate/Update use OpenAPI Literals so blank/
    invalid request bodies already 422 before create/PATCH (R1 honesty).
    Pass strict=True to raise HTTP 400 instead of silent standard.
    """
    text = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "zero": "zero_rated",
        "zerorated": "zero_rated",
        "zero_rate": "zero_rated",
        "exempted": "exempt",
        "non_taxable": "exempt",
        "nontaxable": "exempt",
    }
    text = aliases.get(text, text)
    if text in SUPPLY_CLASSES:
        return text
    if strict and (value or "").strip():
        raise HTTPException(
            status_code=400,
            detail=f"tax_supply_class must be one of: {', '.join(sorted(SUPPLY_CLASSES))}",
        )
    if strict and not (value or "").strip() and not tax_exempt:
        raise HTTPException(
            status_code=400,
            detail=f"tax_supply_class must be one of: {', '.join(sorted(SUPPLY_CLASSES))}",
        )
    if tax_exempt:
        return "exempt"
    return "standard"


def product_supply_class(product: m.Product) -> str:
    raw = getattr(product, "tax_supply_class", None)
    return normalize_supply_class(raw, tax_exempt=bool(getattr(product, "tax_exempt", False)))


def sync_product_tax_flags(product: m.Product, *, supply_class: str | None = None, tax_exempt: bool | None = None) -> str:
    """Keep tax_supply_class and tax_exempt aligned; return normalized class."""
    if supply_class is not None:
        cls = normalize_supply_class(supply_class, tax_exempt=tax_exempt)
    elif tax_exempt is not None:
        cls = "exempt" if tax_exempt else normalize_supply_class(
            getattr(product, "tax_supply_class", None), tax_exempt=False
        )
        if not tax_exempt and cls == "exempt":
            cls = "standard"
    else:
        cls = product_supply_class(product)
    product.tax_supply_class = cls
    product.tax_exempt = cls == "exempt"
    return cls


def normalize_components(raw: list | None) -> list[dict[str, Any]] | None:
    # Schema TaxComponent rejects blank/invalid basis + unknown keys → 422; keep defense-in-depth.
    if not raw:
        return None
    out: list[dict[str, Any]] = []
    for item in raw:
        if hasattr(item, "model_dump"):
            item = item.model_dump()
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail="Each tax component must be an object")
        rate = money_json(item.get("rate") or 0)
        if rate < 0:
            raise HTTPException(status_code=400, detail="Component rate must be >= 0")
        if "basis" in item and item.get("basis") is not None:
            basis_raw = item.get("basis")
            if isinstance(basis_raw, str) and not basis_raw.strip():
                raise HTTPException(status_code=400, detail="Component basis must be net or compound")
            basis = str(basis_raw).strip().lower()
        else:
            basis = "net"
        if basis not in {"net", "compound"}:
            raise HTTPException(status_code=400, detail="Component basis must be net or compound")
        # Schema TaxComponentCodeValue / TaxComponentNameValue → 422;
        # optional_honest_narrative defense-in-depth → 400; omit → auto-fill.
        code_raw = item.get("code")
        name_raw = item.get("name")
        code_opt = optional_honest_narrative(
            None if code_raw is None else str(code_raw),
            label="tax component code",
            max_length=40,
        )
        name_opt = optional_honest_narrative(
            None if name_raw is None else str(name_raw),
            label="tax component name",
            max_length=80,
        )
        code = (code_opt or name_opt or f"c{len(out)+1}")[:40]
        name = (name_opt or code)[:80]
        out.append({"code": code, "name": name, "rate": rate, "basis": basis})
    return out or None


def effective_rate_from_components(components: list[dict] | None, fallback: float) -> float:
    if not components:
        return money_json(fallback or 0)
    # Approximate header rate: sum of net-basis rates (compound legs not additive).
    total = 0.0
    for c in components:
        if c.get("basis", "net") == "net":
            total += money_json(c.get("rate") or 0)
    if total <= 0:
        total = sum(money_json(c.get("rate") or 0) for c in components)
    return money_json(round(total, 4))


def compute_tax_amounts(
    amount: float,
    rate_pct: float,
    pricing_mode: str = "exclusive",
    *,
    components: list[dict] | None = None,
    is_reverse_charge: bool = False,
) -> tuple[float, float, float]:
    """Return (net, tax, gross) for a taxable amount."""
    detail = compute_tax_breakdown(
        amount,
        rate_pct,
        pricing_mode,
        components=components,
        is_reverse_charge=is_reverse_charge,
    )
    return detail["net"], detail["tax"], detail["gross"]


def compute_tax_breakdown(
    amount: float,
    rate_pct: float,
    pricing_mode: str = "exclusive",
    *,
    components: list[dict] | None = None,
    is_reverse_charge: bool = False,
) -> dict[str, Any]:
    """Detailed tax calc including optional compound component lines."""
    amount = money_json(amount or 0)
    mode = normalize_pricing_mode(pricing_mode)
    comps = normalize_components(components) if components else None
    rate = (
        effective_rate_from_components(comps, rate_pct)
        if comps
        else money_json(rate_pct or 0)
    )

    if amount <= 0:
        return {
            "net": money_json(round(amount, 2)),
            "tax": 0.0,
            "gross": money_json(round(amount, 2)),
            "effective_rate": money_json(rate),
            "is_reverse_charge": bool(is_reverse_charge),
            "components": [],
        }

    component_lines: list[dict[str, Any]] = []

    if comps:
        if mode == "inclusive":
            eff = effective_rate_from_components(comps, rate)
            if eff <= 0:
                net = money_json(round(amount, 2))
                return {
                    "net": net,
                    "tax": 0.0,
                    "gross": net,
                    "effective_rate": money_json(0.0),
                    "is_reverse_charge": bool(is_reverse_charge),
                    "components": [],
                }
            gross = money_json(round(amount, 2))
            tax = money_json(round(gross * eff / (100.0 + eff), 2))
            net = money_json(round(gross - tax, 2))
            net_comps = [c for c in comps if c["basis"] == "net"] or list(comps)
            denom = sum(money_json(c["rate"]) for c in net_comps) or eff
            allocated = 0.0
            for i, c in enumerate(net_comps):
                if i == len(net_comps) - 1:
                    share = money_json(round(tax - allocated, 2))
                else:
                    share = money_json(round(tax * (money_json(c["rate"]) / denom), 2))
                    allocated = money_json(round(allocated + share, 2))
                component_lines.append({**c, "amount": money_json(share)})
        else:
            net = money_json(round(amount, 2))
            running = net
            tax = 0.0
            for c in comps:
                if c["basis"] == "compound":
                    part = money_json(round(running * money_json(c["rate"]) / 100.0, 2))
                else:
                    part = money_json(round(net * money_json(c["rate"]) / 100.0, 2))
                running = money_json(round(running + part, 2))
                tax = money_json(round(tax + part, 2))
                component_lines.append({**c, "amount": money_json(part)})
            tax = money_json(round(tax, 2))
            gross = money_json(round(net + tax, 2))
    else:
        if rate <= 0:
            net = money_json(round(amount, 2))
            return {
                "net": net,
                "tax": 0.0,
                "gross": net,
                "effective_rate": money_json(0.0),
                "is_reverse_charge": bool(is_reverse_charge),
                "components": [],
            }
        if mode == "inclusive":
            gross = money_json(round(amount, 2))
            tax = money_json(round(gross * rate / (100.0 + rate), 2))
            net = money_json(round(gross - tax, 2))
        else:
            net = money_json(round(amount, 2))
            tax = money_json(round(net * rate / 100.0, 2))
            gross = money_json(round(net + tax, 2))

    if is_reverse_charge:
        # Chargeable document total excludes tax; tax kept for memo / self-assessment.
        gross = net

    return {
        "net": money_json(net),
        "tax": money_json(tax),
        "gross": money_json(gross),
        "effective_rate": money_json(rate),
        "is_reverse_charge": bool(is_reverse_charge),
        "components": component_lines,
    }


def compute_line_total(
    quantity: float,
    unit_price: float,
    tax_rate: float,
    pricing_mode: str = "exclusive",
    *,
    components: list[dict] | None = None,
    is_reverse_charge: bool = False,
) -> tuple[float, float, float]:
    qty = money_json(quantity or 0)
    price = money_json(unit_price or 0)
    line_amount = money_json(round(qty * price, 2))
    return compute_tax_amounts(
        line_amount,
        tax_rate,
        pricing_mode,
        components=components,
        is_reverse_charge=is_reverse_charge,
    )


@dataclass(frozen=True)
class TaxSpec:
    rate_pct: float
    pricing_mode: str = "exclusive"
    components: tuple[dict, ...] | None = None
    is_reverse_charge: bool = False
    tax_rate_id: str | None = None
    supply_class: str = "standard"

    def compute_amounts(self, amount: float) -> tuple[float, float, float]:
        return compute_tax_amounts(
            amount,
            self.rate_pct,
            self.pricing_mode,
            components=list(self.components) if self.components else None,
            is_reverse_charge=self.is_reverse_charge,
        )

    def compute_breakdown(self, amount: float) -> dict[str, Any]:
        return compute_tax_breakdown(
            amount,
            self.rate_pct,
            self.pricing_mode,
            components=list(self.components) if self.components else None,
            is_reverse_charge=self.is_reverse_charge,
        )


async def get_default_tax_rate(db: AsyncSession, tenant_id: str) -> m.TaxRate | None:
    return (
        await db.execute(
            select(m.TaxRate).where(
                m.TaxRate.tenant_id == tenant_id,
                m.TaxRate.is_active == True,  # noqa: E712
                m.TaxRate.is_default == True,  # noqa: E712
            )
        )
    ).scalar_one_or_none()


async def get_tax_rate(db: AsyncSession, tenant_id: str, tax_rate_id: str) -> m.TaxRate:
    row = (
        await db.execute(
            select(m.TaxRate).where(m.TaxRate.id == tax_rate_id, m.TaxRate.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Tax rate not found")
    return row


async def clear_default_flags(db: AsyncSession, tenant_id: str) -> None:
    rows = (
        await db.execute(
            select(m.TaxRate).where(m.TaxRate.tenant_id == tenant_id, m.TaxRate.is_default == True)  # noqa: E712
        )
    ).scalars().all()
    for row in rows:
        row.is_default = False


async def update_tax_rate(
    db: AsyncSession,
    *,
    tenant_id: str,
    rate_id: str,
    name: str | None = None,
    rate: float | None = None,
    tax_type: str | None = None,
    pricing_mode: str | None = None,
    components: list[dict] | None = None,
    clear_components: bool = False,
    is_reverse_charge: bool | None = None,
    is_active: bool | None = None,
) -> m.TaxRate:
    row = await get_tax_rate(db, tenant_id, rate_id)
    if name is not None:
        row.name = require_honest_narrative(name, label="tax rate name", max_length=80)
    if rate is not None:
        row.rate = money_json(rate)
    if tax_type is not None:
        row.tax_type = normalize_tax_type(tax_type)
    if pricing_mode is not None:
        row.pricing_mode = normalize_pricing_mode(pricing_mode)
    if clear_components:
        row.components = None
    elif components is not None:
        comps = normalize_components(components)
        if comps:
            row.components = comps
            row.rate = effective_rate_from_components(comps, row.rate or 0)
        else:
            row.components = None
    if is_reverse_charge is not None:
        row.is_reverse_charge = bool(is_reverse_charge)
    if is_active is not None:
        row.is_active = bool(is_active)
        if not row.is_active:
            # Soft-deactivate clears default so resolution falls through to another active default.
            row.is_default = False
    await db.flush()
    return row


def tax_spec_from_rate(rate: m.TaxRate, *, supply_class: str = "standard") -> TaxSpec:
    comps = normalize_components(rate.components) if rate.components else None
    return TaxSpec(
        rate_pct=money_json(rate.rate),
        pricing_mode=rate.pricing_mode or "exclusive",
        components=tuple(comps) if comps else None,
        is_reverse_charge=bool(rate.is_reverse_charge),
        tax_rate_id=rate.id,
        supply_class=normalize_supply_class(supply_class),
    )


async def resolve_category_tax_rate(
    db: AsyncSession,
    tenant_id: str,
    category_id: str | None,
    *,
    max_depth: int = 16,
) -> m.TaxRate | None:
    """Walk category → parent until an active tax_rate_id is found (nearest wins)."""
    seen: set[str] = set()
    current_id = category_id
    depth = 0
    while current_id and depth < max_depth:
        if current_id in seen:
            break
        seen.add(current_id)
        cat = (
            await db.execute(
                select(m.ProductCategory).where(
                    m.ProductCategory.id == current_id,
                    m.ProductCategory.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not cat:
            break
        if cat.tax_rate_id:
            try:
                rate = await get_tax_rate(db, tenant_id, cat.tax_rate_id)
            except HTTPException:
                rate = None
            if rate is not None and rate.is_active:
                return rate
        current_id = cat.parent_id
        depth += 1
    return None


async def resolve_product_tax(
    db: AsyncSession,
    tenant_id: str,
    product: m.Product,
    explicit_rate: float | None = None,
) -> TaxSpec:
    """Resolve full tax spec for a product line.

    Order: supply class exempt/zero → explicit line rate → product.tax_rate_id →
    category (walk parents) → tenant default → 0%.
    """
    supply = product_supply_class(product)
    if supply in {"exempt", "zero_rated"}:
        return TaxSpec(rate_pct=0.0, pricing_mode="exclusive", supply_class=supply)
    if explicit_rate is not None:
        default = await get_default_tax_rate(db, tenant_id)
        mode = default.pricing_mode if default else "exclusive"
        # Explicit override uses single-rate path (no compound legs).
        return TaxSpec(
            rate_pct=money_json(explicit_rate),
            pricing_mode=mode,
            supply_class="standard",
        )
    if product.tax_rate_id:
        rate = await get_tax_rate(db, tenant_id, product.tax_rate_id)
        if rate.is_active:
            return tax_spec_from_rate(rate, supply_class="standard")
    category_rate = await resolve_category_tax_rate(
        db, tenant_id, getattr(product, "category_id", None)
    )
    if category_rate:
        return tax_spec_from_rate(category_rate, supply_class="standard")
    default = await get_default_tax_rate(db, tenant_id)
    if default:
        return tax_spec_from_rate(default, supply_class="standard")
    return TaxSpec(rate_pct=0.0, pricing_mode="exclusive", supply_class="standard")


async def resolve_products_tax_map(
    db: AsyncSession,
    tenant_id: str,
    products: list[m.Product],
) -> dict[str, TaxSpec]:
    """Resolve tax for many products with two tenant-scoped queries (not per-row)."""
    if not products:
        return {}
    rates = (
        await db.execute(select(m.TaxRate).where(m.TaxRate.tenant_id == tenant_id))
    ).scalars().all()
    rate_by_id = {r.id: r for r in rates}
    default = next((r for r in rates if r.is_default and r.is_active), None)
    cats = (
        await db.execute(
            select(m.ProductCategory).where(m.ProductCategory.tenant_id == tenant_id)
        )
    ).scalars().all()
    cat_by_id = {c.id: c for c in cats}

    def category_rate(category_id: str | None) -> m.TaxRate | None:
        seen: set[str] = set()
        current_id = category_id
        depth = 0
        while current_id and depth < 16:
            if current_id in seen:
                break
            seen.add(current_id)
            cat = cat_by_id.get(current_id)
            if not cat:
                break
            if cat.tax_rate_id:
                rate = rate_by_id.get(cat.tax_rate_id)
                if rate is not None and rate.is_active:
                    return rate
            current_id = cat.parent_id
            depth += 1
        return None

    out: dict[str, TaxSpec] = {}
    for product in products:
        supply = product_supply_class(product)
        if supply in {"exempt", "zero_rated"}:
            out[product.id] = TaxSpec(rate_pct=0.0, pricing_mode="exclusive", supply_class=supply)
            continue
        if product.tax_rate_id:
            rate = rate_by_id.get(product.tax_rate_id)
            if rate is None:
                raise HTTPException(status_code=404, detail="Tax rate not found")
            if rate.is_active:
                out[product.id] = tax_spec_from_rate(rate, supply_class="standard")
                continue
        found = category_rate(getattr(product, "category_id", None))
        if found:
            out[product.id] = tax_spec_from_rate(found, supply_class="standard")
            continue
        if default:
            out[product.id] = tax_spec_from_rate(default, supply_class="standard")
            continue
        out[product.id] = TaxSpec(rate_pct=0.0, pricing_mode="exclusive", supply_class="standard")
    return out


async def resolve_product_tax_rate(
    db: AsyncSession,
    tenant_id: str,
    product: m.Product,
    explicit_rate: float | None = None,
) -> tuple[float, str]:
    """Return (rate_pct, pricing_mode). Back-compat wrapper."""
    spec = await resolve_product_tax(db, tenant_id, product, explicit_rate=explicit_rate)
    return spec.rate_pct, spec.pricing_mode


def serialize_tax_rate(rate: m.TaxRate) -> dict:
    comps = normalize_components(rate.components) if rate.components else None
    return {
        "id": rate.id,
        "name": rate.name,
        "rate": money_json(rate.rate),
        "tax_type": rate.tax_type,
        "pricing_mode": rate.pricing_mode,
        "components": comps,
        "is_reverse_charge": bool(rate.is_reverse_charge),
        "is_default": rate.is_default,
        "is_active": rate.is_active,
    }


async def tax_report(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Summary VAT/GST output vs input tax for a period."""
    pack = await tax_filing_pack(
        db,
        tenant_id,
        from_date=from_date,
        to_date=to_date,
        store_id=store_id,
        store_ids=store_ids,
    )
    return {
        "from_date": from_date,
        "to_date": to_date,
        "store_id": pack.get("store_id"),
        "store_name": pack.get("store_name"),
        "output_tax": money_json(pack["output_tax"]),
        "output_tax_invoices": money_json(pack["output_tax_invoices"]),
        "output_tax_pos": money_json(pack["output_tax_pos"]),
        "reverse_charge_tax": money_json(pack["reverse_charge_tax"]),
        "input_tax": money_json(pack["input_tax"]),
        "input_tax_source": pack["input_tax_source"],
        "net_tax_payable": money_json(pack["net_tax_payable"]),
        "invoice_count": pack["invoice_count"],
        "pos_sale_count": pack["pos_sale_count"],
        "returns_note": pack.get("returns_note"),
        "purchase_count": pack["purchase_count"],
        "purchase_order_count": pack["purchase_order_count"],
        "taxable_outputs_net": money_json(pack["filing_boxes"]["taxable_outputs_net"]),
        "taxable_inputs_net": money_json(pack["filing_boxes"]["taxable_inputs_net"]),
    }


async def _received_shares(db: AsyncSession, po_ids: list[str]) -> dict[str, tuple[float, float]]:
    """(share of net, share of tax) that has arrived, per part-delivered purchase order."""
    if not po_ids:
        return {}
    rows = (
        await db.execute(select(m.PurchaseOrderItem).where(m.PurchaseOrderItem.purchase_order_id.in_(po_ids)))
    ).scalars().all()
    sums: dict[str, list[float]] = {po_id: [0.0, 0.0, 0.0, 0.0] for po_id in po_ids}
    for item in rows:
        ordered = float(item.quantity or 0)
        arrived = min(float(item.received_qty or 0) / ordered, 1.0) if ordered > 0 else 0.0
        value = float(item.line_total or 0)
        taxed = value * float(item.tax_rate or 0)
        total = sums[item.purchase_order_id]
        total[0] += value * arrived
        total[1] += value
        total[2] += taxed * arrived
        total[3] += taxed
    out: dict[str, tuple[float, float]] = {}
    for po_id, (net_in, net_all, tax_in, tax_all) in sums.items():
        net_share = net_in / net_all if net_all else 0.0
        out[po_id] = (net_share, tax_in / tax_all if tax_all else net_share)
    return out


async def tax_filing_pack(
    db: AsyncSession,
    tenant_id: str,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    store_id: str | None = None,
    store_ids: list[str] | None = None,
) -> dict:
    """Jurisdiction-neutral VAT/GST filing pack: boxes + detailed schedules for export.

    Optional ``store_id`` scopes one store. ``store_ids`` limits an assigned user
    who did not pick a store. None/None stays tenant-wide.
    - output invoices by ``SalesInvoice.store_id``
    - POS by session store
    - input PIs/POs by PO/GRN warehouse → store
    """
    from fastapi import HTTPException

    store_name = None
    warehouse_ids: list[str] | None = None
    scoped = store_id is not None or store_ids is not None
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
        warehouse_ids = [
            w.id
            for w in (
                await db.execute(
                    select(m.Warehouse).where(
                        m.Warehouse.tenant_id == tenant_id,
                        m.Warehouse.store_id == store_id,
                    )
                )
            ).scalars().all()
        ]
    elif store_ids is not None:
        wanted = [str(row) for row in store_ids if row]
        if not wanted:
            warehouse_ids = []
        else:
            found = {
                row.id
                for row in (
                    await db.execute(
                        select(m.Store).where(
                            m.Store.tenant_id == tenant_id,
                            m.Store.id.in_(wanted),
                        )
                    )
                ).scalars().all()
            }
            if any(row not in found for row in wanted):
                raise HTTPException(status_code=404, detail="Store not found")
            warehouse_ids = [
                row.id
                for row in (
                    await db.execute(
                        select(m.Warehouse).where(
                            m.Warehouse.tenant_id == tenant_id,
                            m.Warehouse.store_id.in_(wanted),
                        )
                    )
                ).scalars().all()
            ]

    inv_stmt = select(m.SalesInvoice).where(
        m.SalesInvoice.tenant_id == tenant_id,
        m.SalesInvoice.status.in_(["posted", "sent", "partial", "paid", "overdue"]),
    )
    if from_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at >= from_date)
    if to_date:
        inv_stmt = inv_stmt.where(m.SalesInvoice.posted_at <= to_date)
    if store_id:
        inv_stmt = inv_stmt.where(m.SalesInvoice.store_id == store_id)
    elif store_ids is not None:
        from app.reports import apply_store_scope

        inv_stmt = apply_store_scope(inv_stmt, m.SalesInvoice.store_id, None, list(store_ids))
    invoices = (await db.execute(inv_stmt)).scalars().all()

    output_schedule = []
    output_invoices = 0.0
    reverse_charge_tax = 0.0
    standard_outputs = 0.0
    zero_rated_outputs = 0.0
    exempt_outputs = 0.0

    def _bump_supply(cls: str, net: float) -> None:
        nonlocal standard_outputs, zero_rated_outputs, exempt_outputs
        kind = normalize_supply_class(cls)
        if kind == "zero_rated":
            zero_rated_outputs += net
        elif kind == "exempt":
            exempt_outputs += net
        else:
            standard_outputs += net

    for inv in invoices:
        tax = money_json(inv.tax_amount or 0)
        rc = money_json(getattr(inv, "reverse_charge_tax", 0) or 0)
        net = money_json(inv.subtotal or 0)
        output_invoices += tax
        reverse_charge_tax += rc
        items = (
            await db.execute(
                select(m.SalesInvoiceItem).where(
                    m.SalesInvoiceItem.tenant_id == tenant_id,
                    m.SalesInvoiceItem.sales_invoice_id == inv.id,
                )
            )
        ).scalars().all()
        if items:
            for item in items:
                line_net = money_json(getattr(item, "line_subtotal", None) or 0)
                if line_net <= 0:
                    # Legacy rows: approximate net from qty * price - discount
                    line_net = max(
                        money_json(item.quantity or 0) * money_json(item.unit_price or 0)
                        - money_json(item.discount or 0),
                        0,
                    )
                _bump_supply(getattr(item, "tax_supply_class", None) or "standard", line_net)
        else:
            _bump_supply("standard", net)
        output_schedule.append(
            {
                "schedule": "output_sales_invoices",
                "document_type": "sales_invoice",
                "document_number": inv.invoice_number,
                "document_id": inv.id,
                "document_date": inv.posted_at or inv.created_at,
                "net_amount": money_json(round(net, 2)),
                "tax_amount": money_json(round(tax, 2)),
                "reverse_charge_tax": money_json(round(rc, 2)),
                "gross_amount": money_json(round(money_json(inv.total_amount or 0), 2)),
                "party_id": inv.customer_id,
                "store_id": inv.store_id,
            }
        )

    if store_id or store_ids is not None:
        pos_stmt = (
            select(m.Transaction)
            .join(m.PosSession, m.PosSession.id == m.Transaction.session_id)
            .where(
                m.Transaction.tenant_id == tenant_id,
                m.Transaction.tx_type == "pos_sale",
            )
        )
        if store_id:
            pos_stmt = pos_stmt.where(m.PosSession.store_id == store_id)
        else:
            from app.reports import apply_store_scope

            pos_stmt = apply_store_scope(pos_stmt, m.PosSession.store_id, None, list(store_ids or []))
    else:
        pos_stmt = select(m.Transaction).where(
            m.Transaction.tenant_id == tenant_id,
            m.Transaction.tx_type == "pos_sale",
        )
    if from_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at >= from_date)
    if to_date:
        pos_stmt = pos_stmt.where(m.Transaction.created_at <= to_date)
    pos_sales = (await db.execute(pos_stmt)).scalars().all()
    output_pos = 0.0
    for tx in pos_sales:
        tax = money_json(tx.tax or 0)
        net = money_json(tx.subtotal or 0)
        output_pos += tax
        payload_items = list((tx.payload or {}).get("items") or [])
        if payload_items:
            for item in payload_items:
                if not isinstance(item, dict):
                    continue
                line_net = money_json(item.get("line_subtotal") or 0)
                _bump_supply(item.get("tax_supply_class") or "standard", line_net)
        else:
            _bump_supply("standard", net)
        output_schedule.append(
            {
                "schedule": "output_pos",
                "document_type": "pos_sale",
                "document_number": tx.reference,
                "document_id": tx.id,
                "document_date": tx.created_at,
                "net_amount": money_json(round(net, 2)),
                "tax_amount": money_json(round(tax, 2)),
                "reverse_charge_tax": money_json(0),
                "gross_amount": money_json(round(money_json(tx.total or 0), 2)),
                "party_id": tx.party_id,
                "store_id": store_id,
            }
        )
    from app.restaurant import _restaurant_company, posted_till_returns

    restaurant_company = await _restaurant_company(db, tenant_id)
    if restaurant_company:
        tax_returns = await posted_till_returns(
            db,
            tenant_id,
            start=from_date,
            end=to_date,
            inclusive_end=to_date is not None,
        )
        sale_ids = [ret.transaction_id for ret in tax_returns if ret.transaction_id]
        sale_store: dict[str, str | None] = {}
        if sale_ids and (store_id or store_ids is not None):
            sale_rows = (
                await db.execute(
                    select(m.Transaction.id, m.PosSession.store_id)
                    .outerjoin(m.PosSession, m.PosSession.id == m.Transaction.session_id)
                    .where(
                        m.Transaction.tenant_id == tenant_id,
                        m.Transaction.id.in_(sale_ids),
                    )
                )
            ).all()
            sale_store = {sale_id: row_store for sale_id, row_store in sale_rows}
        allowed_stores = set(store_ids) if store_ids is not None else None
        for ret in tax_returns:
            tax_back = money_json(ret.tax_amount or 0)
            net_back = money_json(ret.subtotal or 0)
            gross_back = money_json(ret.total_amount or 0)
            if tax_back <= 0 and net_back <= 0 and gross_back <= 0:
                continue
            if store_id or allowed_stores is not None:
                row_store = sale_store.get(ret.transaction_id)
                if store_id and row_store != store_id:
                    continue
                if allowed_stores is not None and row_store not in allowed_stores:
                    continue
            output_pos = money_json(round(output_pos - tax_back, 2))
            _bump_supply("standard", -net_back)
            for row in output_schedule:
                if row.get("document_type") == "pos_sale" and row.get("document_id") == ret.transaction_id:
                    row["tax_amount"] = money_json(round(money_json(row["tax_amount"]) - tax_back, 2))
                    row["net_amount"] = money_json(round(money_json(row["net_amount"]) - net_back, 2))
                    row["gross_amount"] = money_json(round(money_json(row["gross_amount"]) - gross_back, 2))
                    break
        from sqlalchemy import func

        from app.reports import apply_store_scope_or_unassigned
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
        bill_stmt = apply_store_scope_or_unassigned(
            bill_stmt,
            m.RestaurantOrder.store_id,
            store_id,
            list(store_ids) if store_ids is not None else None,
        )
        for order in (await db.execute(bill_stmt)).scalars().all():
            total = money_json(order.total_amount or 0)
            subtotal = money_json(order.subtotal or 0)
            _service, tax = bill_parts(subtotal, total, percent)
            net = money_json(round(total - tax, 2))
            output_invoices += tax
            _bump_supply("standard", net)
            output_schedule.append(
                {
                    "schedule": "output_sales_invoices",
                    "document_type": "table_bill",
                    "document_number": order.order_number,
                    "document_id": order.id,
                    "document_date": order.completed_at or order.created_at,
                    "net_amount": net,
                    "tax_amount": tax,
                    "reverse_charge_tax": money_json(0),
                    "gross_amount": total,
                    "party_id": None,
                    "store_id": order.store_id,
                }
            )
    # Hotel shop sales paid at the till, for a hotel only: no other desk reads this table.
    # A sale charged to a room reaches tax on the guest's invoice.
    from app import packages as packages_svc
    from app.reports import apply_store_scope_or_unassigned as _scope_shop

    company = await db.get(m.Tenant, tenant_id)
    if packages_svc.canonicalize_industry(getattr(company, "industry", None)) == "hotel":
        shop_stmt = select(m.HotelShopSale).where(
            m.HotelShopSale.tenant_id == tenant_id,
            m.HotelShopSale.status == "completed",
            m.HotelShopSale.payment_method != "room",
        )
        if from_date:
            shop_stmt = shop_stmt.where(m.HotelShopSale.created_at >= from_date)
        if to_date:
            shop_stmt = shop_stmt.where(m.HotelShopSale.created_at <= to_date)
        shop_stmt = _scope_shop(
            shop_stmt,
            m.HotelShopSale.store_id,
            store_id,
            list(store_ids) if store_ids is not None else None,
        )
        for sale in (await db.execute(shop_stmt)).scalars().all():
            total = money_json(sale.total or 0)
            tax = money_json(sale.tax or 0)
            net = money_json(round(total - tax, 2))
            output_invoices += tax
            _bump_supply("standard", net)
            output_schedule.append(
                {
                    "schedule": "output_sales_invoices",
                    "document_type": "hotel_shop_sale",
                    "document_number": sale.sale_number,
                    "document_id": sale.id,
                    "document_date": sale.created_at,
                    "net_amount": net,
                    "tax_amount": tax,
                    "reverse_charge_tax": money_json(0),
                    "gross_amount": total,
                    "party_id": None,
                    "store_id": sale.store_id,
                }
            )
    is_bakery = packages_svc.canonicalize_industry(getattr(company, "industry", None)) == "bakery"
    if is_bakery:
        # A sale counts on its own day, refunded or not; a refund is a credit on the day it happened,
        # so a return filed for one month never changes a month already filed.
        bakery_stmt = select(m.BakerySale).where(
            m.BakerySale.tenant_id == tenant_id,
            m.BakerySale.status.in_(("completed", "part_refunded", "refunded")),
        )
        if from_date:
            bakery_stmt = bakery_stmt.where(m.BakerySale.created_at >= from_date)
        if to_date:
            bakery_stmt = bakery_stmt.where(m.BakerySale.created_at <= to_date)
        for sale in (await db.execute(bakery_stmt)).scalars().all():
            total = money_json(sale.total or 0)
            tax = money_json(sale.tax or 0)
            net = money_json(round(total - tax, 2))
            output_invoices += tax
            _bump_supply("standard", net)
            output_schedule.append(
                {
                    "schedule": "output_sales_invoices",
                    "document_type": "bakery_sale",
                    "document_number": sale.sale_number,
                    "document_id": sale.id,
                    "document_date": sale.created_at,
                    "net_amount": net,
                    "tax_amount": tax,
                    "reverse_charge_tax": money_json(0),
                    "gross_amount": total,
                    "party_id": None,
                    "store_id": None,
                }
            )
        # Trade invoices count on their invoice day; a void is a credit on the day of the void.
        invoice_rows = []
        inv_stmt = select(m.BakeryInvoice).where(m.BakeryInvoice.tenant_id == tenant_id)
        if from_date:
            inv_stmt = inv_stmt.where(m.BakeryInvoice.invoice_date >= (from_date.date() if isinstance(from_date, datetime) else from_date))
        if to_date:
            inv_stmt = inv_stmt.where(m.BakeryInvoice.invoice_date <= (to_date.date() if isinstance(to_date, datetime) else to_date))
        for inv in (await db.execute(inv_stmt)).scalars().all():
            invoice_rows.append(("bakery_invoice", inv, inv.invoice_number, datetime.combine(inv.invoice_date, datetime.min.time()), 1))
        void_stmt = select(m.BakeryInvoice).where(m.BakeryInvoice.tenant_id == tenant_id, m.BakeryInvoice.status == "void")
        if from_date:
            void_stmt = void_stmt.where(m.BakeryInvoice.voided_at >= from_date)
        if to_date:
            void_stmt = void_stmt.where(m.BakeryInvoice.voided_at <= to_date)
        for inv in (await db.execute(void_stmt)).scalars().all():
            invoice_rows.append(("bakery_invoice_void", inv, inv.invoice_number, inv.voided_at, -1))
        for kind, inv, number, when, sign in invoice_rows:
            total = money_json(sign * float(inv.total or 0))
            tax = money_json(sign * float(inv.tax or 0))
            net = money_json(round(total - tax, 2))
            output_invoices += tax
            _bump_supply("standard", net)
            output_schedule.append(
                {
                    "schedule": "output_sales_invoices",
                    "document_type": kind,
                    "document_number": number,
                    "document_id": inv.id,
                    "document_date": when,
                    "net_amount": net,
                    "tax_amount": tax,
                    "reverse_charge_tax": money_json(0),
                    "gross_amount": total,
                    "party_id": None,
                    "store_id": None,
                }
            )
        refund_stmt = select(m.BakeryRefund).where(m.BakeryRefund.tenant_id == tenant_id)
        if from_date:
            refund_stmt = refund_stmt.where(m.BakeryRefund.created_at >= from_date)
        if to_date:
            refund_stmt = refund_stmt.where(m.BakeryRefund.created_at <= to_date)
        for refund in (await db.execute(refund_stmt)).scalars().all():
            total = money_json(-float(refund.total or 0))
            tax = money_json(-float(refund.tax or 0))
            net = money_json(round(total - tax, 2))
            output_invoices += tax
            _bump_supply("standard", net)
            output_schedule.append(
                {
                    "schedule": "output_sales_invoices",
                    "document_type": "bakery_refund",
                    "document_number": refund.refund_number,
                    "document_id": refund.id,
                    "document_date": refund.created_at,
                    "net_amount": net,
                    "tax_amount": tax,
                    "reverse_charge_tax": money_json(0),
                    "gross_amount": total,
                    "party_id": None,
                    "store_id": None,
                }
            )
    if packages_svc.canonicalize_industry(getattr(company, "industry", None)) == "fmcg":
        fmcg_stmt = select(m.FmcgOrder).where(m.FmcgOrder.tenant_id == tenant_id, m.FmcgOrder.status == "delivered")
        if from_date:
            fmcg_stmt = fmcg_stmt.where(m.FmcgOrder.delivered_at >= from_date)
        if to_date:
            fmcg_stmt = fmcg_stmt.where(m.FmcgOrder.delivered_at <= to_date)
        fmcg_rows = [("fmcg_order", o, o.order_number, o.delivered_at, 1) for o in (await db.execute(fmcg_stmt)).scalars().all()]
        back_stmt = select(m.FmcgReturn).where(m.FmcgReturn.tenant_id == tenant_id)
        if from_date:
            back_stmt = back_stmt.where(m.FmcgReturn.created_at >= from_date)
        if to_date:
            back_stmt = back_stmt.where(m.FmcgReturn.created_at <= to_date)
        fmcg_rows += [("fmcg_return", r, r.return_number, r.created_at, -1) for r in (await db.execute(back_stmt)).scalars().all()]
        for kind, doc, number, when, sign in fmcg_rows:
            total = money_json(sign * float(doc.total or 0))
            tax = money_json(sign * float(doc.tax or 0))
            net = money_json(round(total - tax, 2))
            output_invoices += tax
            _bump_supply("standard", net)
            output_schedule.append(
                {
                    "schedule": "output_sales_invoices",
                    "document_type": kind,
                    "document_number": number,
                    "document_id": doc.id,
                    "document_date": when,
                    "net_amount": net,
                    "tax_amount": tax,
                    "reverse_charge_tax": money_json(0),
                    "gross_amount": total,
                    "party_id": doc.customer_id,
                    "store_id": None,
                }
            )
    if packages_svc.canonicalize_industry(getattr(company, "industry", None)) == "gym":
        gym_stmt = select(m.GymMembership).where(m.GymMembership.tenant_id == tenant_id)
        if from_date:
            gym_stmt = gym_stmt.where(m.GymMembership.created_at >= from_date)
        if to_date:
            gym_stmt = gym_stmt.where(m.GymMembership.created_at <= to_date)
        for sold in (await db.execute(gym_stmt)).scalars().all():
            total = money_json(float(sold.total or 0) - float(sold.refunded or 0))
            tax = money_json(float(sold.tax or 0) - float(sold.refund_tax or 0))
            net = money_json(round(total - tax, 2))
            output_invoices += tax
            _bump_supply("standard", net)
            output_schedule.append(
                {
                    "schedule": "output_sales_invoices",
                    "document_type": "gym_membership",
                    "document_number": sold.membership_number,
                    "document_id": sold.id,
                    "document_date": sold.created_at,
                    "net_amount": net,
                    "tax_amount": tax,
                    "reverse_charge_tax": money_json(0),
                    "gross_amount": total,
                    "party_id": None,
                    "store_id": None,
                }
            )
    taxable_outputs = standard_outputs

    # Prefer approved purchase invoices for input tax; fall back to POs.
    pi_stmt = select(m.PurchaseInvoice).where(
        m.PurchaseInvoice.tenant_id == tenant_id,
        m.PurchaseInvoice.status.in_(["unpaid", "partial", "paid", "overdue"]),
    )
    if from_date:
        pi_stmt = pi_stmt.where(m.PurchaseInvoice.invoice_date >= from_date)
    if to_date:
        pi_stmt = pi_stmt.where(m.PurchaseInvoice.invoice_date <= to_date)
    if scoped:
        if not warehouse_ids:
            pi_stmt = pi_stmt.where(m.PurchaseInvoice.id == None)  # noqa: E711
        else:
            pi_stmt = (
                pi_stmt.outerjoin(
                    m.PurchaseOrder,
                    m.PurchaseOrder.id == m.PurchaseInvoice.purchase_order_id,
                )
                .outerjoin(
                    m.GoodsReceipt,
                    m.GoodsReceipt.id == m.PurchaseInvoice.goods_receipt_id,
                )
                .where(
                    or_(
                        m.PurchaseOrder.warehouse_id.in_(warehouse_ids),
                        m.GoodsReceipt.warehouse_id.in_(warehouse_ids),
                    )
                )
            )
    purchase_invoices = (await db.execute(pi_stmt)).scalars().all()

    input_schedule = []
    input_tax = 0.0
    taxable_inputs = 0.0
    purchase_reverse_charge = 0.0
    input_source = "purchase_invoices"
    if purchase_invoices:
        for inv in purchase_invoices:
            tax = money_json(inv.tax_amount or 0)
            rc = money_json(getattr(inv, "reverse_charge_tax", 0) or 0)
            net = money_json(inv.subtotal or 0)
            # Supplier-charged input + self-assessed RC input (claimable).
            input_tax += tax + rc
            purchase_reverse_charge += rc
            taxable_inputs += net
            input_schedule.append(
                {
                    "schedule": "input_purchase_invoices",
                    "document_type": "purchase_invoice",
                    "document_number": inv.invoice_number,
                    "document_id": inv.id,
                    "document_date": inv.invoice_date or inv.created_at,
                    "supplier_invoice_number": inv.supplier_invoice_number,
                    "net_amount": money_json(round(net, 2)),
                    "tax_amount": money_json(round(tax, 2)),
                    "reverse_charge_tax": money_json(round(rc, 2)),
                    "is_reverse_charge": bool(getattr(inv, "is_reverse_charge", False)),
                    "gross_amount": money_json(round(money_json(inv.total_amount or 0), 2)),
                    "party_id": inv.supplier_id,
                }
            )
    else:
        input_source = "purchase_orders"
        po_stmt = select(m.PurchaseOrder).where(
            m.PurchaseOrder.tenant_id == tenant_id,
            # Only goods that have arrived can be claimed: an order merely sent to a supplier cannot.
            m.PurchaseOrder.status.in_(["received", "partially_received"]),
        )
        if from_date:
            po_stmt = po_stmt.where(m.PurchaseOrder.created_at >= from_date)
        if to_date:
            po_stmt = po_stmt.where(m.PurchaseOrder.created_at <= to_date)
        if scoped:
            if not warehouse_ids:
                po_stmt = po_stmt.where(m.PurchaseOrder.id == None)  # noqa: E711
            else:
                po_stmt = po_stmt.where(m.PurchaseOrder.warehouse_id.in_(warehouse_ids))
        orders = (await db.execute(po_stmt)).scalars().all()
        shares = await _received_shares(db, [po.id for po in orders if po.status == "partially_received"])
        for po in orders:
            net_share, tax_share = shares.get(po.id, (1.0, 1.0))
            tax = money_json(round(float(po.tax_amount or 0) * tax_share, 2))
            net = money_json(round(float(po.subtotal or 0) * net_share, 2))
            if po.status == "received":
                gross = money_json(round(money_json(po.total_amount or 0), 2))
            else:
                gross = money_json(round(net + tax, 2))
            input_tax += tax
            taxable_inputs += net
            input_schedule.append(
                {
                    "schedule": "input_purchase_orders",
                    "document_type": "purchase_order",
                    "document_number": po.po_number,
                    "document_id": po.id,
                    "document_date": po.created_at,
                    "net_amount": money_json(round(net, 2)),
                    "tax_amount": money_json(round(tax, 2)),
                    "gross_amount": gross,
                    "party_id": po.supplier_id,
                }
            )

    if is_bakery:
        # VAT on what the bakery bought (ingredients, items) and on its bills (gas, repairs...).
        receipt_stmt = select(m.BakeryStockReceipt).where(
            m.BakeryStockReceipt.tenant_id == tenant_id, m.BakeryStockReceipt.tax > 0
        )
        if from_date:
            receipt_stmt = receipt_stmt.where(m.BakeryStockReceipt.created_at >= from_date)
        if to_date:
            receipt_stmt = receipt_stmt.where(m.BakeryStockReceipt.created_at <= to_date)
        for r in (await db.execute(receipt_stmt)).scalars().all():
            tax = money_json(r.tax or 0)
            net = money_json(r.total or 0)
            input_tax += tax
            taxable_inputs += net
            input_schedule.append(
                {
                    "schedule": "input_purchase_invoices",
                    "document_type": "bakery_receipt",
                    "document_number": r.receipt_number,
                    "document_id": r.id,
                    "document_date": r.created_at,
                    "supplier_invoice_number": None,
                    "net_amount": money_json(round(net, 2)),
                    "tax_amount": money_json(round(tax, 2)),
                    "reverse_charge_tax": money_json(0),
                    "is_reverse_charge": False,
                    "gross_amount": money_json(round(net + tax, 2)),
                    "party_id": None,
                }
            )
        expense_stmt = select(m.BakeryExpense).where(m.BakeryExpense.tenant_id == tenant_id, m.BakeryExpense.tax > 0)
        if from_date:
            expense_stmt = expense_stmt.where(m.BakeryExpense.spent_on >= (from_date.date() if isinstance(from_date, datetime) else from_date))
        if to_date:
            expense_stmt = expense_stmt.where(m.BakeryExpense.spent_on <= (to_date.date() if isinstance(to_date, datetime) else to_date))
        for e in (await db.execute(expense_stmt)).scalars().all():
            tax = money_json(e.tax or 0)
            gross = money_json(e.amount or 0)
            net = money_json(round(gross - tax, 2))
            input_tax += tax
            taxable_inputs += net
            input_schedule.append(
                {
                    "schedule": "input_purchase_invoices",
                    "document_type": "bakery_expense",
                    "document_number": e.expense_number,
                    "document_id": e.id,
                    "document_date": datetime.combine(e.spent_on, datetime.min.time()),
                    "supplier_invoice_number": None,
                    "net_amount": net,
                    "tax_amount": money_json(round(tax, 2)),
                    "reverse_charge_tax": money_json(0),
                    "is_reverse_charge": False,
                    "gross_amount": gross,
                    "party_id": None,
                }
            )

    purchase_reverse_charge = money_json(round(purchase_reverse_charge, 2))
    # Sales RC is seller memo; purchase RC is buyer self-assess (also claimable input).
    reverse_charge_tax = money_json(round(reverse_charge_tax + purchase_reverse_charge, 2))
    # Include purchase RC in output tax so self-assess + matching input nets to zero.
    output_tax = money_json(round(output_invoices + output_pos + purchase_reverse_charge, 2))
    input_tax = money_json(round(input_tax, 2))
    net = money_json(round(output_tax - input_tax, 2))
    taxable_outputs = money_json(round(taxable_outputs, 2))
    zero_rated_outputs = money_json(round(zero_rated_outputs, 2))
    exempt_outputs = money_json(round(exempt_outputs, 2))
    taxable_inputs = money_json(round(taxable_inputs, 2))

    filing_boxes = [
        {
            "box": "1",
            "code": "taxable_outputs_net",
            "label": "Standard-rated taxable outputs (net)",
            "amount": money_json(taxable_outputs),
        },
        {
            "box": "1a",
            "code": "zero_rated_outputs_net",
            "label": "Zero-rated outputs (net)",
            "amount": money_json(zero_rated_outputs),
        },
        {
            "box": "1b",
            "code": "exempt_outputs_net",
            "label": "Exempt outputs (net)",
            "amount": money_json(exempt_outputs),
        },
        {
            "box": "2",
            "code": "output_tax",
            "label": "Output tax due",
            "amount": money_json(output_tax),
        },
        {
            "box": "2a",
            "code": "reverse_charge_tax",
            "label": "Reverse charge (memo / self-assess)",
            "amount": money_json(reverse_charge_tax),
        },
        {
            "box": "3",
            "code": "taxable_inputs_net",
            "label": "Taxable inputs (net)",
            "amount": money_json(taxable_inputs),
        },
        {
            "box": "4",
            "code": "input_tax",
            "label": "Input tax claimable",
            "amount": money_json(input_tax),
        },
        {
            "box": "5",
            "code": "net_tax_payable",
            "label": "Net tax payable/(refundable)",
            "amount": money_json(net),
        },
    ]

    period = {
        "from_date": from_date.isoformat() if isinstance(from_date, datetime) else from_date,
        "to_date": to_date.isoformat() if isinstance(to_date, datetime) else to_date,
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }

    # Apply money_json on schedule rows returned to clients.
    for row in output_schedule:
        for key in ("net_amount", "tax_amount", "reverse_charge_tax", "gross_amount"):
            if key in row:
                row[key] = money_json(row[key])
    for row in input_schedule:
        for key in ("net_amount", "tax_amount", "reverse_charge_tax", "gross_amount"):
            if key in row:
                row[key] = money_json(row[key])

    return {
        "period": period,
        "from_date": from_date,
        "to_date": to_date,
        "store_id": store_id,
        "store_name": store_name,
        "output_tax": money_json(output_tax),
        "output_tax_invoices": money_json(round(output_invoices, 2)),
        "output_tax_pos": money_json(round(output_pos, 2)),
        "reverse_charge_tax": money_json(reverse_charge_tax),
        "input_tax": money_json(input_tax),
        "input_tax_source": input_source,
        "net_tax_payable": money_json(net),
        "invoice_count": len(invoices),
        "pos_sale_count": len(pos_sales),
        "returns_note": (
            "A restaurant till return comes off this till tax. The original receipt stays on the till report."
            if restaurant_company
            else "Posted returns are listed on Sales returns and are not subtracted here."
        ),
        "purchase_count": len(input_schedule),
        "purchase_order_count": len(input_schedule) if input_source == "purchase_orders" else 0,
        "filing_boxes": {
            "taxable_outputs_net": money_json(taxable_outputs),
            "zero_rated_outputs_net": money_json(zero_rated_outputs),
            "exempt_outputs_net": money_json(exempt_outputs),
            "output_tax": money_json(output_tax),
            "reverse_charge_tax": money_json(reverse_charge_tax),
            "taxable_inputs_net": money_json(taxable_inputs),
            "input_tax": money_json(input_tax),
            "net_tax_payable": money_json(net),
            "boxes": filing_boxes,
        },
        "schedules": {
            "output": output_schedule,
            "input": input_schedule,
        },
        "lines": [
            *[
                {
                    "section": "filing_box",
                    "box": b["box"],
                    "code": b["code"],
                    "label": b["label"],
                    "amount": b["amount"],
                }
                for b in filing_boxes
            ],
            *output_schedule,
            *input_schedule,
        ],
    }
