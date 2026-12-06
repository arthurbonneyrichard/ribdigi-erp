"""Company automation rules: a condition, who to tell, and a cooldown.

Each run evaluates the condition with read-only queries scoped to the tenant. If something matches
it sends ONE summary notification (not one per record). The same set of matches is not announced
again until the cooldown has passed, and a rule that fails five runs in a row switches itself off
and says so. Every evaluation is written to ``automation_runs``.

In-app notifications are visible to the whole company; ``recipient_roles`` decides who also gets
the email/SMS copy, following each person's own notification preferences.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import notifications as notifications_svc
from app.honesty import money_json, require_honest_narrative

logger = logging.getLogger(__name__)

MAX_FAILURES = 5
MAX_RULES = 50
SHOW = 5  # names listed in the message before "and N more"

# trigger -> (label, notification category, allowed params with (min, max, default))
TRIGGERS: dict[str, dict] = {
    "low_stock": {
        "label": "Product at or below its reorder level",
        "category": "low_stock",
        "params": {},
    },
    "expiring_batches": {
        "label": "Stock expiring soon",
        "category": "batch_expiry",
        "params": {"days": (1, 365, 30)},
    },
    "overdue_receivables": {
        "label": "Customer invoices overdue",
        "category": "payment_due",
        "params": {"days_overdue": (1, 365, 7), "min_balance": (0, 1_000_000_000, 0)},
    },
    "pending_expense_approvals": {
        "label": "Expenses waiting for approval",
        "category": "expense_approval",
        "params": {"hours": (1, 720, 24)},
    },
    "delayed_kitchen_tickets": {
        "label": "Restaurant kitchen or bar order waiting too long",
        "category": "system",
        "params": {"minutes": (1, 240, 20)},
    },
    "crm_followups_due": {
        "label": "Lead follow-ups due",
        "category": "system",
        "params": {},
    },
}


def clean_params(trigger: str, raw: dict | None) -> dict:
    spec = TRIGGERS.get(trigger)
    if spec is None:
        raise HTTPException(status_code=422, detail=f"trigger must be one of {sorted(TRIGGERS)}")
    raw = raw or {}
    unknown = set(raw) - set(spec["params"])
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown settings for this rule: {sorted(unknown)}")
    out = {}
    for key, (lo, hi, default) in spec["params"].items():
        value = raw.get(key, default)
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"{key} must be a number")
        if number != number or number in (float("inf"), float("-inf")) or not lo <= number <= hi:
            raise HTTPException(status_code=422, detail=f"{key} must be between {lo} and {hi}")
        out[key] = int(number) if float(number).is_integer() else number
    return out


async def clean_roles(db: AsyncSession, tenant_id: str, roles: list[str]) -> list[str]:
    from app import rbac

    out: list[str] = []
    for r in roles:
        key = str(r).strip().lower()
        if rbac.is_platform_role(key):
            raise HTTPException(status_code=422, detail="Platform roles cannot receive company alerts")
        if key and key not in out:
            out.append(key)
    if not out:
        raise HTTPException(status_code=422, detail="Choose at least one role to notify")
    return out


# ---- evaluators: each returns [(entity_id, label)] -------------------------------------

async def _low_stock(db, tenant_id, p):
    rows = (
        await db.execute(
            select(m.Product).where(
                m.Product.tenant_id == tenant_id,
                m.Product.is_active.is_(True),
                m.Product.reorder_level > 0,
                m.Product.stock_qty <= m.Product.reorder_level,
            )
        )
    ).scalars()
    return [(x.id, f"{x.name} ({money_json(x.stock_qty):g} left)") for x in rows]


async def _expiring_batches(db, tenant_id, p):
    horizon = datetime.utcnow() + timedelta(days=p["days"])
    rows = (
        await db.execute(
            select(m.ProductBatch, m.Product.name)
            .join(m.Product, m.Product.id == m.ProductBatch.product_id)
            .where(
                m.ProductBatch.tenant_id == tenant_id,
                m.ProductBatch.quantity > 0,
                m.ProductBatch.expiry_date.is_not(None),
                m.ProductBatch.expiry_date <= horizon,
            )
            .order_by(m.ProductBatch.expiry_date.asc())
        )
    ).all()
    return [(b.id, f"{n} lot {b.batch_number} ({b.expiry_date.date().isoformat()})") for b, n in rows]


async def _overdue_receivables(db, tenant_id, p):
    cutoff = datetime.utcnow() - timedelta(days=p["days_overdue"])
    rows = (
        await db.execute(
            select(m.SalesInvoice).where(
                m.SalesInvoice.tenant_id == tenant_id,
                m.SalesInvoice.status.in_(("posted", "sent", "partial", "overdue")),
                m.SalesInvoice.due_date.is_not(None),
                m.SalesInvoice.due_date <= cutoff,
                (m.SalesInvoice.total_amount - m.SalesInvoice.paid_amount) > p["min_balance"],
            )
        )
    ).scalars()
    return [
        (x.id, f"{x.invoice_number} ({money_json(float(x.total_amount) - float(x.paid_amount)):g} owed)")
        for x in rows
    ]


async def _pending_expense_approvals(db, tenant_id, p):
    cutoff = datetime.utcnow() - timedelta(hours=p["hours"])
    rows = (
        await db.execute(
            select(m.Expense).where(
                m.Expense.tenant_id == tenant_id,
                m.Expense.status == "pending",
                m.Expense.created_at <= cutoff,
            )
        )
    ).scalars()
    return [(x.id, f"{x.category} {money_json(x.amount):g}") for x in rows]


async def _crm_followups_due(db, tenant_id, p):
    rows = (
        await db.execute(
            select(m.CrmLead).where(
                m.CrmLead.tenant_id == tenant_id,
                m.CrmLead.status.in_(("new", "contacted", "qualified", "proposal")),
                m.CrmLead.next_follow_up.is_not(None),
                m.CrmLead.next_follow_up <= datetime.utcnow().date(),
            )
        )
    ).scalars()
    return [(x.id, f"{x.name} (due {x.next_follow_up.isoformat()})") for x in rows]


async def _delayed_kitchen_tickets(db, tenant_id, p):
    cutoff = datetime.utcnow() - timedelta(minutes=p["minutes"])
    rows = (
        await db.execute(
            select(m.RestaurantKitchenTicket, m.RestaurantOrder.order_number)
            .join(m.RestaurantOrder, m.RestaurantOrder.id == m.RestaurantKitchenTicket.order_id)
            .where(
                m.RestaurantKitchenTicket.tenant_id == tenant_id,
                m.RestaurantKitchenTicket.status.in_(("queued", "preparing")),
                m.RestaurantKitchenTicket.created_at <= cutoff,
                m.RestaurantOrder.status.notin_(("completed", "cancelled", "void", "voided")),
            )
            .order_by(m.RestaurantKitchenTicket.created_at.asc())
        )
    ).all()
    now = datetime.utcnow()
    return [
        (t.id, f"{num} at {t.station} ({int((now - t.created_at).total_seconds() // 60)} min)")
        for t, num in rows
    ]


EVALUATORS = {
    "delayed_kitchen_tickets": _delayed_kitchen_tickets,
    "crm_followups_due": _crm_followups_due,
    "low_stock": _low_stock,
    "expiring_batches": _expiring_batches,
    "overdue_receivables": _overdue_receivables,
    "pending_expense_approvals": _pending_expense_approvals,
}


# ---- rule CRUD -----------------------------------------------------------------------

def serialize_rule(r: m.AutomationRule) -> dict:
    spec = TRIGGERS.get(r.trigger, {})
    return {
        "id": r.id,
        "name": r.name,
        "trigger": r.trigger,
        "trigger_label": spec.get("label"),
        "params": r.params or {},
        "recipient_roles": r.recipient_roles or [],
        "cooldown_hours": r.cooldown_hours,
        "is_active": bool(r.is_active),
        "consecutive_failures": r.consecutive_failures or 0,
        "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
        "last_notified_at": r.last_notified_at.isoformat() if r.last_notified_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


async def get_rule(db: AsyncSession, tenant_id: str, rule_id: str) -> m.AutomationRule:
    row = (
        await db.execute(
            select(m.AutomationRule).where(m.AutomationRule.id == rule_id, m.AutomationRule.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    return row


async def create_rule(db, tenant_id, *, name, trigger, params, roles, cooldown_hours, user_id) -> m.AutomationRule:
    count = (
        await db.execute(select(func.count()).select_from(m.AutomationRule).where(m.AutomationRule.tenant_id == tenant_id))
    ).scalar_one()
    if count >= MAX_RULES:
        raise HTTPException(status_code=409, detail=f"A company can have up to {MAX_RULES} rules")
    row = m.AutomationRule(
        tenant_id=tenant_id,
        name=require_honest_narrative(name, label="rule name", min_length=2, max_length=120),
        trigger=trigger,
        params=clean_params(trigger, params),
        recipient_roles=await clean_roles(db, tenant_id, roles),
        cooldown_hours=cooldown_hours,
        created_by=user_id,
    )
    db.add(row)
    await db.flush()
    return row


async def update_rule(db, tenant_id, rule_id, changes: dict) -> m.AutomationRule:
    row = await get_rule(db, tenant_id, rule_id)
    if "name" in changes and changes["name"] is not None:
        row.name = require_honest_narrative(changes["name"], label="rule name", min_length=2, max_length=120)
    if "params" in changes and changes["params"] is not None:
        row.params = clean_params(row.trigger, changes["params"])
    if "recipient_roles" in changes and changes["recipient_roles"] is not None:
        row.recipient_roles = await clean_roles(db, tenant_id, changes["recipient_roles"])
    if "cooldown_hours" in changes and changes["cooldown_hours"] is not None:
        row.cooldown_hours = changes["cooldown_hours"]
    if "is_active" in changes and changes["is_active"] is not None:
        row.is_active = changes["is_active"]
        if row.is_active:
            row.consecutive_failures = 0  # switching it back on is a fresh start
    row.updated_at = datetime.utcnow()
    await db.flush()
    return row


async def delete_rule(db: AsyncSession, tenant_id: str, rule_id: str) -> None:
    row = await get_rule(db, tenant_id, rule_id)
    runs = (await db.execute(select(m.AutomationRun).where(m.AutomationRun.rule_id == row.id))).scalars().all()
    for run in runs:
        await db.delete(run)
    await db.delete(row)
    await db.flush()


async def list_runs(db: AsyncSession, tenant_id: str, *, rule_id: str | None, limit: int) -> list[dict]:
    q = select(m.AutomationRun).where(m.AutomationRun.tenant_id == tenant_id)
    if rule_id:
        q = q.where(m.AutomationRun.rule_id == rule_id)
    rows = (await db.execute(q.order_by(m.AutomationRun.created_at.desc()).limit(limit))).scalars().all()
    return [
        {
            "id": r.id,
            "rule_id": r.rule_id,
            "source": r.source,
            "status": r.status,
            "matched_count": r.matched_count,
            "summary": r.summary,
            "error": r.error,
            "at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


# ---- running -------------------------------------------------------------------------

def _fingerprint(items: list[tuple[str, str]]) -> str:
    return hashlib.sha256("|".join(sorted(i for i, _ in items)).encode()).hexdigest()


def _summary(rule: m.AutomationRule, items: list[tuple[str, str]]) -> str:
    shown = "; ".join(label for _, label in items[:SHOW])
    more = f" and {len(items) - SHOW} more" if len(items) > SHOW else ""
    return f"{len(items)} found: {shown}{more}."


async def run_rule(
    db: AsyncSession, rule: m.AutomationRule, *, source: str, now: datetime | None = None
) -> dict:
    """Evaluate one rule. ``source`` is schedule | manual | preview (preview never notifies)."""
    now = now or datetime.utcnow()
    status, matched, summary, error = "nothing", 0, None, None
    try:
        # A savepoint keeps a failed query from poisoning the session for the other rules.
        async with db.begin_nested():
            items = await EVALUATORS[rule.trigger](db, rule.tenant_id, rule.params or {})
            matched = len(items)
            if items:
                summary = _summary(rule, items)
                fp = _fingerprint(items)
                cooled = (
                    rule.last_notified_at is not None
                    and now - rule.last_notified_at < timedelta(hours=rule.cooldown_hours or 24)
                )
                if source == "preview":
                    status = "preview"
                elif fp == rule.last_fingerprint and cooled:
                    status = "unchanged"  # same records, still inside the cooldown: do not repeat
                else:
                    await notifications_svc.create_notification(
                        db,
                        tenant_id=rule.tenant_id,
                        title=rule.name,
                        message=summary,
                        category=TRIGGERS[rule.trigger]["category"],
                        roles=list(rule.recipient_roles or []),
                        entity_type="automation_rule",
                        entity_id=rule.id,
                    )
                    rule.last_fingerprint, rule.last_notified_at = fp, now
                    status = "notified"
            elif source != "preview":
                rule.last_fingerprint = None  # recovered: a later recurrence is announced again
            if source != "preview":
                rule.consecutive_failures = 0
    except Exception:  # noqa: BLE001 — one bad rule must not stop the others
        logger.exception("Automation rule %s failed", rule.id)
        status, error = "failed", "The rule could not be evaluated"
        if source != "preview":
            rule.consecutive_failures = (rule.consecutive_failures or 0) + 1
            if rule.consecutive_failures >= MAX_FAILURES:
                rule.is_active = False
                error += f"; switched off after {MAX_FAILURES} failed runs"
    if source != "preview":
        rule.last_run_at = now
    run = m.AutomationRun(
        tenant_id=rule.tenant_id, rule_id=rule.id, source=source, status=status,
        matched_count=matched, summary=summary, error=error, created_at=now,
    )
    db.add(run)
    await db.flush()
    return {"status": status, "matched_count": matched, "summary": summary, "error": error}


async def run_due_rules(db: AsyncSession, tenant_id: str) -> dict:
    from app import entitlements

    if not await entitlements.allowed_for(db, tenant_id, "automation"):
        return {"rules": 0, "notified": 0, "failed": 0, "skipped": "not_in_package"}
    rules = (
        await db.execute(
            select(m.AutomationRule).where(
                m.AutomationRule.tenant_id == tenant_id, m.AutomationRule.is_active.is_(True)
            )
        )
    ).scalars().all()
    out = {"rules": len(rules), "notified": 0, "failed": 0}
    for rule in rules:
        res = await run_rule(db, rule, source="schedule")
        out["notified"] += res["status"] == "notified"
        out["failed"] += res["status"] == "failed"
    return out
