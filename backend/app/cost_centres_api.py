"""Cost centres, budgets and the reports built on them. Uses the accounting permission."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import cost_centres as svc
from app import models as m
from app import reports as reports_svc
from app.db import get_db
from app.schemas import IsoDateQueryValue, UuidIdValue
from app.security import require_permission

router = APIRouter(prefix="/accounting", tags=["accounting"])
Read = Depends(require_permission("accounting", "read"))
Write = Depends(require_permission("accounting", "write"))
Year = Annotated[int, Field(ge=2000, le=2100)]


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


class CentreCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: Annotated[str, Field(min_length=1, max_length=30)]
    name: Annotated[str, Field(min_length=1, max_length=150)]
    kind: Literal["cost", "profit"] = "cost"


class CentreUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=150)] | None = None
    kind: Literal["cost", "profit"] | None = None
    is_active: bool | None = None


class BudgetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    year: Year
    account_id: UuidIdValue
    cost_centre_id: UuidIdValue | None = None
    monthly: Annotated[list[float], Field(min_length=12, max_length=12)]


async def _audit(db, claims, action, entity, entity_id, details=None):
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], module="accounting", action=action,
        entity=entity, entity_id=entity_id, details=details or {},
    )


@router.get("/cost-centres")
async def list_centres(
    status: Annotated[Literal["active", "inactive"] | None, Query()] = None,
    claims=Read, db: AsyncSession = Depends(get_db),
):
    q = select(m.CostCentre).where(m.CostCentre.tenant_id == claims["tenant_id"]).order_by(m.CostCentre.code)
    if status:
        q = q.where(m.CostCentre.is_active.is_(status == "active"))
    return _env([svc.serialize(r) for r in (await db.execute(q)).scalars()])


@router.post("/cost-centres")
async def create_centre(payload: CentreCreate, claims=Write, db: AsyncSession = Depends(get_db)):
    row = await svc.create(db, claims["tenant_id"], code=payload.code, name=payload.name, kind=payload.kind)
    await _audit(db, claims, "cost_centre_created", "cost_centre", row.id, {"code": row.code})
    await db.commit()
    return _env(svc.serialize(row), "Cost centre created")


@router.patch("/cost-centres/{centre_id}")
async def update_centre(centre_id: UuidIdValue, payload: CentreUpdate, claims=Write, db: AsyncSession = Depends(get_db)):
    row = await svc.update(db, claims["tenant_id"], centre_id, payload.model_dump(exclude_unset=True))
    await _audit(db, claims, "cost_centre_updated", "cost_centre", row.id)
    await db.commit()
    return _env(svc.serialize(row), "Cost centre saved")


@router.get("/cost-centres/{centre_id}/summary")
async def centre_summary(
    centre_id: UuidIdValue,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    end = reports_svc.parse_date(to_date)
    start = reports_svc.parse_date(from_date)
    end_day = end.date() if end else date.today()
    start_day = start.date() if start else date(end_day.year, 1, 1)
    if start_day > end_day:
        raise HTTPException(status_code=422, detail="from_date must not be after to_date")
    return _env(await svc.summary(db, claims["tenant_id"], centre_id, start=start_day, end=end_day))


@router.get("/budgets")
async def list_budgets(year: Annotated[Year, Query()], claims=Read, db: AsyncSession = Depends(get_db)):
    return _env(await svc.list_budgets(db, claims["tenant_id"], year))


@router.put("/budgets")
async def save_budget(payload: BudgetBody, claims=Write, db: AsyncSession = Depends(get_db)):
    """Create or replace the budget for this year, account and centre (or whole company)."""
    row = await svc.save_budget(
        db, claims["tenant_id"], year=payload.year, account_id=payload.account_id,
        cost_centre_id=payload.cost_centre_id, monthly=payload.monthly, user_id=claims["sub"],
    )
    await _audit(db, claims, "budget_saved", "account_budget", row.id, {"year": row.year})
    await db.commit()
    return _env({"id": row.id, "year": row.year, "monthly": row.monthly}, "Budget saved")


@router.delete("/budgets/{budget_id}")
async def delete_budget(budget_id: UuidIdValue, claims=Write, db: AsyncSession = Depends(get_db)):
    await svc.delete_budget(db, claims["tenant_id"], budget_id)
    await _audit(db, claims, "budget_deleted", "account_budget", budget_id)
    await db.commit()
    return _env({"id": budget_id}, "Budget deleted")


@router.get("/budget-vs-actual")
async def budget_vs_actual(
    year: Annotated[Year, Query()],
    through_month: Annotated[int | None, Query(ge=1, le=12)] = None,
    cost_centre_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    today = date.today()
    month = through_month or (today.month if year == today.year else 12)
    return _env(
        await svc.budget_vs_actual(db, claims["tenant_id"], year=year, through_month=month, cost_centre_id=cost_centre_id)
    )
