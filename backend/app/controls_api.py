"""Activity review and approval limits. Company administrators and accountants only."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import controls as svc
from app.db import get_db
from app.schemas import UuidIdValue
from app.security import require_roles

router = APIRouter(prefix="/controls", tags=["controls"])
Reviewer = Depends(require_roles("company_admin", "super_admin", "accountant"))
Admin = Depends(require_roles("company_admin", "super_admin"))
Money = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refund_amount: Money | None = None
    refunds_per_day: Money | None = None
    discount_pct: Money | None = None
    writeoff_value: Money | None = None
    variance_amount: Money | None = None
    price_change_pct: Money | None = None
    writeoff_limit: Money | None = None
    journal_limit: Money | None = None
    refund_limit: Money | None = None
    approver_roles: Annotated[list[Annotated[str, Field(min_length=1, max_length=40)]], Field(max_length=12)] | None = None


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start_review", "close_no_issue", "close_action_taken", "reopen"]
    note: Annotated[str, Field(min_length=3, max_length=500)]


@router.get("/settings")
async def read_settings(claims=Reviewer, db: AsyncSession = Depends(get_db)):
    return _env(
        {
            "values": await svc.get_settings(db, claims["tenant_id"]),
            "labels": {k: v[0] for k, v in {**svc.THRESHOLDS, **svc.LIMITS}.items()},
            "limits": list(svc.LIMITS),
            "can_edit": claims.get("role") in svc.ADMIN_ROLES,
        }
    )


@router.patch("/settings")
async def update_settings(payload: SettingsBody, claims=Admin, db: AsyncSession = Depends(get_db)):
    values = await svc.save_settings(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], changes=payload.model_dump(exclude_none=True)
    )
    await db.commit()
    return _env(values, "Saved")


@router.post("/scan")
async def scan_now(claims=Reviewer, db: AsyncSession = Depends(get_db)):
    result = await svc.scan(db, claims["tenant_id"])
    await db.commit()
    return _env(result, "Scan finished")


@router.get("/alerts")
async def alerts(
    status: Annotated[Literal["open", "reviewing", "closed"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    claims=Reviewer,
    db: AsyncSession = Depends(get_db),
):
    return _env(await svc.list_alerts(db, claims, status=status, limit=limit))


@router.get("/alerts/{alert_id}")
async def alert_detail(alert_id: UuidIdValue, claims=Reviewer, db: AsyncSession = Depends(get_db)):
    return _env(await svc.detail(db, claims, alert_id))


@router.post("/alerts/{alert_id}/decisions")
async def decide(alert_id: UuidIdValue, payload: DecisionBody, claims=Reviewer, db: AsyncSession = Depends(get_db)):
    data = await svc.decide(db, claims, alert_id, action=payload.action, note=payload.note)
    await db.commit()
    return _env(data, "Decision recorded")
