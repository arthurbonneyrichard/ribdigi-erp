"""Bakery production orders. Same gate as baking: bakers, managers and owners."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import bakery_api as bapi
from app import bakery_production as svc
from app.db import get_db
from app.schemas import IsoDateQueryValue, NonNegativeMoneyValue, UuidIdValue
from app.security import require_permission

router = APIRouter(prefix="/bakery/production", tags=["bakery"], dependencies=[Depends(bapi._till_context)])

Qty = Annotated[float, Field(gt=0, le=100000, allow_inf_nan=False)]
Text = Annotated[str, Field(min_length=1, max_length=500)]
_MONEY_KEYS = ("labour_cost", "ingredient_cost", "full_unit_cost", "selling_price")


def _view(claims: dict, data):
    """Bakers see what to bake and how it went, not what it cost."""
    if bapi._sees_money(claims):
        return data
    rows = data if isinstance(data, list) else [data]
    for row in rows:
        for key in _MONEY_KEYS:
            row.pop(key, None)
        for need in row.get("needs", []) or []:
            need.pop("cost", None)
    return data


class PlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe_id: UuidIdValue
    batches: Qty = 1
    planned_date: IsoDateQueryValue | None = None
    assigned_to: UuidIdValue | None = None
    notes: Text | None = None


class CompleteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actual_qty: Qty | None = None
    labour_minutes: Annotated[float, Field(ge=0, le=100000, allow_inf_nan=False)] = 0
    labour_rate_per_hour: NonNegativeMoneyValue = 0
    qc_status: Literal["none", "passed", "failed"] = "none"
    qc_notes: Text | None = None


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    oven: Annotated[str, Field(min_length=1, max_length=60)]
    start_at: IsoDateQueryValue
    minutes: Annotated[int, Field(ge=1, le=1440)]


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Text


Read = Depends(require_permission("bakery", "read"))
Write = Depends(require_permission("bakery", "write"))


def _day(value, default: date) -> date:
    from app import reports as reports_svc

    parsed = reports_svc.parse_date(value)
    return parsed.date() if parsed else default


@router.get("")
async def production_list(
    status: Annotated[Literal["planned", "in_progress", "completed", "cancelled"] | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    bapi._job(claims, "bake")
    rows = await svc.list_orders(
        db,
        claims["tenant_id"],
        status=status,
        start=_day(from_date, None) if from_date else None,
        end=_day(to_date, None) if to_date else None,
    )
    return bapi._env(_view(claims, [await svc.present(db, r) for r in rows]))


@router.post("")
async def production_plan(payload: PlanBody, claims=Write, db: AsyncSession = Depends(get_db)):
    bapi._job(claims, "bake")
    row = await svc.create(
        db,
        claims["tenant_id"],
        recipe_id=payload.recipe_id,
        batches=payload.batches,
        planned_date=_day(payload.planned_date, date.today()),
        assigned_to=payload.assigned_to,
        notes=payload.notes,
        user_id=claims["sub"],
    )
    await db.commit()
    return bapi._env(_view(claims, await svc.present(db, row)), "Production planned")


@router.get("/suggestions")
async def production_suggestions(
    for_date: Annotated[IsoDateQueryValue | None, Query(alias="date")] = None,
    weeks: Annotated[int, Query(ge=1, le=12)] = 4,
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    bapi._job(claims, "bake")
    return bapi._env(await svc.suggestions(db, claims["tenant_id"], target=_day(for_date, date.today() + timedelta(days=1)), weeks=weeks))


@router.get("/oven-schedule")
async def production_oven_schedule(
    for_date: Annotated[IsoDateQueryValue | None, Query(alias="date")] = None,
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    bapi._job(claims, "bake")
    day = _day(for_date, date.today())
    data = await svc.oven_day(db, claims["tenant_id"], day)
    for oven in data["ovens"]:
        _view(claims, oven["bakes"])
    _view(claims, data["unscheduled"])
    return bapi._env(data)


@router.get("/report")
async def production_report(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    bapi._job(claims, "bake")
    end = _day(to_date, date.today())
    start = _day(from_date, end - timedelta(days=29))
    data = await svc.report(db, claims["tenant_id"], start=start, end=end)
    data["items"] = _view(claims, data["items"])
    return bapi._env(data)


@router.patch("/{order_id}/schedule")
async def production_schedule(order_id: UuidIdValue, payload: ScheduleBody, claims=Write, db: AsyncSession = Depends(get_db)):
    from app import reports as reports_svc

    bapi._job(claims, "bake")
    start = reports_svc.parse_datetime(payload.start_at)
    if start is None:
        raise HTTPException(status_code=422, detail="Start time is required")
    row = await svc.schedule(db, claims["tenant_id"], order_id, oven=payload.oven, start_at=start, minutes=payload.minutes, user_id=claims["sub"])
    await db.commit()
    return bapi._env(_view(claims, await svc.present(db, row)), "Bake scheduled")


@router.get("/{order_id}/sheet", response_class=HTMLResponse)
async def production_batch_sheet(order_id: UuidIdValue, claims=Read, db: AsyncSession = Depends(get_db)):
    """One bake on one page: oven and time, the ingredients to weigh out, and boxes for the result. No money."""
    import html as h

    from app import models as m

    bapi._job(claims, "bake")
    row = await svc._order(db, claims["tenant_id"], order_id)
    o = await svc.present(db, row)
    company = await db.get(m.Tenant, claims["tenant_id"])
    baker = await db.get(m.User, row.assigned_to) if row.assigned_to else None
    when = f"{row.oven or 'Oven not set'}"
    if row.oven_start_at:
        when += f" · {row.oven_start_at:%H:%M}" + (f" to {(row.oven_start_at + timedelta(minutes=row.oven_minutes)):%H:%M}" if row.oven_minutes else "")
    rows = "".join(
        f"<tr><td>&#9744;</td><td>{h.escape(n['name'])}</td><td class='r'>{n['need']:g}</td></tr>" for n in o["needs"]
    ) or "<tr><td colspan='3'>No ingredients on the recipe.</td></tr>"
    page = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>Batch sheet {h.escape(o['order_number'])}</title><style>{bapi._PRINT_CSS}</style></head><body>"
        f"<h2>{h.escape(getattr(company, 'company_name', '') or '')} · Batch sheet {h.escape(o['order_number'])}</h2>"
        f"<p><b>{h.escape(o['product_name'] or '')}</b> · {o['planned_batches']:g} batch(es) · {o['planned_qty']:g} to make<br/>"
        f"Bake on <b>{o['planned_date']}</b> · {h.escape(when)}<br/>Baker: {h.escape(getattr(baker, 'full_name', '') or '____________')}</p>"
        "<h3>Weigh out</h3><table><thead><tr><th></th><th>Ingredient</th><th class='r'>Amount</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        f"{('<p>Note: ' + h.escape(o['notes']) + '</p>') if o.get('notes') else ''}"
        "<h3>Result</h3><p>Made: ________ &nbsp; Rejected: ________ &nbsp; Oven temperature: ________ &nbsp; Checked by: ____________<br/>"
        "Quality: &#9744; passed &nbsp; &#9744; failed &nbsp; Notes: ______________________________</p>"
        "<script>window.onload=()=>window.print()</script></body></html>"
    )
    return HTMLResponse(page)


@router.get("/{order_id}")
async def production_get(order_id: UuidIdValue, claims=Read, db: AsyncSession = Depends(get_db)):
    bapi._job(claims, "bake")
    row = await svc._order(db, claims["tenant_id"], order_id)
    return bapi._env(_view(claims, await svc.present(db, row)))


@router.post("/{order_id}/start")
async def production_start(order_id: UuidIdValue, claims=Write, db: AsyncSession = Depends(get_db)):
    bapi._job(claims, "bake")
    row = await svc.start(db, claims["tenant_id"], order_id, user_id=claims["sub"])
    await db.commit()
    return bapi._env(_view(claims, await svc.present(db, row)), "Production started")


@router.post("/{order_id}/complete")
async def production_complete(
    order_id: UuidIdValue, payload: CompleteBody, claims=Write, db: AsyncSession = Depends(get_db)
):
    bapi._job(claims, "bake")
    row = await svc.complete(
        db,
        claims["tenant_id"],
        order_id,
        actual_qty=payload.actual_qty,
        labour_minutes=payload.labour_minutes,
        labour_rate_per_hour=float(payload.labour_rate_per_hour),
        qc_status=payload.qc_status,
        qc_notes=payload.qc_notes,
        user_id=claims["sub"],
    )
    await db.commit()
    return bapi._env(_view(claims, await svc.present(db, row)), "Production completed")


@router.post("/{order_id}/cancel")
async def production_cancel(
    order_id: UuidIdValue, payload: CancelBody, claims=Write, db: AsyncSession = Depends(get_db)
):
    bapi._job(claims, "bake")
    row = await svc.cancel(db, claims["tenant_id"], order_id, reason=payload.reason, user_id=claims["sub"])
    await db.commit()
    return bapi._env(_view(claims, await svc.present(db, row)), "Production cancelled")
