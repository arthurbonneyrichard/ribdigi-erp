"""CRM view of the existing support tickets: the same tickets as the Support Desk, never a second set.

Tickets a company raises inside the ERP and tickets staff open from a WhatsApp chat or a call sit in
one table. Staff-opened tickets belong to Ribdigi House's workspace, so a company never sees them.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_contacts as contacts
from app import models as m
from app import notifications as notifications_svc
from app import support_tickets as desk
from app.house_crm_access import CAPS, can, need
from app.house_crm_contacts import iso, utcnow

SOURCES = ("whatsapp", "phone", "email", "website", "staff")
DONE = ("resolved", "closed")


def categories() -> list[dict]:
    codes = list(desk.HOUSE_CATEGORIES) + [code for code, _label, _mods in desk.CATEGORY_DEFS]
    return [{"code": code, "label": desk.CATEGORY_LABELS[code]} for code in codes]


def _actor(claims: dict) -> dict:
    return {"user_id": claims["sub"]}


def _desk_claims(claims: dict) -> dict:
    """The desk service checks platform support permissions; the CRM has already checked its own."""
    return {**claims, "role": "platform_support", "permissions": None}


def visibility(claims: dict) -> list:
    if can(claims, "view_all"):
        return []
    mine = m.SupportTicket.assignee_user_id == claims["sub"]
    if claims.get("role") == "crm_engineer":
        return [mine]
    return [or_(mine, m.SupportTicket.assignee_user_id.is_(None), m.SupportTicket.created_by == claims["sub"])]


def overdue_condition(now: datetime):
    return m.SupportTicket.status.not_in(DONE) & or_(
        m.SupportTicket.resolution_due_at < now,
        m.SupportTicket.first_response_at.is_(None) & (m.SupportTicket.response_due_at < now),
    )


def is_overdue(row: m.SupportTicket, now: datetime) -> bool:
    if row.status in DONE:
        return False
    late_reply = row.first_response_at is None and row.response_due_at is not None and row.response_due_at < now
    return late_reply or (row.resolution_due_at is not None and row.resolution_due_at < now)


async def require(db: AsyncSession, claims: dict, ticket_id: str) -> m.SupportTicket:
    row = (await db.execute(select(m.SupportTicket).where(m.SupportTicket.id == ticket_id, *visibility(claims)))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return row


async def _brief(db: AsyncSession, claims: dict, rows: list[m.SupportTicket]) -> list[dict]:
    now = utcnow()
    people = await contacts.staff_names(db, claims["tenant_id"], [r.assignee_user_id for r in rows])
    contact_ids = {r.contact_id for r in rows if r.contact_id}
    who = {}
    if contact_ids:
        who = {c.id: c for c in (await db.execute(select(m.HcContact).where(m.HcContact.id.in_(contact_ids)))).scalars()}
    tenant_ids = {r.tenant_id for r in rows if r.source == "erp"}
    companies = {}
    if tenant_ids:
        companies = dict((await db.execute(select(m.Tenant.id, m.Tenant.company_name).where(m.Tenant.id.in_(tenant_ids)))).all())
    out = []
    for r in rows:
        contact = who.get(r.contact_id)
        out.append(
            {
                "id": r.id,
                "reference": r.reference,
                "subject": r.subject,
                "category": r.category,
                "category_label": desk.CATEGORY_LABELS.get(r.category, r.category),
                "priority": r.priority,
                "status": r.status,
                "source": r.source,
                "customer": (contact.business_name or contact.name) if contact else companies.get(r.tenant_id),
                "contact_id": r.contact_id,
                "assignee_user_id": r.assignee_user_id,
                "assignee": people.get(r.assignee_user_id or ""),
                "created_at": iso(r.created_at),
                "response_due_at": iso(r.response_due_at),
                "resolution_due_at": iso(r.resolution_due_at),
                "first_response_at": iso(r.first_response_at),
                "escalated": r.escalated_at is not None,
                "overdue": is_overdue(r, now),
            }
        )
    return out


async def search(
    db: AsyncSession, claims: dict, *, view: str, q: str | None, priority: str | None, contact_id: str | None, limit: int, offset: int
) -> dict:
    filters = list(visibility(claims))
    filters += {
        "open": [m.SupportTicket.status.not_in(DONE)],
        "mine": [m.SupportTicket.assignee_user_id == claims["sub"], m.SupportTicket.status.not_in(DONE)],
        "unassigned": [m.SupportTicket.assignee_user_id.is_(None), m.SupportTicket.status.not_in(DONE)],
        "overdue": [overdue_condition(utcnow())],
        "critical": [m.SupportTicket.status.not_in(DONE), m.SupportTicket.priority == "urgent"],
        "done": [m.SupportTicket.status.in_(DONE)],
    }.get(view, [])
    if priority:
        filters.append(m.SupportTicket.priority == priority)
    if contact_id:
        filters.append(m.SupportTicket.contact_id == contact_id)
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        filters.append(or_(m.SupportTicket.reference.ilike(like, escape="\\"), m.SupportTicket.subject.ilike(like, escape="\\")))
    total = await db.scalar(select(func.count()).select_from(m.SupportTicket).where(*filters))
    rows = (
        await db.execute(select(m.SupportTicket).where(*filters).order_by(m.SupportTicket.updated_at.desc(), m.SupportTicket.id).limit(limit).offset(offset))
    ).scalars().all()
    return {"total": int(total or 0), "items": await _brief(db, claims, list(rows))}


async def detail(db: AsyncSession, claims: dict, ticket: m.SupportTicket) -> dict:
    full = await desk.ticket_detail(db, ticket, desk=True, include_internal=True)
    summary = (await _brief(db, claims, [ticket]))[0]
    contact = None
    if ticket.contact_id:
        row = await db.get(m.HcContact, ticket.contact_id)
        if row and row.tenant_id == claims["tenant_id"]:
            contact = contacts.serialize(row)
    return {**full, "ticket": {**full["ticket"], **summary}, "contact": contact}


async def _staff(db: AsyncSession, tenant_id: str, roles: list[str]) -> list[str]:
    return list(
        (await db.execute(select(m.User.id).where(m.User.tenant_id == tenant_id, m.User.is_active.is_(True), m.User.role.in_(roles)).limit(30))).scalars()
    )


async def _tell(db: AsyncSession, tenant_id: str, user_ids, title: str, ticket: m.SupportTicket) -> None:
    for user_id in dict.fromkeys(u for u in user_ids if u):
        await notifications_svc.create_notification(
            db, tenant_id=tenant_id, user_id=user_id, title=title, message=f"{ticket.reference}: {ticket.subject}"[:480],
            entity_type="support_ticket", entity_id=ticket.id, send_email=False,
        )


def _supervisors() -> list[str]:
    return [role for role, caps in CAPS.items() if "assign" in caps]


async def create(db: AsyncSession, claims: dict, data: dict) -> m.SupportTicket:
    tenant_id = claims["tenant_id"]
    allowed = {row["code"] for row in categories()}
    if data["category"] not in allowed:
        raise HTTPException(status_code=422, detail="Choose a ticket category")
    contact = await contacts.follow_merges(db, await contacts.get(db, tenant_id, data["contact_id"]))
    conversation_id = data.get("conversation_id")
    if conversation_id:
        conversation = await db.get(m.HcConversation, conversation_id)
        if conversation is None or conversation.tenant_id != tenant_id or conversation.contact_id != contact.id:
            raise HTTPException(status_code=422, detail="That conversation is not with this contact")
    now = utcnow()
    ticket = m.SupportTicket(
        id=str(uuid.uuid4()),
        reference=await desk.allocate_reference(db, when=now),
        tenant_id=tenant_id,
        created_by=claims["sub"],
        subject=desk.clean_text(data["subject"], min_len=2, max_len=200, label="Subject", allow_newlines=False),
        description=desk.clean_text(data["description"], min_len=2, max_len=8000, label="Description"),
        category=data["category"],
        priority=data.get("priority") or "normal",
        status="new",
        source=data.get("source") or "staff",
        contact_id=contact.id,
        conversation_id=conversation_id,
        created_at=now,
        updated_at=now,
    )
    desk.apply_sla(ticket)
    db.add(ticket)
    await db.flush()
    await desk._audit(
        db, tenant_id=tenant_id, actor=_actor(claims), action="support_ticket_created", entity="support_ticket", entity_id=ticket.id,
        before=None, after={"reference": ticket.reference, "source": ticket.source, "priority": ticket.priority}, ticket_id=ticket.id,
    )
    await _tell(db, tenant_id, [u for u in await _staff(db, tenant_id, _supervisors()) if u != claims["sub"]], "New support ticket", ticket)
    return ticket


async def change(db: AsyncSession, claims: dict, ticket: m.SupportTicket, data: dict) -> m.SupportTicket:
    tenant_id = claims["tenant_id"]
    before_assignee = ticket.assignee_user_id
    if "assignee_user_id" in data:
        target = data["assignee_user_id"] or None
        taking = target == claims["sub"] and before_assignee in (None, claims["sub"])
        if target != before_assignee and not taking:
            need(claims, "assign")
    if data.get("status"):
        await desk.apply_status(db, _actor(claims), ticket, data["status"])
    await desk.update_ticket(
        db, _actor(claims), ticket, status=None, priority=data.get("priority"), category=data.get("category"),
        assignee_user_id=data.get("assignee_user_id"), assignee_set="assignee_user_id" in data,
    )
    if data.get("satisfaction_rating") is not None:
        if ticket.status not in DONE:
            raise HTTPException(status_code=409, detail="Record the rating after the ticket is resolved")
        ticket.satisfaction_rating = data["satisfaction_rating"]
        ticket.updated_at = utcnow()
    if ticket.assignee_user_id and ticket.assignee_user_id not in (before_assignee, claims["sub"]):
        assignee = await db.get(m.User, ticket.assignee_user_id)
        if assignee and assignee.tenant_id == tenant_id:
            await _tell(db, tenant_id, [assignee.id], "A ticket was assigned to you", ticket)
    await db.flush()
    return ticket


async def escalate(db: AsyncSession, claims: dict, ticket: m.SupportTicket, reason: str) -> m.SupportTicket:
    if ticket.status in DONE:
        raise HTTPException(status_code=409, detail="Reopen the ticket before escalating it")
    await desk.add_internal_note(db, _desk_claims(claims), _actor(claims), ticket, f"Escalated: {reason}")
    if ticket.priority in ("low", "normal"):
        await desk.update_ticket(
            db, _actor(claims), ticket, status=None, priority="high", category=None, assignee_user_id=None, assignee_set=False
        )
    ticket.escalated_at = ticket.updated_at = utcnow()
    await db.flush()
    await _tell(db, claims["tenant_id"], await _staff(db, claims["tenant_id"], _supervisors()), "Ticket escalated", ticket)
    return ticket


async def reply(db: AsyncSession, claims: dict, ticket: m.SupportTicket, body: str) -> None:
    await desk.add_public_reply(db, _desk_claims(claims), _actor(claims), ticket, body, from_staff=True)


async def note(db: AsyncSession, claims: dict, ticket: m.SupportTicket, body: str) -> None:
    await desk.add_internal_note(db, _desk_claims(claims), _actor(claims), ticket, body)


async def alert_overdue(db: AsyncSession) -> int:
    """Job: tell the technician and supervisors once when a deadline passes."""
    from app.house_crm_inbox import house_tenant

    house = await house_tenant(db)
    if house is None:
        return 0
    rows = (
        await db.execute(
            select(m.SupportTicket).where(overdue_condition(utcnow()), m.SupportTicket.sla_alerted_at.is_(None)).limit(100)
        )
    ).scalars().all()
    if not rows:
        return 0
    supervisors = await _staff(db, house.id, _supervisors())
    house_ids = set((await db.execute(select(m.User.id).where(m.User.tenant_id == house.id))).scalars())
    for ticket in rows:
        assignee = [ticket.assignee_user_id] if ticket.assignee_user_id in house_ids else []
        await _tell(db, house.id, [*assignee, *supervisors], "Support ticket overdue", ticket)
        ticket.sla_alerted_at = utcnow()
    await db.flush()
    return len(rows)
