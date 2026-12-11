"""Global search: one box over products, customers, suppliers and sales invoices.

Each group is returned only when the caller passes that module's own read permission (the same
dependency the module's routes use, so package, industry and role gates all apply). Everything is
filtered by tenant; invoices also follow the caller's record scope.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.db import get_db
from app.honesty import money_json
from app.rbac import apply_created_by_scope
from app.security import current_claims, require_permission

router = APIRouter(prefix="/search", tags=["search"])
PER_GROUP = 6


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


def _like(q: str) -> str:
    safe = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{safe}%"


async def _allowed(module: str, request: Request, claims: dict, db: AsyncSession) -> bool:
    try:
        await require_permission(module, "read")(request, claims, db)
        return True
    except HTTPException:
        return False


@router.get("")
async def global_search(
    request: Request,
    q: Annotated[str, Query(min_length=2, max_length=80)],
    claims: dict = Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    term = q.strip()
    if len(term) < 2 or "://" in term:
        raise HTTPException(status_code=422, detail="Type at least two letters or digits")
    tid = claims["tenant_id"]
    pat = _like(term)
    groups: list[dict] = []

    if await _allowed("inventory", request, claims, db):
        rows = (
            await db.execute(
                select(m.Product)
                .where(
                    m.Product.tenant_id == tid,
                    or_(
                        m.Product.name.ilike(pat, escape="\\"),
                        m.Product.sku.ilike(pat, escape="\\"),
                        m.Product.barcode == term,
                    ),
                )
                .order_by(m.Product.name)
                .limit(PER_GROUP)
            )
        ).scalars()
        items = [
            {
                "id": p.id,
                "title": p.name,
                "subtitle": f"{p.sku} · stock {money_json(p.stock_qty or 0)}",
                "href": "/inventory",
            }
            for p in rows
        ]
        if items:
            groups.append({"key": "products", "label": "Products", "items": items})

    for module, kind, label, href in (
        ("sales", "customer", "Customers", "/sales"),
        ("purchasing", "supplier", "Suppliers", "/purchasing"),
    ):
        if not await _allowed(module, request, claims, db):
            continue
        rows = (
            await db.execute(
                select(m.Party)
                .where(
                    m.Party.tenant_id == tid,
                    m.Party.kind == kind,
                    or_(
                        m.Party.name.ilike(pat, escape="\\"),
                        m.Party.phone.ilike(pat, escape="\\"),
                        m.Party.code.ilike(pat, escape="\\"),
                    ),
                )
                .order_by(m.Party.name)
                .limit(PER_GROUP)
            )
        ).scalars()
        items = [
            {"id": p.id, "title": p.name, "subtitle": p.phone or p.code or p.status, "href": href}
            for p in rows
        ]
        if items:
            groups.append({"key": kind + "s", "label": label, "items": items})

    if await _allowed("sales", request, claims, db):
        stmt = (
            select(m.SalesInvoice)
            .where(m.SalesInvoice.tenant_id == tid, m.SalesInvoice.invoice_number.ilike(pat, escape="\\"))
            .order_by(m.SalesInvoice.created_at.desc())
            .limit(PER_GROUP)
        )
        stmt = apply_created_by_scope(stmt, m.SalesInvoice, claims)
        rows = (await db.execute(stmt)).scalars()
        items = [
            {
                "id": i.id,
                "title": i.invoice_number,
                "subtitle": f"{i.status} · {money_json(i.total_amount or 0)}",
                "href": "/sales",
            }
            for i in rows
        ]
        if items:
            groups.append({"key": "invoices", "label": "Sales invoices", "items": items})

    return _env({"q": term, "groups": groups})
