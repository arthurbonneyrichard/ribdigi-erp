"""Automation rules. Company admins only; every rule and run is scoped to the caller's company."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app import audit as audit_svc
from app import automation as svc
from app import models as m
from app.db import get_db
from app.schemas import UuidIdValue
from app.security import require_roles

router = APIRouter(prefix="/automation", tags=["automation"])
Admin = Depends(require_roles("company_admin", "super_admin"))
Roles = Annotated[list[Annotated[str, Field(min_length=1, max_length=40)]], Field(min_length=1, max_length=12)]
Cooldown = Annotated[int, Field(ge=1, le=720)]


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


class RuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=2, max_length=120)]
    trigger: str
    params: dict[str, Any] | None = None
    recipient_roles: Roles
    cooldown_hours: Cooldown = 24


class RuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=2, max_length=120)] | None = None
    params: dict[str, Any] | None = None
    recipient_roles: Roles | None = None
    cooldown_hours: Cooldown | None = None
    is_active: bool | None = None


async def _audit(db, claims, action: str, rule_id: str, details: dict | None = None):
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], module="settings", action=action,
        entity="automation_rule", entity_id=rule_id, details=details or {},
    )


@router.get("/triggers")
async def triggers(claims=Admin):
    return _env(
        [
            {"trigger": k, "label": v["label"],
             "params": {p: {"min": lo, "max": hi, "default": d} for p, (lo, hi, d) in v["params"].items()}}
            for k, v in svc.TRIGGERS.items()
        ]
    )


@router.get("/rules")
async def list_rules(claims=Admin, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(m.AutomationRule).where(m.AutomationRule.tenant_id == claims["tenant_id"]).order_by(m.AutomationRule.created_at)
        )
    ).scalars().all()
    return _env([svc.serialize_rule(r) for r in rows])


@router.post("/rules")
async def create_rule(payload: RuleCreate, claims=Admin, db: AsyncSession = Depends(get_db)):
    row = await svc.create_rule(
        db, claims["tenant_id"], name=payload.name, trigger=payload.trigger, params=payload.params,
        roles=payload.recipient_roles, cooldown_hours=payload.cooldown_hours, user_id=claims["sub"],
    )
    await _audit(db, claims, "automation_rule_created", row.id, {"trigger": row.trigger})
    await db.commit()
    return _env(svc.serialize_rule(row), "Rule created")


@router.patch("/rules/{rule_id}")
async def update_rule(rule_id: UuidIdValue, payload: RuleUpdate, claims=Admin, db: AsyncSession = Depends(get_db)):
    row = await svc.update_rule(db, claims["tenant_id"], rule_id, payload.model_dump(exclude_unset=True))
    await _audit(db, claims, "automation_rule_updated", row.id)
    await db.commit()
    return _env(svc.serialize_rule(row), "Rule saved")


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: UuidIdValue, claims=Admin, db: AsyncSession = Depends(get_db)):
    await svc.delete_rule(db, claims["tenant_id"], rule_id)
    await _audit(db, claims, "automation_rule_deleted", rule_id)
    await db.commit()
    return _env({"id": rule_id}, "Rule deleted")


@router.post("/rules/{rule_id}/run")
async def run_rule(
    rule_id: UuidIdValue,
    preview: Annotated[bool, Query()] = False,
    claims=Admin,
    db: AsyncSession = Depends(get_db),
):
    """Run now. ``preview=true`` shows what would be announced and sends nothing."""
    row = await svc.get_rule(db, claims["tenant_id"], rule_id)
    result = await svc.run_rule(db, row, source="preview" if preview else "manual")
    await db.commit()
    return _env(result)


@router.get("/runs")
async def runs(
    rule_id: Annotated[UuidIdValue | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Admin,
    db: AsyncSession = Depends(get_db),
):
    return _env(await svc.list_runs(db, claims["tenant_id"], rule_id=rule_id, limit=limit))
