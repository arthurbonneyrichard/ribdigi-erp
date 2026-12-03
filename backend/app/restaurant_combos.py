"""Set meals (combos): several dishes sold together at one price.

A combo is not a dish of its own. Putting one on a bill adds its real dishes, with the set price
shared between them in proportion to their menu prices, so kitchen and bar tickets, recipes, stock,
tax, refunds and reports work as they do for any dish. Each of those lines carries a tag naming the
set it belongs to, and the set is removed or moved to another bill as one.

Definitions live with the company (like happy hours): ``tenants.document_numbering``.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json, require_honest_narrative

COMBO_KEY = "restaurant_combos"
MAX_COMBOS = 100
MAX_DISHES = 12
MAX_SETS_PER_LINE = 100

# [[combo:<line id>:<group id>:<set name>]] in the order notes.
COMBO_RE = re.compile(r"\[\[combo:([0-9a-fA-F-]{36}):([0-9a-fA-F-]{36}):([^\]\n:]{1,60})\]\]")


def _stored(tenant: m.Tenant | None) -> list[dict]:
    raw = tenant.document_numbering if tenant is not None and isinstance(tenant.document_numbering, dict) else {}
    rows = raw.get(COMBO_KEY)
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


# ---------------------------------------------------------------- tags on a bill


def combo_for_line(notes: str | None, line_id: str) -> tuple[str, str] | None:
    """(group id, set name) when this line is part of a set."""
    wanted = str(line_id).lower()
    for match in COMBO_RE.finditer(notes or ""):
        if match.group(1).lower() == wanted:
            return match.group(2), match.group(3)
    return None


def write_line_combo(notes: str | None, line_id: str, group_id: str, name: str) -> str:
    token = f"[[combo:{line_id}:{group_id}:{name}]]"
    return f"{notes}\n{token}".strip() if notes else token


def drop_line_combo(notes: str | None, line_id: str) -> str | None:
    wanted = str(line_id).lower()
    text = COMBO_RE.sub(lambda m_: "" if m_.group(1).lower() == wanted else m_.group(0), notes or "").strip()
    return text or None


def whole_sets(notes: str | None, line_ids) -> list[str]:
    """The given lines plus every other line of any set they belong to, in the order first asked."""
    tags = [(x.group(1), x.group(2)) for x in COMBO_RE.finditer(notes or "")]
    group_of = {line.lower(): group for line, group in tags}
    out: list[str] = []
    for line_id in line_ids:
        group = group_of.get(str(line_id).lower())
        members = [line for line, g in tags if g == group] if group else [str(line_id)]
        out.extend(x for x in members if x not in out)
    return out


def refuse_single_dish_change(notes: str | None, line_id: str) -> None:
    found = combo_for_line(notes, line_id)
    if found:
        raise HTTPException(
            status_code=409,
            detail=f"This dish is part of {found[1]}. Remove the set and add it again to change it.",
        )


# ---------------------------------------------------------------- putting a set on a bill


def _cents(value) -> int:
    return int((Decimal(str(value or 0)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def share_price(price_cents: int, dishes: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """Split one set's price over its dishes.

    ``dishes`` is (product id, how many, menu price in cents). Returns (product id, how many,
    price each in cents) rows that add up to exactly ``price_cents``; a dish is given two rows
    when its units cannot all carry the same price to the cent.
    """
    units: list[list] = []  # [dish index, price in cents], one per unit
    total_weight = sum(count * cents for _, count, cents in dishes)
    total_units = sum(count for _, count, _ in dishes)
    for index, (_, count, cents) in enumerate(dishes):
        share = price_cents * count * cents // total_weight if total_weight else price_cents * count // total_units
        units.extend([index, share // count] for _ in range(count))
    left = price_cents - sum(cents for _, cents in units)
    for turn in range(left):
        units[turn % len(units)][1] += 1
    rows: dict[tuple[int, int], int] = {}
    for index, cents in units:
        rows[(index, cents)] = rows.get((index, cents), 0) + 1
    return [(dishes[index][0], count, cents) for (index, cents), count in sorted(rows.items())]


async def expand_lines(db: AsyncSession, tenant_id: str, lines) -> list[tuple[object, tuple[str, str] | None]]:
    """Turn each set among ``lines`` into its dishes. Other lines come back untouched."""
    tenant = await db.get(m.Tenant, tenant_id)
    combos = {c["id"]: c for c in _stored(tenant)}
    out: list[tuple[object, tuple[str, str] | None]] = []
    for line in lines or []:
        combo = combos.get(str(line.product_id))
        if combo is None:
            out.append((line, None))
            continue
        if not combo.get("active", True):
            raise HTTPException(status_code=422, detail=f"{combo['name']} is not on the menu now.")
        sets = float(line.quantity or 0)
        if sets < 1 or sets > MAX_SETS_PER_LINE or sets != int(sets):
            raise HTTPException(status_code=422, detail="Set meals are sold whole: 1, 2, 3 and so on.")
        if list(getattr(line, "modifier_ids", None) or []):
            raise HTTPException(status_code=422, detail="Add extras to a dish after the set is on the bill.")
        dishes = []
        for item in combo["items"]:
            product = await db.get(m.Product, item["product_id"])
            if product is None or product.tenant_id != tenant_id or not product.is_active:
                raise HTTPException(status_code=422, detail=f"A dish in {combo['name']} is no longer on the menu.")
            dishes.append((product.id, int(item["quantity"]), _cents(product.selling_price)))
        group = m.uid()
        for product_id, count, cents in share_price(_cents(combo["price"]), dishes):
            part = SimpleNamespace(
                product_id=product_id,
                quantity=Decimal(count * int(sets)),
                unit_price=Decimal(cents) / 100,
                modifier_ids=[],
                course=getattr(line, "course", None),
                note=getattr(line, "note", None),
                hold=getattr(line, "hold", None),
                seat=getattr(line, "seat", None),
                spice=None,
                doneness=None,
            )
            out.append((part, (group, combo["name"])))
    return out


# ---------------------------------------------------------------- definitions


async def clean_combos(db: AsyncSession, tenant_id: str, rows: list[dict]) -> list[dict]:
    if len(rows) > MAX_COMBOS:
        raise HTTPException(status_code=422, detail=f"Keep to {MAX_COMBOS} set meals.")
    wanted = {str(i["product_id"]) for r in rows for i in r.get("items") or []}
    products = {}
    if wanted:
        found = await db.execute(
            select(m.Product).where(m.Product.tenant_id == tenant_id, m.Product.id.in_(wanted))
        )
        products = {p.id: p for p in found.scalars()}
    from app.restaurant import _require_sellable_menu_item

    out: list[dict] = []
    names: set[str] = set()
    ids: set[str] = set()
    for row in rows:
        name = require_honest_narrative(row.get("name"), label="Set name", max_length=60)
        if "]" in name or ":" in name or "\n" in name:
            raise HTTPException(status_code=422, detail="Use a plain set name, without ] or :")
        if name.casefold() in names:
            raise HTTPException(status_code=422, detail=f"There are two sets called {name}.")
        names.add(name.casefold())
        items: dict[str, int] = {}
        for item in row.get("items") or []:
            product = products.get(str(item["product_id"]))
            if product is None or not product.is_active:
                raise HTTPException(status_code=422, detail=f"Choose dishes that are on the menu for {name}.")
            await _require_sellable_menu_item(db, tenant_id, product)
            items[product.id] = items.get(product.id, 0) + int(item["quantity"])
        if sum(items.values()) < 2:
            raise HTTPException(status_code=422, detail=f"{name} needs at least two dishes.")
        if len(items) > MAX_DISHES or any(n > 20 for n in items.values()):
            raise HTTPException(status_code=422, detail=f"{name} has too many dishes.")
        price = money_json(round(float(row.get("price") or 0), 2))
        if price <= 0:
            raise HTTPException(status_code=422, detail=f"Give {name} a price.")
        combo_id = str(row.get("id") or "") or m.uid()
        if combo_id in ids or combo_id in products or await db.get(m.Product, combo_id) is not None:
            combo_id = m.uid()
        ids.add(combo_id)
        out.append({
            "id": combo_id, "name": name, "price": price, "active": bool(row.get("active", True)),
            "items": [{"product_id": pid, "quantity": n} for pid, n in items.items()],
        })
    return out


async def list_combos(db: AsyncSession, tenant_id: str) -> dict:
    from app.restaurant import _stored_sold_out

    tenant = await db.get(m.Tenant, tenant_id)
    rows = _stored(tenant)
    wanted = {i["product_id"] for r in rows for i in r.get("items") or []}
    products = {}
    if wanted:
        found = await db.execute(
            select(m.Product).where(m.Product.tenant_id == tenant_id, m.Product.id.in_(wanted))
        )
        products = {p.id: p for p in found.scalars()}
    sold_out = set(_stored_sold_out(tenant))
    combos = []
    for row in rows:
        items = []
        for item in row.get("items") or []:
            product = products.get(item["product_id"])
            items.append({
                "product_id": item["product_id"],
                "quantity": item["quantity"],
                "name": product.name if product else "Removed dish",
                "price": money_json(product.selling_price or 0) if product else 0,
                "unavailable": product is None or not product.is_active or product.id in sold_out,
            })
        separate = money_json(round(sum(i["price"] * i["quantity"] for i in items), 2))
        combos.append({
            **row,
            "items": items,
            "separate_price": separate,
            "available": bool(row.get("active", True)) and not any(i["unavailable"] for i in items),
        })
    return {"combos": combos}


async def save_combos(db: AsyncSession, tenant_id: str, rows: list[dict]) -> dict:
    tenant = await db.get(m.Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Company not found")
    cleaned = await clean_combos(db, tenant_id, rows)
    data = dict(tenant.document_numbering) if isinstance(tenant.document_numbering, dict) else {}
    data[COMBO_KEY] = cleaned
    tenant.document_numbering = data
    await db.flush()
    return await list_combos(db, tenant_id)
