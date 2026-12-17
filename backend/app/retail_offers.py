"""Retail till offers: "buy 2 get 1 free" and bundles ("these together for one price").

The server works out the saving when a sale is rung and stores it as an ordinary line discount, so
receipts, tax, reports and refunds need nothing new. The till asks for the same figures first, so
the customer sees the price before paying. Offers live with the company in
``tenants.document_numbering``.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json, require_honest_narrative

OFFERS_KEY = "retail_offers"
MAX_OFFERS = 100
MAX_PRODUCTS = 10


def _stored(tenant: m.Tenant | None) -> list[dict]:
    raw = tenant.document_numbering if tenant is not None and isinstance(tenant.document_numbering, dict) else {}
    rows = raw.get(OFFERS_KEY)
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _today(tenant: m.Tenant | None) -> date:
    try:
        zone = ZoneInfo(getattr(tenant, "timezone", None) or "Africa/Accra")
    except Exception:  # noqa: BLE001
        zone = ZoneInfo("Africa/Accra")
    return datetime.now(zone).date()


def running(offers: list[dict], today: date) -> list[dict]:
    day = today.isoformat()
    return [
        o for o in offers
        if o.get("active", True) and (not o.get("starts") or o["starts"] <= day) and (not o.get("ends") or day <= o["ends"])
    ]


# ---------------------------------------------------------------- the arithmetic


def _cents(value) -> int:
    return int((Decimal(str(value or 0)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _spread(saving: int, values: dict[int, int]) -> dict[int, int]:
    """Share a saving over lines in proportion to what each put in; the last takes the odd cents."""
    total = sum(values.values())
    out: dict[int, int] = {}
    left = saving
    keys = sorted(values)
    for key in keys[:-1]:
        out[key] = saving * values[key] // total
        left -= out[key]
    out[keys[-1]] = left
    return out


def _one_offer(offer: dict, lines: list[dict], used: set[int]) -> dict[int, int]:
    """The cents this offer would take off each line it can still use. Whole units only."""
    free_lines = [
        (index, line) for index, line in enumerate(lines)
        if index not in used and line["quantity"] == int(line["quantity"]) and line["unit_cents"] > 0
    ]
    if offer["type"] == "buy_get":
        mine = [(i, ln) for i, ln in free_lines if ln["product_id"] == offer["product_id"]]
        units = sum(int(ln["quantity"]) for _, ln in mine)
        free = units // (offer["buy"] + offer["free"]) * offer["free"]
        out: dict[int, int] = {}
        for index, line in sorted(mine, key=lambda x: x[1]["unit_cents"]):  # the cheapest units are free
            take = min(free, int(line["quantity"]))
            if take:
                out[index] = take * line["unit_cents"]
                free -= take
        if out:
            # Every line that made up the offer is used, not only the ones that got the free units.
            for index, _ in mine:
                out.setdefault(index, 0)
        return out
    by_product: dict[str, list[tuple[int, dict]]] = {}
    for index, line in free_lines:
        by_product.setdefault(line["product_id"], []).append((index, line))
    sets = min(
        sum(int(ln["quantity"]) for _, ln in by_product.get(item["product_id"], [])) // item["quantity"]
        for item in offer["items"]
    )
    if sets < 1:
        return {}
    taken: dict[int, int] = {}
    for item in offer["items"]:
        need = item["quantity"] * sets
        for index, line in sorted(by_product[item["product_id"]], key=lambda x: -x[1]["unit_cents"]):
            take = min(need, int(line["quantity"]))
            if take:
                taken[index] = taken.get(index, 0) + take * line["unit_cents"]
                need -= take
    saving = sum(taken.values()) - sets * _cents(offer["price"])
    return _spread(saving, taken) if saving > 0 else {}


def work_out(offers: list[dict], lines: list[dict]) -> dict[int, tuple[float, str]]:
    """``lines``: product_id, quantity, unit_price, locked (already discounted by hand).

    Returns line index -> (saving, offer name). A line takes part in one offer; the offer that
    saves the most is applied first.
    """
    work = [
        {"product_id": ln["product_id"], "quantity": float(ln["quantity"]), "unit_cents": _cents(ln["unit_price"])}
        for ln in lines
    ]
    used = {i for i, ln in enumerate(lines) if ln.get("locked")}
    result: dict[int, tuple[float, str]] = {}
    left = list(offers)
    while left:
        best = max(((sum(found.values()), n, found) for n, found in enumerate(_one_offer(o, work, used) for o in left)),
                   key=lambda x: (x[0], -x[1]))
        saving, index, found = best
        if saving <= 0:
            break
        offer = left.pop(index)
        for line_index, cents in found.items():
            used.add(line_index)
            if cents > 0:
                result[line_index] = (cents / 100, offer["name"])
    return result


async def sale_savings(db: AsyncSession, tenant_id: str, items: list[dict], *, customer_id: str | None) -> dict[int, tuple[float, str]]:
    """Savings for sale lines as the till sends them, at today's prices."""
    tenant = await db.get(m.Tenant, tenant_id)
    from app import entitlements

    # Offers left over from a higher package stop applying; the sale itself always goes through.
    if not await entitlements.allowed_for(db, tenant, "promotions"):
        return {}
    offers = running(_stored(tenant), _today(tenant))
    if not offers:
        return {}
    from app.catalog import resolve_sale_line

    lines = []
    for item in items:
        product, _variant, unit_price = await resolve_sale_line(db, tenant_id, dict(item), customer_id=customer_id)
        entered_unit = item.get("unit_id")
        lines.append({
            "product_id": product.id,
            "quantity": item["quantity"],
            "unit_price": unit_price,
            # A hand discount wins, and a line sold in another unit (a carton) is not counted in singles.
            "locked": float(item.get("discount") or 0) > 0 or float(item.get("discount_percent") or 0) > 0
            or bool(entered_unit and entered_unit != product.unit_id),
        })
    return work_out(offers, lines)


