"""CRM automation: when something happens, and it matches, do a short list of things.

The ERP's ``automation.py`` is a different thing: each company's fixed scan-and-notify rules. This one
acts on Ribdigi House CRM records and can send WhatsApp templates, so it has its own approval and log.

* A rule acts only on what happens after it is switched on, and once per event.
* It never reacts to records any rule created, so rules cannot set each other off.
* It runs with the permissions of the person who last wrote it, checked every time.
* Switching it on needs the approval permission; changing it switches it off.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import field_leads
from app import house_crm_contacts as contacts
from app import house_crm_inbox as inbox
from app import house_crm_tickets as tickets
from app import models as m
from app import notifications as notifications_svc
from app.desk_routing import rows_on_every_desk
from app.field_schemas import MarketerStatusValue, TaskCreate
from app.house_crm_access import CAPS, can
from app.house_crm_contacts import iso, utcnow

logger = logging.getLogger("ribdigi.house_crm")

TRIGGERS = {
    "new_message": "A WhatsApp message arrives",
    "new_customer": "A new contact is added",
    "new_lead": "A new lead is registered",
    "new_ticket": "A support ticket is opened",
    "ticket_status": "A ticket reaches a status",
    "new_quotation": "A quotation is made",
    "quotation_accepted": "A quotation is accepted",
    "follow_up_due": "A follow-up falls due",
    "customer_inactive": "A customer has gone quiet",
    "renewal_approaching": "An ERP subscription is about to end",
}
# What each action needs the rule's author to be allowed to do.
ACTIONS = {
    "send_template": "inbox",
    "assign": "assign",
    "create_lead": "leads",
    "create_ticket": "tickets",
    "notify": "automation",
    "create_followup": "leads",
    "set_lead_stage": "leads",
    "escalate_ticket": "tickets",
}
CONDITIONS = {"customer_category", "industry", "lead_source", "ticket_category", "priority", "lead_stage", "assignee", "hours", "consent"}
OWNER_ROLES = {"super_admin", "platform_owner"}
MAX_ATTEMPTS = 3
LOOKBACK = timedelta(hours=48)
PER_PASS = 100


# ------------------------------------------------------------------ the rules


def serialize(row: m.HcAutomation, names: dict, runs: dict | None = None) -> dict:
    return {
        "id": row.id, "name": row.name, "trigger": row.trigger, "conditions": row.conditions or {}, "actions": row.actions or [],
        "enabled": row.enabled, "created_by": names.get(row.created_by), "enabled_by": names.get(row.enabled_by),
        "enabled_at": iso(row.enabled_at), "runs": (runs or {}).get(row.id, {}),
    }


async def _get(db: AsyncSession, tenant_id: str, automation_id: str) -> m.HcAutomation:
    row = await db.get(m.HcAutomation, automation_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Rule not found")
    return row


async def search(db: AsyncSession, tenant_id: str) -> list[dict]:
    rows = (await db.execute(select(m.HcAutomation).where(m.HcAutomation.tenant_id == tenant_id).order_by(m.HcAutomation.name))).scalars().all()
    names = await contacts.staff_names(db, tenant_id, [u for r in rows for u in (r.created_by, r.enabled_by)])
    counts: dict[str, dict] = {}
    for automation_id, status, count in (
        await db.execute(
            select(m.HcAutomationRun.automation_id, m.HcAutomationRun.status, func.count())
            .where(m.HcAutomationRun.tenant_id == tenant_id, m.HcAutomationRun.status != "unmatched")
            .group_by(m.HcAutomationRun.automation_id, m.HcAutomationRun.status)
        )
    ).all():
        counts.setdefault(automation_id, {})[status] = count
    return [serialize(r, names, counts) for r in rows]


def check(claims: dict, trigger: str, conditions: dict, actions: list[dict]) -> None:
    if trigger not in TRIGGERS:
        raise HTTPException(status_code=422, detail="Choose when the rule runs")
    unknown = set(conditions) - CONDITIONS - {"ticket_status", "days"}
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown condition: {sorted(unknown)[0]}")
    if trigger == "ticket_status" and not conditions.get("ticket_status"):
        raise HTTPException(status_code=422, detail="Choose the ticket status")
    if trigger in {"customer_inactive", "renewal_approaching"} and not 1 <= int(conditions.get("days") or 0) <= 365:
        raise HTTPException(status_code=422, detail="Give the number of days, from 1 to 365")
    if not actions:
        raise HTTPException(status_code=422, detail="Choose at least one thing to do")
    need_fields = {
        "send_template": ("template_name",), "assign": ("user_id",), "create_ticket": ("subject", "category"), "notify": ("message",),
        "create_followup": ("days",), "set_lead_stage": ("stage",), "escalate_ticket": ("reason",), "create_lead": (),
    }
    for action in actions:
        kind = action.get("type")
        if kind not in ACTIONS:
            raise HTTPException(status_code=422, detail="Unknown action")
        if not can(claims, ACTIONS[kind]):
            raise HTTPException(status_code=403, detail=f"Your role may not set up “{kind.replace('_', ' ')}”")
        missing = [f for f in need_fields[kind] if action.get(f) in (None, "")]
        if missing:
            raise HTTPException(status_code=422, detail=f"“{kind.replace('_', ' ')}” needs: {', '.join(missing).replace('_', ' ')}")
        if kind == "set_lead_stage" and action["stage"] not in MarketerStatusValue.__args__:
            raise HTTPException(status_code=422, detail="Unknown lead stage")
        if kind == "create_ticket" and action["category"] not in {c["code"] for c in tickets.categories()}:
            raise HTTPException(status_code=422, detail="Choose a ticket category")


async def save(db: AsyncSession, claims: dict, data: dict, automation_id: str | None = None) -> dict:
    tenant_id = claims["tenant_id"]
    actions = [{k: v for k, v in a.items() if v is not None} for a in data["actions"]]
    conditions = {k: v for k, v in (data.get("conditions") or {}).items() if v not in (None, "", [])}
    check(claims, data["trigger"], conditions, actions)
    for action in actions:
        if action["type"] == "assign":
            await _member(db, tenant_id, action["user_id"])
    row = await _get(db, tenant_id, automation_id) if automation_id else None
    if row is None:
        row = m.HcAutomation(id=str(uuid.uuid4()), tenant_id=tenant_id, created_at=utcnow())
        db.add(row)
    row.name, row.trigger, row.conditions, row.actions = data["name"], data["trigger"], conditions, actions
    # The author is whoever last wrote it; a changed rule has to be switched on again.
    row.created_by, row.enabled, row.enabled_at, row.enabled_by = claims["sub"], False, None, None
    await db.flush()
    await contacts.audit(db, claims, "automation_saved", "hc_automation", row.id, {"name": row.name, "trigger": row.trigger})
    return serialize(row, await contacts.staff_names(db, tenant_id, [row.created_by]))


async def enable(db: AsyncSession, claims: dict, automation_id: str, on: bool) -> dict:
    row = await _get(db, claims["tenant_id"], automation_id)
    if on and not row.enabled:
        # A rule that messages customers needs a second person, as a campaign does.
        sends = any(a.get("type") == "send_template" for a in row.actions or [])
        if sends and row.created_by == claims["sub"] and claims.get("role") not in OWNER_ROLES:
            raise HTTPException(status_code=403, detail="Somebody else has to switch on a rule that sends messages")
        row.enabled, row.enabled_at, row.enabled_by = True, utcnow(), claims["sub"]
    elif not on:
        row.enabled = False
    await contacts.audit(db, claims, "automation_on" if on else "automation_off", "hc_automation", row.id)
    return serialize(row, await contacts.staff_names(db, claims["tenant_id"], [row.created_by, row.enabled_by]))


async def runs(db: AsyncSession, tenant_id: str, automation_id: str) -> list[dict]:
    await _get(db, tenant_id, automation_id)
    rows = (
        await db.execute(
            select(m.HcAutomationRun)
            .where(m.HcAutomationRun.automation_id == automation_id, m.HcAutomationRun.status != "unmatched")
            .order_by(m.HcAutomationRun.created_at.desc()).limit(100)
        )
    ).scalars()
    return [
        {"id": r.id, "subject_type": r.subject_type, "status": r.status, "attempts": r.attempts, "log": r.log or [], "error": r.error, "created_at": iso(r.created_at), "finished_at": iso(r.finished_at)}
        for r in rows
    ]


async def _member(db: AsyncSession, tenant_id: str, user_id: str) -> m.User:
    user = await db.get(m.User, user_id)
    if user is None or user.tenant_id != tenant_id or not user.is_active or user.role not in CAPS:
        raise HTTPException(status_code=422, detail="Choose a member of the CRM team")
    return user


# ------------------------------------------------------------------ what happened


async def _candidates(db: AsyncSession, rule: m.HcAutomation, since: datetime) -> list[tuple[str, str, str]]:
    """(dedupe key, subject type, subject id) for events the rule might act on, oldest first."""
    tenant_id, now = rule.tenant_id, utcnow()
    conditions = rule.conditions or {}
    limit = 2000

    async def ids(statement):
        return (await db.execute(statement.limit(limit))).all()

    if rule.trigger == "new_message":
        rows = await ids(
            select(m.HcMessage.conversation_id, m.HcMessage.created_at)
            .where(m.HcMessage.tenant_id == tenant_id, m.HcMessage.direction == "in", m.HcMessage.created_at >= since)
            .order_by(m.HcMessage.created_at)
        )
        # Once a day for each chat, however many messages arrive.
        return list({f"{c}:{at:%Y-%m-%d}": (f"{c}:{at:%Y-%m-%d}", "conversation", c) for c, at in rows}.values())
    simple = {
        "new_customer": (m.HcContact, m.HcContact.created_at, "contact", [m.HcContact.status == "active"]),
        "new_lead": (m.MktProspect, m.MktProspect.created_at, "lead", []),
        "new_ticket": (m.SupportTicket, m.SupportTicket.created_at, "ticket", []),
        "new_quotation": (m.HcQuote, m.HcQuote.created_at, "quote", []),
    }
    if rule.trigger in simple:
        model, column, kind, extra = simple[rule.trigger]
        rows = await ids(select(model.id).where(model.tenant_id == tenant_id, column >= since, *extra).order_by(column))
        return [(r[0], kind, r[0]) for r in rows]
    if rule.trigger == "ticket_status":
        status = conditions.get("ticket_status")
        rows = await ids(
            select(m.SupportTicket.id).where(m.SupportTicket.tenant_id == tenant_id, m.SupportTicket.status == status, m.SupportTicket.updated_at >= since).order_by(m.SupportTicket.updated_at)
        )
        return [(f"{r[0]}:{status}", "ticket", r[0]) for r in rows]
    if rule.trigger == "quotation_accepted":
        rows = await ids(
            select(m.HcQuote.id)
            .join(m.SalesQuotation, m.SalesQuotation.id == m.HcQuote.quotation_id)
            .where(m.HcQuote.tenant_id == tenant_id, m.SalesQuotation.status.in_(("accepted", "converted")), m.SalesQuotation.updated_at >= since)
            .order_by(m.SalesQuotation.updated_at)
        )
        return [(r[0], "quote", r[0]) for r in rows]
    if rule.trigger == "follow_up_due":
        rows = await ids(
            select(m.MktTask.id, m.MktTask.due_at)
            .where(m.MktTask.tenant_id == tenant_id, m.MktTask.status == "open", m.MktTask.due_at >= since, m.MktTask.due_at <= now)
            .order_by(m.MktTask.due_at)
        )
        return [(f"{i}:{due:%Y%m%d%H%M}", "task", i) for i, due in rows]
    days = timedelta(days=int(conditions.get("days") or 1))
    if rule.trigger == "customer_inactive":
        # Only people who crossed the line after the rule could see it: no flood of old records.
        rows = await ids(
            select(m.HcContact.id, m.HcContact.last_contact_at)
            .where(m.HcContact.tenant_id == tenant_id, m.HcContact.status == "active", m.HcContact.last_contact_at <= now - days, m.HcContact.last_contact_at >= since - days)
            .order_by(m.HcContact.last_contact_at)
        )
        return [(f"{i}:{last:%Y-%m-%d}", "contact", i) for i, last in rows]
    # renewal_approaching
    linked = await ids(
        select(m.HcContact.id, m.HcContact.linked_tenant_id).where(m.HcContact.tenant_id == tenant_id, m.HcContact.status == "active", m.HcContact.linked_tenant_id.is_not(None))
    )
    if not linked:
        return []
    companies = await rows_on_every_desk(
        db, select(m.Tenant.id, m.Tenant.status, m.Tenant.trial_ends_at, m.Tenant.subscription_ends_at).where(m.Tenant.id.in_([c for _, c in linked]))
    )
    ends = {}
    for row in companies:
        end = row.trial_ends_at if row.status == "trial" else row.subscription_ends_at
        if end is not None:
            end = end.replace(tzinfo=None)
            if now <= end <= now + days:
                ends[row.id] = end
    return [(f"{contact}:{ends[company]:%Y-%m-%d}", "contact", contact) for contact, company in linked if company in ends]


async def _context(db: AsyncSession, tenant_id: str, kind: str, subject_id: str) -> dict:
    """The records around an event: contact, chat, ticket, lead."""
    out: dict = {"contact": None, "conversation": None, "ticket": None, "lead": None}

    async def own(model, record_id):
        row = await db.get(model, record_id, populate_existing=True) if record_id else None
        return row if row is not None and row.tenant_id == tenant_id else None

    if kind == "conversation":
        out["conversation"] = await own(m.HcConversation, subject_id)
        out["contact"] = await own(m.HcContact, out["conversation"].contact_id if out["conversation"] else None)
    elif kind == "contact":
        out["contact"] = await own(m.HcContact, subject_id)
    elif kind == "ticket":
        out["ticket"] = await own(m.SupportTicket, subject_id)
        if out["ticket"]:
            out["contact"] = await own(m.HcContact, out["ticket"].contact_id)
            out["conversation"] = await own(m.HcConversation, out["ticket"].conversation_id)
    elif kind == "quote":
        quote = await own(m.HcQuote, subject_id)
        out["contact"] = await own(m.HcContact, quote.contact_id if quote else None)
    else:
        if kind == "task":
            task = await own(m.MktTask, subject_id)
            subject_id = task.prospect_id if task else None
        out["lead"] = await own(m.MktProspect, subject_id)
        if out["lead"]:
            out["contact"] = (
                await db.execute(select(m.HcContact).where(m.HcContact.tenant_id == tenant_id, m.HcContact.linked_prospect_id == out["lead"].id).limit(1))
            ).scalar_one_or_none()
    if out["lead"] is None and out["contact"] is not None:
        out["lead"] = await own(m.MktProspect, out["contact"].linked_prospect_id)
    return out


async def _matches(db: AsyncSession, tenant_id: str, conditions: dict, context: dict) -> bool:
    contact, conversation, ticket, lead = context["contact"], context["conversation"], context["ticket"], context["lead"]
    for key, wanted in conditions.items():
        if key in {"ticket_status", "days"}:
            continue
        if key == "hours":
            zone = ZoneInfo((await db.get(m.Tenant, tenant_id)).timezone or "UTC")
            local = datetime.now(timezone.utc).astimezone(zone)
            inside = local.weekday() < 5 and 8 <= local.hour < 17  # Monday to Friday, 8 to 5
            if inside != (wanted == "inside"):
                return False
            continue
        if key == "consent":
            if contact is None or bool(contact.marketing_consent and not contact.opted_out_at) != bool(wanted):
                return False
            continue
        if key == "customer_category":
            found = contact.category if contact else None
        elif key == "industry":
            found, wanted = ((contact.industry if contact else None) or "").lower(), str(wanted).lower()
        elif key == "lead_source":
            found = lead.source if lead and lead.source else (contact.source if contact else None)
        elif key == "ticket_category":
            found = ticket.category if ticket else None
        elif key == "priority":
            found = ticket.priority if ticket else (conversation.priority if conversation else None)
        elif key == "lead_stage":
            found = lead.status if lead else None
        else:  # assignee
            found = ticket.assignee_user_id if ticket else conversation.assignee_id if conversation else lead.assigned_to if lead else None
        if found != wanted:
            return False
    return True


# ------------------------------------------------------------------ doing


async def _act(db: AsyncSession, run: m.HcAutomationRun, index: int, action: dict, claims: dict, context: dict) -> tuple[str, str | None]:
    """Do one thing. Returns what was done and the id of any record made."""
    kind = action["type"]
    tenant_id = claims["tenant_id"]
    contact, conversation, ticket, lead = context["contact"], context["conversation"], context["ticket"], context["lead"]
    if not can(claims, ACTIONS[kind]):
        raise HTTPException(status_code=403, detail="The person who wrote this rule may no longer do this")

    def needs(value, what: str):
        if value is None:
            raise HTTPException(status_code=409, detail=f"There is no {what} for this event")
        return value

    if kind == "send_template":
        # Consent and opt-out are enforced where the template is built.
        needs(contact, "contact")
        thread = conversation or await inbox.thread_for(db, tenant_id, contact, status="resolved")
        from app.house_crm_campaigns import personalise

        message, _code = await inbox.deliver(
            db, thread, contact, client_ref=f"a-{run.id}-{index}", sent_by=None, by_person=False,
            template=(action["template_name"], action.get("language") or "en", personalise(action.get("params") or [], contact)),
        )
        if message.status == "failed":
            raise HTTPException(status_code=502, detail=message.error)
        return f"Sent {action['template_name']} to {contact.name}", None
    if kind == "assign":
        user = await _member(db, tenant_id, action["user_id"])
        if ticket is not None:
            await tickets.change(db, claims, ticket, {"assignee_user_id": user.id})
        elif conversation is not None:
            conversation.assignee_id, conversation.updated_at = user.id, utcnow()
            conversation.ai_paused, conversation.ai_note = True, "Assigned to a person"
        elif lead is not None:
            lead.assigned_to, lead.updated_at = user.id, utcnow()
        elif contact is not None:
            contact.sales_owner_id = user.id
        else:
            needs(None, "record to assign")
        return f"Assigned to {user.full_name}", None
    if kind == "create_lead":
        needs(contact, "contact")
        if contact.linked_prospect_id:
            return "There was already a lead", None
        row = await contacts.make_lead(db, claims, contact)
        context["lead"] = row
        return f"Lead {row.reference} created", row.id
    if kind == "create_ticket":
        needs(contact, "contact")
        row = await tickets.create(
            db, claims,
            {"contact_id": contact.id, "subject": action["subject"], "description": action.get("description") or action["subject"], "category": action["category"], "priority": action.get("priority"), "source": "automation"},
        )
        return f"Ticket {row.reference} opened", row.id
    if kind == "create_followup":
        needs(lead, "lead")
        due = datetime.now(timezone.utc) + timedelta(days=int(action["days"]))
        task = await field_leads.create_task(
            db, lead, TaskCreate(prospect_id=lead.id, due_at=due, notes=action.get("notes")), actor_id=claims["sub"], marketer_id=None
        )
        return "Follow-up planned", task.id
    if kind == "set_lead_stage":
        needs(lead, "lead")
        await field_leads.change_status(db, lead, action["stage"], note=None, actor_id=claims["sub"], marketer_id=None, quiet=True)
        return f"Lead moved to {action['stage'].replace('_', ' ')}", None
    if kind == "escalate_ticket":
        needs(ticket, "ticket")
        await tickets.escalate(db, claims, ticket, action["reason"])
        return "Ticket escalated", None
    about = contact.name if contact else ticket.subject if ticket else lead.business_name if lead else ""
    await notifications_svc.create_notification(
        db, tenant_id=tenant_id, roles=sorted(r for r, caps in CAPS.items() if "approve" in caps), title="CRM rule",
        message=f"{action['message']} {about}".strip()[:400], entity_type="hc_automation_run", entity_id=run.id, send_email=False,
    )
    return "Managers told", None


async def _run(db: AsyncSession, run_id: str) -> None:
    run = await db.get(m.HcAutomationRun, run_id, populate_existing=True)
    rule = await db.get(m.HcAutomation, run.automation_id, populate_existing=True)
    if rule is None or not rule.enabled:
        run.status, run.finished_at = "skipped", utcnow()
        await db.commit()
        return
    author = await db.get(m.User, rule.created_by)
    claims = {
        "sub": rule.created_by, "tenant_id": rule.tenant_id,
        "role": author.role if author and author.is_active and "automation" in CAPS.get(author.role, ()) else None,
    }
    actions = list(rule.actions or [])
    tenant_id, name, automation_id = rule.tenant_id, rule.name, rule.id
    try:
        context = await _context(db, tenant_id, run.subject_type, run.subject_id)
        for index in range(run.done_actions, len(actions)):
            done, created = await _act(db, run, index, actions[index], claims, context)
            run.done_actions = index + 1
            run.log = [*(run.log or []), done]
            if created:
                run.created_ids = [*(run.created_ids or []), created]
            await db.commit()
        run.status, run.error, run.finished_at = "done", None, utcnow()
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        if not isinstance(exc, HTTPException):
            logger.exception("Automation %s run %s failed", automation_id, run_id)
        await db.rollback()
        run = await db.get(m.HcAutomationRun, run_id, populate_existing=True)
        found = exc.detail if isinstance(exc, HTTPException) else type(exc).__name__
        run.error = str(found.get("message") if isinstance(found, dict) else found)[:300]
        run.attempts += 1
        run.status = "failed" if run.attempts >= MAX_ATTEMPTS else "pending"
        run.finished_at = utcnow()
        if run.status == "failed":
            await notifications_svc.create_notification(
                db, tenant_id=tenant_id, roles=sorted(r for r, caps in CAPS.items() if "approve" in caps), title="A CRM rule failed",
                message=f"{name}: {run.error}"[:400], entity_type="hc_automation_run", entity_id=run.id, send_email=False,
            )
        await db.commit()


async def _collect(db: AsyncSession, rule: m.HcAutomation) -> int:
    """Note the new events a rule has to act on."""
    since = max(rule.enabled_at, utcnow() - LOOKBACK)
    found = await _candidates(db, rule, since)
    if not found:
        return 0
    seen = set(
        (await db.execute(select(m.HcAutomationRun.dedupe_key).where(m.HcAutomationRun.automation_id == rule.id, m.HcAutomationRun.dedupe_key.in_([k for k, _, _ in found])))).scalars()
    )
    made_by_rules = {
        record
        for ids in (
            await db.execute(
                select(m.HcAutomationRun.created_ids).where(
                    m.HcAutomationRun.tenant_id == rule.tenant_id,
                    m.HcAutomationRun.created_ids.is_not(None),
                    m.HcAutomationRun.created_at >= utcnow() - timedelta(days=400),
                )
            )
        ).scalars()
        for record in ids or []
    }
    added = 0
    rule_id, tenant_id, conditions = rule.id, rule.tenant_id, dict(rule.conditions or {})
    for key, kind, subject_id in found:
        if key in seen or subject_id in made_by_rules or added >= PER_PASS:
            continue
        matched = await _matches(db, tenant_id, conditions, await _context(db, tenant_id, kind, subject_id))
        db.add(
            m.HcAutomationRun(
                id=str(uuid.uuid4()), tenant_id=tenant_id, automation_id=rule_id, dedupe_key=key, subject_type=kind, subject_id=subject_id,
                # An event that did not match is remembered, so it is not looked at again; it is not shown as a run.
                status="pending" if matched else "unmatched", attempts=0, done_actions=0, created_at=utcnow(),
            )
        )
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()  # another worker noted it first
            continue
        added += 1
    return added


async def _prune(db: AsyncSession) -> None:
    """Forget events that matched nothing once they are too old to be looked at again."""
    renewals = select(m.HcAutomation.id).where(m.HcAutomation.trigger == "renewal_approaching")
    await db.execute(
        delete(m.HcAutomationRun).where(
            m.HcAutomationRun.status == "unmatched",
            m.HcAutomationRun.created_at < utcnow() - timedelta(days=7),
            m.HcAutomationRun.automation_id.not_in(renewals),
        )
    )


async def run_due(db: AsyncSession) -> int:
    await _prune(db)
    rules = (await db.execute(select(m.HcAutomation.id).where(m.HcAutomation.enabled.is_(True)))).scalars().all()
    for rule_id in rules:
        try:
            await _collect(db, await db.get(m.HcAutomation, rule_id, populate_existing=True))
        except Exception:  # noqa: BLE001
            logger.exception("Automation %s could not look for events", rule_id)
            await db.rollback()
    # A run a stopped worker left half done is not repeated: part of it may already have happened.
    for run in (
        await db.execute(select(m.HcAutomationRun).where(m.HcAutomationRun.status == "running", m.HcAutomationRun.finished_at < utcnow() - timedelta(minutes=15)))
    ).scalars().all():
        run.status, run.error = "failed", "Stopped part way; check what was done"
    await db.commit()
    waiting = (
        await db.execute(
            select(m.HcAutomationRun)
            .where(m.HcAutomationRun.status == "pending")
            .order_by(m.HcAutomationRun.created_at)
            .limit(PER_PASS)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for run in waiting:
        run.status, run.finished_at = "running", utcnow()  # claimed
    ids = [run.id for run in waiting]
    await db.commit()
    for run_id in ids:
        await _run(db, run_id)
    return len(ids)
