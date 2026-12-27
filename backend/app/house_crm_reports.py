"""Management figures for the CRM, all counted from the records. Nothing is estimated or stored.

Days are Ribdigi House's own days (its time zone). "In the period" means the thing happened then;
"now" figures (open, overdue, unread) are as of this moment. With a person chosen, only figures that
can be traced to a person are shown; the others are left empty, not guessed.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_campaigns as campaigns
from app import house_crm_contacts as contacts
from app import house_crm_quotes as quoting
from app import models as m
from app.desk_routing import rows_on_every_desk
from app.field_core import QUALIFIED
from app.honesty import money_json
from app.house_crm_access import CAPS, can
from app.house_crm_contacts import utcnow
from app.house_crm_tickets import DONE, overdue_condition

MONEY_ROLES = {"super_admin", "platform_owner", "platform_admin", "crm_manager"}
SOLD = ("posted", "sent", "partial", "paid", "overdue")
MAX_DAYS = 366


async def period(db: AsyncSession, tenant_id: str, start: date | None, end: date | None) -> tuple[date, date, datetime, datetime]:
    house = await db.get(m.Tenant, tenant_id)
    zone = ZoneInfo(house.timezone or "UTC")
    today = datetime.now(timezone.utc).astimezone(zone).date()
    end = end or today
    start = start or end - timedelta(days=29)
    if start > end:
        raise HTTPException(status_code=422, detail="The first day is after the last day")
    if (end - start).days >= MAX_DAYS:
        raise HTTPException(status_code=422, detail="Choose at most a year")

    def utc(day: date) -> datetime:
        return datetime.combine(day, time.min, zone).astimezone(timezone.utc).replace(tzinfo=None)

    return start, end, utc(start), utc(end + timedelta(days=1))


def _average_minutes(spans: list[float]) -> float | None:
    return round(sum(spans) / len(spans) / 60, 1) if spans else None


def _rate(part: int, whole: int) -> float | None:
    return round(part * 100 / whole, 1) if whole else None


async def _sales(db, tenant_id, since, until, person) -> dict:
    lead = m.MktProspect
    mine = [lead.assigned_to == person] if person else []
    created = (await db.execute(select(lead.status).where(lead.tenant_id == tenant_id, lead.created_at >= since, lead.created_at < until, *mine))).scalars().all()
    closed = (
        await db.execute(
            select(lead.status, func.count())
            .where(lead.tenant_id == tenant_id, lead.status.in_(("converted", "lost", "not_interested")), lead.status_changed_at >= since, lead.status_changed_at < until, *mine)
            .group_by(lead.status)
        )
    ).all()
    closed = dict(closed)
    won, lost = closed.get("converted", 0), closed.get("lost", 0) + closed.get("not_interested", 0)
    total = await db.scalar(select(func.count()).select_from(lead).where(lead.tenant_id == tenant_id, lead.created_at < until, *mine))
    quoted_by = [m.HcQuote.created_by == person] if person else []

    async def quote_sum(column, *extra):
        row = (
            await db.execute(
                select(func.count(), func.coalesce(func.sum(m.SalesQuotation.total_amount), 0))
                .select_from(m.HcQuote)
                .join(m.SalesQuotation, m.SalesQuotation.id == m.HcQuote.quotation_id)
                .where(m.HcQuote.tenant_id == tenant_id, column >= since, column < until, *quoted_by, *extra)
            )
        ).one()
        return row[0], money_json(round(float(row[1]), 2))

    quotes, quoted = await quote_sum(m.HcQuote.created_at)
    accepted, accepted_value = await quote_sum(m.HcQuote.accepted_at)
    return {
        "total_leads": int(total or 0),
        "new_leads": len(created),
        "qualified_leads": sum(1 for s in created if s in QUALIFIED),
        "won": won,
        "lost": lost,
        # Of the leads closed in the period, how many were won.
        "conversion_rate": _rate(won, won + lost),
        "quotations": quotes,
        "quotation_value": quoted,
        "closed_sales": accepted,
        "closed_sales_value": accepted_value,
    }


async def _revenue(db, tenant_id, since, until) -> dict:
    """Two separate things that must not be added together: software subscriptions, and services sold."""
    paid = await rows_on_every_desk(
        db,
        select(m.TenantBillingInvoice.currency, func.sum(m.TenantBillingInvoice.amount))
        .where(m.TenantBillingInvoice.status == "paid", m.TenantBillingInvoice.paid_at >= since, m.TenantBillingInvoice.paid_at < until)
        .group_by(m.TenantBillingInvoice.currency),
    )
    subscriptions: dict[str, float] = {}
    for currency, amount in paid:
        subscriptions[currency] = round(subscriptions.get(currency, 0) + float(amount or 0), 2)
    services = await db.scalar(
        select(func.coalesce(func.sum(m.SalesInvoice.total_amount * m.SalesInvoice.exchange_rate), 0)).where(
            m.SalesInvoice.tenant_id == tenant_id, m.SalesInvoice.status.in_(SOLD), m.SalesInvoice.posted_at >= since, m.SalesInvoice.posted_at < until
        )
    )
    house = await db.get(m.Tenant, tenant_id)
    return {
        "subscriptions": [{"currency": c, "amount": money_json(a)} for c, a in sorted(subscriptions.items())],
        "invoiced_sales": money_json(round(float(services or 0), 2)),
        "invoiced_currency": house.currency,
    }


async def _support(db, since, until, person) -> dict:
    t = m.SupportTicket
    mine = [t.assignee_user_id == person] if person else []

    async def count(*where):
        return int(await db.scalar(select(func.count()).select_from(t).where(*where, *mine)) or 0)

    created = (await db.execute(select(t.created_at, t.first_response_at).where(t.created_at >= since, t.created_at < until, *mine))).all()
    done_by = [t.resolved_by == person] if person else []
    resolved = (
        await db.execute(
            select(t.created_at, t.resolved_at, t.first_response_at, t.response_due_at, t.resolution_due_at, t.satisfaction_rating).where(
                t.resolved_at >= since, t.resolved_at < until, *done_by
            )
        )
    ).all()
    # Only tickets that had deadlines can meet or miss them.
    timed = [r for r in resolved if r.resolution_due_at is not None]
    met = [
        r for r in timed
        if r.resolved_at <= r.resolution_due_at and (r.response_due_at is None or (r.first_response_at or r.resolved_at) <= r.response_due_at)
    ]
    ratings = [r.satisfaction_rating for r in resolved if r.satisfaction_rating]
    return {
        "new_tickets": len(created),
        "open": await count(t.status.not_in(DONE)),
        "resolved": len(resolved),
        "overdue": await count(overdue_condition(utcnow())),
        "critical": await count(t.status.not_in(DONE), t.priority == "urgent"),
        "average_response_minutes": _average_minutes([(r.first_response_at - r.created_at).total_seconds() for r in created if r.first_response_at]),
        "average_resolution_minutes": _average_minutes([(r.resolved_at - r.created_at).total_seconds() for r in resolved]),
        "sla_compliance": _rate(len(met), len(timed)),
        "satisfaction": round(sum(ratings) / len(ratings), 2) if ratings else None,
    }


async def _whatsapp(db, tenant_id, since, until, person) -> tuple[dict, dict[str, list[float]]]:
    msg, chat = m.HcMessage, m.HcConversation
    rows = await db.stream(
        select(msg.conversation_id, msg.direction, msg.sent_by, msg.created_at, msg.status)
        .where(msg.tenant_id == tenant_id, msg.created_at >= since, msg.created_at < until, msg.direction.in_(("in", "out")))
        .order_by(msg.conversation_id, msg.created_at, msg.direction)
    )
    incoming = outgoing = 0
    active: set[str] = set()
    handled: set[str] = set()
    waiting: dict[str, datetime] = {}
    spans: dict[str, list[float]] = {}
    async for conversation_id, direction, sent_by, at, status in rows:
        if direction == "in":
            incoming += 1
            active.add(conversation_id)
            waiting.setdefault(conversation_id, at)
            continue
        if status == "failed":
            continue
        if not person or sent_by == person:
            outgoing += 1
            active.add(conversation_id)
        if sent_by:
            handled.add(conversation_id) if not person or sent_by == person else None
            started = waiting.pop(conversation_id, None)
            if started is not None:
                spans.setdefault(sent_by, []).append((at - started).total_seconds())
    mine = [chat.assignee_id == person] if person else []
    unread = await db.scalar(select(func.coalesce(func.sum(chat.unread_count), 0)).where(chat.tenant_id == tenant_id, *mine))
    replies = spans.get(person, []) if person else [s for values in spans.values() for s in values]
    return (
        {
            "incoming": None if person else incoming,
            "outgoing": outgoing,
            "unread": int(unread or 0),
            "active_conversations": len(handled) if person else len(active),
            "handled_by_staff": len(handled),
            # From a customer's first unanswered message to a person's reply.
            "average_response_minutes": _average_minutes(replies),
        },
        spans,
    )


async def _marketing(db, tenant_id, since, until, person) -> dict:
    where = [m.HcCampaign.tenant_id == tenant_id, m.HcCampaign.started_at >= since, m.HcCampaign.started_at < until]
    if person:
        where.append(m.HcCampaign.created_by == person)
    rows = (await db.execute(select(m.HcCampaign).where(*where))).scalars().all()
    totals = {"campaigns": len(rows), "sent": 0, "delivered": 0, "read": 0, "failed": 0, "replies": 0, "opt_outs": 0, "leads": 0, "sales": 0, "sales_value": 0.0}
    for row in rows:
        found = await campaigns.results(db, row)
        for key in totals:
            if key != "campaigns":
                totals[key] += found[key]
    totals["sales_value"] = money_json(round(totals["sales_value"], 2))
    totals["delivery_rate"] = _rate(totals["delivered"], totals["sent"])
    totals["read_rate"] = _rate(totals["read"], totals["sent"])
    return totals


async def _staff(db, tenant_id, since, until, person, spans) -> list[dict]:
    where = [m.User.tenant_id == tenant_id, m.User.role.in_(sorted(CAPS))]
    if person:
        where.append(m.User.id == person)
    users = (await db.execute(select(m.User.id, m.User.full_name, m.User.is_active).where(*where).order_by(m.User.full_name))).all()

    async def grouped(column, *conditions, value=None):
        statement = select(column, value if value is not None else func.count()).where(*conditions).group_by(column)
        return {k: v for k, v in (await db.execute(statement)).all() if k}

    lead, task, ticket = m.MktProspect, m.MktTask, m.SupportTicket
    leads = await grouped(lead.registered_by, lead.tenant_id == tenant_id, lead.created_at >= since, lead.created_at < until)
    followed = await grouped(task.completed_by, task.tenant_id == tenant_id, task.status == "done", task.completed_at >= since, task.completed_at < until)
    solved = await grouped(ticket.resolved_by, ticket.resolved_at >= since, ticket.resolved_at < until)
    rated = await grouped(ticket.resolved_by, ticket.resolved_at >= since, ticket.resolved_at < until, ticket.satisfaction_rating.is_not(None), value=func.avg(ticket.satisfaction_rating))
    won = await grouped(m.HcQuote.created_by, m.HcQuote.tenant_id == tenant_id, m.HcQuote.accepted_at >= since, m.HcQuote.accepted_at < until)
    out = []
    for user_id, name, active in users:
        row = {
            "id": user_id,
            "name": name,
            "leads": leads.get(user_id, 0),
            "follow_ups": followed.get(user_id, 0),
            "tickets_resolved": solved.get(user_id, 0),
            "average_response_minutes": _average_minutes(spans.get(user_id, [])),
            "sales_closed": won.get(user_id, 0),
            "satisfaction": round(float(rated[user_id]), 2) if user_id in rated else None,
        }
        # Someone who has left stays only while the period has work of theirs.
        if active or any(row[k] for k in ("leads", "follow_ups", "tickets_resolved", "sales_closed")):
            out.append(row)
    return out


async def build(db: AsyncSession, claims: dict, *, start: date | None, end: date | None, person: str | None) -> dict:
    tenant_id = claims["tenant_id"]
    start, end, since, until = await period(db, tenant_id, start, end)
    everyone = can(claims, "view_all")
    if person and not everyone and person != claims["sub"]:
        raise HTTPException(status_code=403, detail="You may only see your own figures")
    if person:
        await contacts.get_member(db, tenant_id, person)
    whatsapp, spans = await _whatsapp(db, tenant_id, since, until, person)
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "person": person,
        "currency": await quoting.house_currency(db, tenant_id),
        "sales": await _sales(db, tenant_id, since, until, person),
        # Money across the business is for the owner and the CRM manager, and cannot be split by person.
        "revenue": await _revenue(db, tenant_id, since, until) if claims.get("role") in MONEY_ROLES and not person else None,
        "support": await _support(db, since, until, person),
        "whatsapp": whatsapp,
        "marketing": await _marketing(db, tenant_id, since, until, person),
        "staff": await _staff(db, tenant_id, since, until, person, spans) if everyone else None,
    }
