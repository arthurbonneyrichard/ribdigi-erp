"""CRM routes. Uses the sales permission; reads follow each person's record scope."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import crm as svc
from app import reports as reports_svc
from app.db import get_db
from app.schemas import E164PhoneValue, IsoDateQueryValue, NonNegativeMoneyValue, UuidIdValue
from app.security import require_permission

router = APIRouter(prefix="/crm", tags=["crm"])
# Leads and follow-ups are for businesses that sell to other businesses by quotation (wholesale). A shop, restaurant,
# hotel, bakery, distributor, gym or HR company does not run a lead pipeline. Nothing is deleted: leads a company
# already entered stay in its books and come back if its business type changes.
LEADS_INDUSTRIES = frozenset({"wholesale"})


def _for_leads(action: str):
    permitted = require_permission("sales", action)

    async def dep(claims: dict = Depends(permitted)) -> dict:
        if str(claims.get("industry") or "").lower() not in LEADS_INDUSTRIES:
            raise HTTPException(
                status_code=403,
                detail={"code": "FEATURE_NOT_FOR_INDUSTRY", "message": "Leads and follow-ups are not part of this business type."},
            )
        return claims

    return dep


Read = Depends(_for_leads("read"))
Write = Depends(_for_leads("write"))
Source = Literal["walk_in", "referral", "social", "website", "event", "phone", "other"]
Status = Literal["new", "contacted", "qualified", "proposal", "lost"]
Text = Annotated[str, Field(min_length=1, max_length=1000)]
Name = Annotated[str, Field(min_length=1, max_length=180)]


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


def _day(value):
    parsed = reports_svc.parse_date(value)
    return parsed.date() if parsed else None


class LeadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    company_name: Name | None = None
    phone: E164PhoneValue | None = None
    email: EmailStr | None = None
    source: Source = "other"
    expected_value: NonNegativeMoneyValue = 0
    owner_id: UuidIdValue | None = None
    next_follow_up: IsoDateQueryValue | None = None
    notes: Text | None = None


class LeadUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    company_name: Name | None = None
    phone: E164PhoneValue | None = None
    email: EmailStr | None = None
    source: Source | None = None
    expected_value: NonNegativeMoneyValue | None = None
    owner_id: UuidIdValue | None = None
    next_follow_up: IsoDateQueryValue | None = None
    clear_follow_up: bool = False
    notes: Text | None = None
    status: Status | None = None
    lost_reason: Text | None = None


class InteractionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lead_id: UuidIdValue | None = None
    customer_id: UuidIdValue | None = None
    kind: Literal["call", "visit", "email", "whatsapp", "meeting", "note"]
    summary: Text
    occurred_at: datetime | None = None
    follow_up_date: IsoDateQueryValue | None = None


async def _audit(db, claims, action, entity_id, details=None):
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], module="sales", action=action,
        entity="crm_lead", entity_id=entity_id, details=details or {},
    )


@router.get("/leads")
async def list_leads(
    status: Annotated[Literal["open", "new", "contacted", "qualified", "proposal", "won", "lost"] | None, Query()] = None,
    owner_id: Annotated[UuidIdValue | None, Query()] = None,
    q: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    claims=Read, db: AsyncSession = Depends(get_db),
):
    return _env(await svc.list_leads(db, claims, status=status, owner_id=owner_id, q=q))


@router.post("/leads")
async def create_lead(payload: LeadCreate, claims=Write, db: AsyncSession = Depends(get_db)):
    data = payload.model_dump()
    data["next_follow_up"] = _day(data["next_follow_up"])
    row = await svc.create_lead(db, claims, data)
    await _audit(db, claims, "crm_lead_created", row.id)
    await db.commit()
    return _env(svc.serialize(row), "Lead added")


@router.get("/leads/{lead_id}")
async def get_lead(lead_id: UuidIdValue, claims=Read, db: AsyncSession = Depends(get_db)):
    return _env(svc.serialize(await svc.get_lead(db, claims, lead_id)))


@router.patch("/leads/{lead_id}")
async def update_lead(lead_id: UuidIdValue, payload: LeadUpdate, claims=Write, db: AsyncSession = Depends(get_db)):
    changes = payload.model_dump(exclude_unset=True)
    if "next_follow_up" in changes and changes["next_follow_up"] is not None:
        changes["next_follow_up"] = _day(changes["next_follow_up"])
    row = await svc.update_lead(db, claims, lead_id, changes)
    await _audit(db, claims, "crm_lead_updated", row.id, {"status": row.status})
    await db.commit()
    return _env(svc.serialize(row), "Lead saved")


@router.post("/leads/{lead_id}/convert")
async def convert_lead(lead_id: UuidIdValue, claims=Write, db: AsyncSession = Depends(get_db)):
    out = await svc.convert_lead(db, claims, lead_id)
    await _audit(db, claims, "crm_lead_converted", lead_id, {"customer_id": out["customer_id"]})
    await db.commit()
    return _env(out, "Lead is now a customer")


@router.post("/interactions")
async def log_interaction(payload: InteractionBody, claims=Write, db: AsyncSession = Depends(get_db)):
    row = await svc.log_interaction(
        db, claims, lead_id=payload.lead_id, customer_id=payload.customer_id, kind=payload.kind,
        summary=payload.summary, occurred_at=payload.occurred_at, follow_up_date=_day(payload.follow_up_date),
    )
    await db.commit()
    return _env({"id": row.id, "kind": row.kind, "occurred_at": row.occurred_at.isoformat()}, "Contact logged")


@router.get("/interactions")
async def interactions(
    lead_id: Annotated[UuidIdValue | None, Query()] = None,
    customer_id: Annotated[UuidIdValue | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Read, db: AsyncSession = Depends(get_db),
):
    return _env(await svc.list_interactions(db, claims, lead_id=lead_id, customer_id=customer_id, limit=limit))


@router.get("/follow-ups")
async def follow_ups(
    days_ahead: Annotated[int, Query(ge=0, le=30)] = 0, claims=Read, db: AsyncSession = Depends(get_db)
):
    """Open leads whose follow-up date has come (or is within `days_ahead` days)."""
    return _env(await svc.follow_ups(db, claims, days_ahead=days_ahead))


@router.get("/pipeline")
async def pipeline(claims=Read, db: AsyncSession = Depends(get_db)):
    return _env(await svc.pipeline(db, claims))
