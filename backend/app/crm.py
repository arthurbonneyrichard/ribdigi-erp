"""CRM: a lead pipeline, a history of contacts, and follow-up reminders.

One pipeline (new, contacted, qualified, proposal, won, lost). A lead with a value and a stage
past "contacted" is the opportunity, so there is no second record to keep in step. Winning a lead
creates a real customer through the normal customer service. Contacts can also be logged against
an existing customer. Reads respect each person's record scope (own / department / branch / all).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative
from app.rbac import apply_created_by_scope, assert_record_access

OPEN = ("new", "contacted", "qualified", "proposal")
STATUSES = OPEN + ("won", "lost")


def serialize(row: m.CrmLead, *, today: date | None = None) -> dict:
    today = today or date.today()
    due = row.next_follow_up
    return {
        "id": row.id,
        "name": row.name,
        "company_name": row.company_name,
        "phone": row.phone,
        "email": row.email,
        "source": row.source,
        "status": row.status,
        "expected_value": money_json(row.expected_value or 0),
        "owner_id": row.owner_id,
        "next_follow_up": due.isoformat() if due else None,
        "follow_up_overdue": bool(due and due < today and row.status in OPEN),
        "notes": row.notes,
        "lost_reason": row.lost_reason,
        "customer_id": row.customer_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def _owner_ok(db: AsyncSession, tenant_id: str, owner_id: str | None) -> None:
    if not owner_id:
        return
    user = await db.get(m.User, owner_id)
    if user is None or user.tenant_id != tenant_id or not user.is_active:
        raise HTTPException(status_code=404, detail="Owner not found")


async def get_lead(db: AsyncSession, claims: dict, lead_id: str, *, lock: bool = False) -> m.CrmLead:
    q = select(m.CrmLead).where(m.CrmLead.id == lead_id, m.CrmLead.tenant_id == claims["tenant_id"])
    if lock:
        q = q.with_for_update()
    row = (await db.execute(q)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    assert_record_access(claims, row.created_by)
    return row


async def create_lead(db: AsyncSession, claims: dict, data: dict) -> m.CrmLead:
    await _owner_ok(db, claims["tenant_id"], data.get("owner_id"))
    row = m.CrmLead(
        tenant_id=claims["tenant_id"],
        name=require_honest_narrative(data["name"], label="lead name", max_length=180),
        company_name=optional_honest_narrative(data.get("company_name"), label="company name", max_length=180),
        phone=data.get("phone"),
        email=str(data["email"]).lower() if data.get("email") else None,
        source=data.get("source") or "other",
        expected_value=data.get("expected_value") or 0,
        owner_id=data.get("owner_id") or claims["sub"],
        next_follow_up=data.get("next_follow_up"),
        notes=optional_honest_narrative(data.get("notes"), label="notes", max_length=1000),
        created_by=claims["sub"],
    )
    db.add(row)
    await db.flush()
    return row


async def update_lead(db: AsyncSession, claims: dict, lead_id: str, changes: dict) -> m.CrmLead:
    row = await get_lead(db, claims, lead_id, lock=True)
    if row.status == "won":
        raise HTTPException(status_code=409, detail="A won lead is now a customer; edit the customer instead")
    for key in ("phone", "source", "expected_value", "next_follow_up"):
        if key in changes and changes[key] is not None:
            setattr(row, key, changes[key])
    if changes.get("email") is not None:
        row.email = str(changes["email"]).lower()
    if "name" in changes and changes["name"] is not None:
        row.name = require_honest_narrative(changes["name"], label="lead name", max_length=180)
    if "company_name" in changes:
        row.company_name = optional_honest_narrative(changes["company_name"], label="company name", max_length=180)
    if "notes" in changes:
        row.notes = optional_honest_narrative(changes["notes"], label="notes", max_length=1000)
    if changes.get("owner_id") is not None:
        await _owner_ok(db, claims["tenant_id"], changes["owner_id"])
        row.owner_id = changes["owner_id"]
    if "clear_follow_up" in changes and changes["clear_follow_up"]:
        row.next_follow_up = None
    status = changes.get("status")
    if status is not None:
        if status == "lost":
            reason = changes.get("lost_reason")
            if not reason:
                raise HTTPException(status_code=422, detail="Say why the lead was lost")
            row.lost_reason = require_honest_narrative(reason, label="reason", max_length=500)
            row.next_follow_up = None
        else:
            row.lost_reason = None  # reopening a lost lead
        row.status = status
    row.updated_at = datetime.utcnow()
    await db.flush()
    return row


async def list_leads(
    db: AsyncSession, claims: dict, *, status: str | None, owner_id: str | None, q: str | None
) -> list[dict]:
    stmt = select(m.CrmLead).where(m.CrmLead.tenant_id == claims["tenant_id"])
    stmt = apply_created_by_scope(stmt, m.CrmLead, claims)
    if status == "open":
        stmt = stmt.where(m.CrmLead.status.in_(OPEN))
    elif status:
        stmt = stmt.where(m.CrmLead.status == status)
    if owner_id:
        stmt = stmt.where(m.CrmLead.owner_id == owner_id)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            func.lower(m.CrmLead.name).like(like)
            | func.lower(func.coalesce(m.CrmLead.company_name, "")).like(like)
            | func.coalesce(m.CrmLead.phone, "").like(f"%{q}%")
        )
    rows = (await db.execute(stmt.order_by(m.CrmLead.created_at.desc()).limit(500))).scalars().all()
    today = date.today()
    return [serialize(r, today=today) for r in rows]


async def log_interaction(
    db: AsyncSession, claims: dict, *, lead_id: str | None, customer_id: str | None,
    kind: str, summary: str, occurred_at: datetime | None, follow_up_date: date | None,
) -> m.CrmInteraction:
    if bool(lead_id) == bool(customer_id):
        raise HTTPException(status_code=422, detail="Give either lead_id or customer_id")
    tenant_id = claims["tenant_id"]
    if lead_id:
        lead = await get_lead(db, claims, lead_id, lock=True)
        if follow_up_date:
            if lead.status not in OPEN:
                raise HTTPException(status_code=409, detail="Only an open lead can have a follow-up date")
            lead.next_follow_up = follow_up_date
        if lead.status == "new" and kind != "note":
            lead.status = "contacted"  # first real contact moves it along
        lead.updated_at = datetime.utcnow()
    else:
        party = (
            await db.execute(
                select(m.Party).where(m.Party.id == customer_id, m.Party.tenant_id == tenant_id, m.Party.kind == "customer")
            )
        ).scalar_one_or_none()
        if party is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        if follow_up_date:
            raise HTTPException(status_code=422, detail="Follow-up dates are for leads")
    row = m.CrmInteraction(
        tenant_id=tenant_id, lead_id=lead_id, customer_id=customer_id, kind=kind,
        summary=require_honest_narrative(summary, label="summary", min_length=2, max_length=1000),
        occurred_at=occurred_at or datetime.utcnow(), created_by=claims["sub"],
    )
    db.add(row)
    await db.flush()
    return row


async def list_interactions(
    db: AsyncSession, claims: dict, *, lead_id: str | None, customer_id: str | None, limit: int
) -> list[dict]:
    if bool(lead_id) == bool(customer_id):
        raise HTTPException(status_code=422, detail="Give either lead_id or customer_id")
    if lead_id:
        await get_lead(db, claims, lead_id)
    else:
        if (
            await db.execute(select(m.Party.id).where(m.Party.id == customer_id, m.Party.tenant_id == claims["tenant_id"]))
        ).first() is None:
            raise HTTPException(status_code=404, detail="Customer not found")
    q = select(m.CrmInteraction).where(m.CrmInteraction.tenant_id == claims["tenant_id"])
    q = q.where(m.CrmInteraction.lead_id == lead_id) if lead_id else q.where(m.CrmInteraction.customer_id == customer_id)
    rows = (await db.execute(q.order_by(m.CrmInteraction.occurred_at.desc()).limit(limit))).scalars().all()
    return [
        {"id": r.id, "kind": r.kind, "summary": r.summary, "occurred_at": r.occurred_at.isoformat(), "created_by": r.created_by}
        for r in rows
    ]


async def convert_lead(db: AsyncSession, claims: dict, lead_id: str) -> dict:
    """Win the lead: create the customer through the normal service and link them."""
    from app import customers as customers_svc

    row = await get_lead(db, claims, lead_id, lock=True)
    if row.status == "won":
        raise HTTPException(status_code=409, detail="This lead is already a customer")
    if row.status == "lost":
        raise HTTPException(status_code=409, detail="Reopen the lead before converting it")
    from app.api import _normalize_party_profile
    from app.schemas import PartyCreate

    # Same defaults and checks as POST /customers.
    base = PartyCreate(name=row.name, phone=row.phone, email=row.email)
    data = _normalize_party_profile(base.model_dump(), kind="customer")
    party, _group = await customers_svc.create_customer(db, claims, data)
    row.status, row.customer_id, row.next_follow_up = "won", party.id, None
    row.updated_at = datetime.utcnow()
    await db.flush()
    return {"lead": serialize(row), "customer_id": party.id}


async def follow_ups(db: AsyncSession, claims: dict, *, days_ahead: int) -> dict:
    today = date.today()
    stmt = select(m.CrmLead).where(
        m.CrmLead.tenant_id == claims["tenant_id"],
        m.CrmLead.status.in_(OPEN),
        m.CrmLead.next_follow_up.is_not(None),
        m.CrmLead.next_follow_up <= today + timedelta(days=days_ahead),
    )
    stmt = apply_created_by_scope(stmt, m.CrmLead, claims)
    rows = (await db.execute(stmt.order_by(m.CrmLead.next_follow_up))).scalars().all()
    items = [serialize(r, today=today) for r in rows]
    return {"overdue": sum(1 for i in items if i["follow_up_overdue"]), "items": items}


async def pipeline(db: AsyncSession, claims: dict, *, days: int = 30) -> dict:
    stmt = select(m.CrmLead.status, func.count(), func.coalesce(func.sum(m.CrmLead.expected_value), 0)).where(
        m.CrmLead.tenant_id == claims["tenant_id"]
    )
    stmt = apply_created_by_scope(stmt, m.CrmLead, claims).group_by(m.CrmLead.status)
    by = {s: (n, float(v)) for s, n, v in (await db.execute(stmt)).all()}
    stages = [{"status": s, "count": by.get(s, (0, 0))[0], "value": money_json(by.get(s, (0, 0))[1])} for s in STATUSES]
    won, lost = by.get("won", (0, 0))[0], by.get("lost", (0, 0))[0]
    return {
        "stages": stages,
        "open_count": sum(s["count"] for s in stages if s["status"] in OPEN),
        "open_value": money_json(round(sum(s["value"] for s in stages if s["status"] in OPEN), 2)),
        "win_rate_pct": money_json(round(won / (won + lost) * 100, 1)) if (won + lost) else None,
    }