# ---------------------------------------------------------------- definitions


def _day(value, label: str) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{label} must be a date") from None


async def list_offers(db: AsyncSession, tenant_id: str) -> dict:
    tenant = await db.get(m.Tenant, tenant_id)
    offers = _stored(tenant)
    live = {o["id"] for o in running(offers, _today(tenant))}
    return {"offers": [{**o, "running": o.get("id") in live} for o in offers]}


async def save_offers(db: AsyncSession, tenant_id: str, rows: list[dict]) -> dict:
    if len(rows) > MAX_OFFERS:
        raise HTTPException(status_code=422, detail=f"Keep to {MAX_OFFERS} offers.")
    tenant = await db.get(m.Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Company not found")
    wanted = {str(r.get("product_id")) for r in rows if r.get("product_id")}
    wanted |= {str(i["product_id"]) for r in rows for i in r.get("items") or []}
    products = {}
    if wanted:
        found = await db.execute(select(m.Product).where(m.Product.tenant_id == tenant_id, m.Product.id.in_(wanted)))
        products = {p.id: p for p in found.scalars()}
    out: list[dict] = []
    ids: set[str] = set()
    for row in rows:
        name = require_honest_narrative(row.get("name"), label="Offer name", max_length=60)
        offer_id = str(row.get("id") or "")
        if not offer_id or offer_id in ids:
            offer_id = m.uid()
        ids.add(offer_id)
        starts, ends = _day(row.get("starts"), "Start"), _day(row.get("ends"), "End")
        if starts and ends and ends < starts:
            raise HTTPException(status_code=422, detail=f"{name} ends before it starts.")
        clean = {
            "id": offer_id, "name": name, "type": row.get("type"), "active": bool(row.get("active", True)),
            "starts": starts, "ends": ends,
        }
        if row.get("type") == "buy_get":
            product = products.get(str(row.get("product_id")))
            buy, free = int(row.get("buy") or 0), int(row.get("free") or 0)
            if product is None:
                raise HTTPException(status_code=422, detail=f"Choose the product for {name}.")
            if not (1 <= buy <= 100 and 1 <= free <= 100):
                raise HTTPException(status_code=422, detail=f"{name}: say how many to buy and how many are free.")
            clean.update(product_id=product.id, buy=buy, free=free)
        elif row.get("type") == "bundle":
            items: dict[str, int] = {}
            for item in row.get("items") or []:
                if str(item["product_id"]) not in products:
                    raise HTTPException(status_code=422, detail=f"Choose the products in {name}.")
                items[str(item["product_id"])] = items.get(str(item["product_id"]), 0) + int(item["quantity"])
            if sum(items.values()) < 2 or len(items) > MAX_PRODUCTS:
                raise HTTPException(status_code=422, detail=f"{name} needs 2 or more items.")
            price = money_json(round(float(row.get("price") or 0), 2))
            normal = sum(float(products[pid].selling_price or 0) * n for pid, n in items.items())
            if price <= 0 or price >= round(normal, 2):
                raise HTTPException(
                    status_code=422,
                    detail=f"{name}: the bundle price must be more than zero and less than {normal:.2f}, the normal price.",
                )
            clean.update(price=price, items=[{"product_id": pid, "quantity": n} for pid, n in items.items()])
        else:
            raise HTTPException(status_code=422, detail="Choose buy-and-get-free or bundle.")
        out.append(clean)
    data = dict(tenant.document_numbering) if isinstance(tenant.document_numbering, dict) else {}
    data[OFFERS_KEY] = out
    tenant.document_numbering = data
    await db.flush()
    return await list_offers(db, tenant_id)
