"""CRM routes for templates, campaigns, automation and reports."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_automation as automation
from app import house_crm_campaigns as campaigns
from app import house_crm_reports as reports
from app import house_crm_templates as templates
from app import models as m
from app.db import get_db
from app.house_crm_access import require_crm
from app.house_crm_api import Body, Short, _commit, env
from app.schemas import UuidIdValue

router = APIRouter(prefix="/platform/crm", tags=["house-crm"])

Language = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z]{2,3}(_[A-Za-z]{2,4})?$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Value = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class TemplateBody(Body):
    number_id: UuidIdValue
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
    language: Language = "en"
    category: Literal["MARKETING", "UTILITY"]
    header_text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1024)]
    footer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    examples: list[Value] = Field(default_factory=list, max_length=10)


class NumberBody(Body):
    number_id: UuidIdValue


class Segment(Body):
    categories: list[Literal["prospect", "house_customer", "erp_tenant"]] = Field(default_factory=list, max_length=3)
    industries: list[Short] = Field(default_factory=list, max_length=20)
    sources: list[Short] = Field(default_factory=list, max_length=20)
    tags: list[Short] = Field(default_factory=list, max_length=20)
    location: Short | None = None
    quiet_days: int | None = Field(None, ge=1, le=730)


class CampaignBody(Body):
    name: Name
    category: Literal[campaigns.CATEGORIES]
    number_id: UuidIdValue
    template_name: Short
    template_language: Language = "en"
    params: list[Value] = Field(default_factory=list, max_length=10)
    segment: Segment = Field(default_factory=Segment)
    scheduled_at: datetime | None = None
    unit_cost: float | None = Field(None, ge=0, le=1000, allow_inf_nan=False)

    @field_validator("scheduled_at")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value and value.tzinfo else value


class CampaignDecision(Body):
    approve: bool
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None


class Action(Body):
    type: Literal[tuple(automation.ACTIONS)]
    template_name: Short | None = None
    language: Language | None = None
    params: list[Value] | None = Field(None, max_length=10)
    user_id: UuidIdValue | None = None
    subject: Name | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    category: Short | None = None
    priority: Literal["low", "normal", "high", "urgent"] | None = None
    message: Value | None = None
    days: int | None = Field(None, ge=0, le=365)
    notes: Value | None = None
    stage: Short | None = None
    reason: Value | None = None


class Conditions(Body):
    customer_category: Literal["prospect", "house_customer", "erp_tenant"] | None = None
    industry: Short | None = None
    lead_source: Short | None = None
    ticket_category: Short | None = None
    priority: Literal["low", "normal", "high", "urgent"] | None = None
    lead_stage: Short | None = None
    assignee: UuidIdValue | None = None
    hours: Literal["inside", "outside"] | None = None
    consent: bool | None = None
    ticket_status: Short | None = None
    days: int | None = Field(None, ge=1, le=365)


class AutomationBody(Body):
    name: Name
    trigger: Literal[tuple(automation.TRIGGERS)]
    conditions: Conditions = Field(default_factory=Conditions)
    actions: list[Action] = Field(min_length=1, max_length=5)


class Switch(Body):
    enabled: bool


@router.get("/numbers")
async def number_list(claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    """The connected numbers, without anything secret."""
    rows = (
        await db.execute(
            select(m.HcWhatsappNumber)
            .where(m.HcWhatsappNumber.tenant_id == claims["tenant_id"], m.HcWhatsappNumber.status != "disconnected")
            .order_by(m.HcWhatsappNumber.is_primary.desc(), m.HcWhatsappNumber.label)
        )
    ).scalars()
    return env([{"id": n.id, "label": n.label, "display_phone": n.display_phone, "waba_id": n.waba_id} for n in rows])


# ------------------------------------------------------------------ templates


@router.get("/templates")
async def template_list(claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return env(await templates.search(db, claims["tenant_id"]))


@router.post("/templates")
async def template_add(payload: TemplateBody, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await templates.save(db, claims, payload.model_dump()))


@router.post("/templates/sync")
async def template_sync(payload: NumberBody, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await templates.sync(db, claims, payload.number_id))


@router.put("/templates/{template_id}")
async def template_change(template_id: UuidIdValue, payload: TemplateBody, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await templates.save(db, claims, payload.model_dump(), template_id))


@router.delete("/templates/{template_id}")
async def template_remove(template_id: UuidIdValue, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    await templates.remove(db, claims, template_id)
    return await _commit(db)


@router.post("/templates/{template_id}/submit")
async def template_submit(template_id: UuidIdValue, payload: NumberBody, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await templates.submit(db, claims, template_id, payload.number_id))


# ------------------------------------------------------------------ campaigns


@router.get("/campaigns")
async def campaign_list(claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return env(await campaigns.search(db, claims["tenant_id"]))


@router.post("/campaigns")
async def campaign_add(payload: CampaignBody, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await campaigns.save(db, claims, payload.model_dump()))


@router.get("/campaigns/{campaign_id}")
async def campaign_detail(campaign_id: UuidIdValue, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return env(await campaigns.detail(db, claims["tenant_id"], campaign_id))


@router.put("/campaigns/{campaign_id}")
async def campaign_change(campaign_id: UuidIdValue, payload: CampaignBody, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await campaigns.save(db, claims, payload.model_dump(), campaign_id))


@router.post("/campaigns/{campaign_id}/media")
async def campaign_media(campaign_id: UuidIdValue, file: UploadFile = File(...), claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    data = await file.read(17 * 1024 * 1024)
    return await _commit(db, await campaigns.set_media(db, claims, campaign_id, data, file.content_type, file.filename))


@router.delete("/campaigns/{campaign_id}/media")
async def campaign_media_remove(campaign_id: UuidIdValue, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await campaigns.set_media(db, claims, campaign_id, None, None, None))


@router.get("/campaigns/{campaign_id}/preview")
async def campaign_preview(campaign_id: UuidIdValue, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return env(await campaigns.preview(db, claims["tenant_id"], campaign_id))


@router.post("/campaigns/{campaign_id}/submit")
async def campaign_submit(campaign_id: UuidIdValue, claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await campaigns.submit(db, claims, campaign_id))


@router.post("/campaigns/{campaign_id}/decision")
async def campaign_decision(campaign_id: UuidIdValue, payload: CampaignDecision, claims: dict = Depends(require_crm("approve")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await campaigns.decide(db, claims, campaign_id, approve=payload.approve, reason=payload.reason))


@router.post("/campaigns/{campaign_id}/control")
async def campaign_control(
    campaign_id: UuidIdValue, action: Literal["pause", "resume", "cancel"] = Query(...), claims: dict = Depends(require_crm("campaigns")), db: AsyncSession = Depends(get_db)
):
    return await _commit(db, await campaigns.control(db, claims, campaign_id, action))


@router.get("/reports")
async def management_report(
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    person: UuidIdValue | None = None,
    claims: dict = Depends(require_crm("reports")),
    db: AsyncSession = Depends(get_db),
):
    return env(await reports.build(db, claims, start=start, end=end, person=person))


# ------------------------------------------------------------------ automation


@router.get("/automations")
async def automation_list(claims: dict = Depends(require_crm("automation")), db: AsyncSession = Depends(get_db)):
    return env(
        {
            "items": await automation.search(db, claims["tenant_id"]),
            "triggers": [{"code": k, "label": v} for k, v in automation.TRIGGERS.items()],
            "actions": list(automation.ACTIONS),
        }
    )


@router.post("/automations")
async def automation_add(payload: AutomationBody, claims: dict = Depends(require_crm("automation")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await automation.save(db, claims, payload.model_dump()))


@router.put("/automations/{automation_id}")
async def automation_change(automation_id: UuidIdValue, payload: AutomationBody, claims: dict = Depends(require_crm("automation")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await automation.save(db, claims, payload.model_dump(), automation_id))


@router.post("/automations/{automation_id}/switch")
async def automation_switch(automation_id: UuidIdValue, payload: Switch, claims: dict = Depends(require_crm("approve")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await automation.enable(db, claims, automation_id, payload.enabled))


@router.get("/automations/{automation_id}/runs")
async def automation_runs(automation_id: UuidIdValue, claims: dict = Depends(require_crm("automation")), db: AsyncSession = Depends(get_db)):
    return env(await automation.runs(db, claims["tenant_id"], automation_id))
