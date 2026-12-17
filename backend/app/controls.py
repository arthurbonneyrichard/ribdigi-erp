"""Internal controls: activity worth a second look, review decisions, and approval limits.

An alert is a prompt for an authorised person to look at the records. It is not a finding of
wrongdoing, and nothing here acts against anyone. Alerts are built from records the system already
keeps. Nobody may decide an alert about their own activity. Decisions are only ever added.

Covered: the shared till, sales, stock, ledger, price and user records. Desk-only tables
(restaurant voids, bakery, hotel, gym, FMCG) are not scanned yet.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import models as m
from app import rbac
from app.honesty import money_json, require_honest_narrative

LOOKBACK_DAYS = 30
ADMIN_ROLES = ("company_admin", "super_admin")

# name -> (label, default, highest allowed)
THRESHOLDS: dict[str, tuple[str, float, float]] = {
    "refund_amount": ("Flag a refund of at least", 500, 1e12),
    "refunds_per_day": ("Flag a person giving this many till refunds in a day", 5, 1000),
    "discount_pct": ("Flag a discount of at least this percent", 25, 100),
    "writeoff_value": ("Flag stock written off worth at least", 200, 1e12),
    "variance_amount": ("Flag a till count short or over by at least", 20, 1e12),
    "price_change_pct": ("Flag a selling price changed by at least this percent", 30, 10000),
}
# 0 switches a limit off.
LIMITS: dict[str, tuple[str, float, float]] = {
    "writeoff_limit": ("Largest stock write-off others may enter (cost value)", 0, 1e12),
    "journal_limit": ("Largest manual journal others may post", 0, 1e12),
    "refund_limit": ("Largest till refund others may give", 0, 1e12),
}
WRITE_OFF_REASONS = ("theft", "damage", "lost", "expiry")
DECISIONS = {
    "start_review": "reviewing",
    "close_no_issue": "closed",
    "close_action_taken": "closed",
    "reopen": "open",
}


async def get_settings(db: AsyncSession, tenant_id: str) -> dict:
    row = (
        await db.execute(select(m.ControlSetting).where(m.ControlSetting.tenant_id == tenant_id))
    ).scalar_one_or_none()
    saved = dict(row.values or {}) if row else {}
    out = {k: saved.get(k, default) for k, (_, default, _hi) in {**THRESHOLDS, **LIMITS}.items()}
    out["approver_roles"] = saved.get("approver_roles", [])
    return out


async def save_settings(db: AsyncSession, *, tenant_id: str, user_id: str, changes: dict) -> dict:
    spec = {**THRESHOLDS, **LIMITS}
    before = await get_settings(db, tenant_id)
    after = dict(before)
    for key, value in changes.items():
        if key == "approver_roles":
            roles = sorted({str(r).strip().lower() for r in value})
            if any(rbac.is_platform_role(r) for r in roles):
                raise HTTPException(status_code=422, detail="Platform roles cannot approve company work")
            after[key] = roles
            continue
        if key not in spec:
            raise HTTPException(status_code=422, detail=f"Unknown setting: {key}")
        number = float(value)
        floor = 0 if key in LIMITS else 1
        if not floor <= number <= spec[key][2]:
            raise HTTPException(status_code=422, detail=f"{key} must be between {floor} and {spec[key][2]:g}")
        after[key] = number
    row = (
        await db.execute(select(m.ControlSetting).where(m.ControlSetting.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if row is None:
        row = m.ControlSetting(tenant_id=tenant_id)
        db.add(row)
    row.values = after
    row.updated_by = user_id
    row.updated_at = datetime.utcnow()
    changed = {k: {"before": before[k], "after": after[k]} for k in after if before[k] != after[k]}
    await audit_svc.record_event(
        db, tenant_id=tenant_id, user_id=user_id, module="settings", action="control_settings_changed",
        entity="control_setting", entity_id=tenant_id, details=changed,
    )
    return after


async def require_within_limit(db: AsyncSession, claims: dict, limit_key: str, amount: float, what: str) -> None:
    """Above a configured limit, only an administrator or an approver role may enter the action."""
    limit = await limit_exceeded(db, claims, limit_key, amount)
    if limit is None:
        return
    raise HTTPException(
        status_code=403,
        detail={
            "code": "APPROVER_NEEDED",
            "message": f"This {what} is above your company's limit of {limit:,.2f}. "
            "Ask an approver to enter it, or send it for approval.",
        },
    )


def can_approve(claims: dict, settings: dict) -> bool:
    return claims.get("role") in ADMIN_ROLES or claims.get("role") in settings["approver_roles"]


async def limit_exceeded(db: AsyncSession, claims: dict, limit_key: str, amount: float) -> float | None:
    """The limit this person may not go over with this amount, or None when they may enter it."""
    settings = await get_settings(db, claims["tenant_id"])
    limit = float(settings.get(limit_key) or 0)
    if limit <= 0 or float(amount) <= limit + 1e-9 or can_approve(claims, settings):
        return None
    return limit


async def require_stock_write_off(
    db: AsyncSession, claims: dict, product_id: str, quantity: float, *, unit_id: str | None = None
) -> None:
    """Apply the write-off limit to stock leaving without a sale, at cost value."""
    settings = await get_settings(db, claims["tenant_id"])
    if float(settings["writeoff_limit"] or 0) <= 0:
        return
    value = await write_off_value(db, claims["tenant_id"], product_id, quantity, unit_id=unit_id)
    if value is None:
        return  # the stock service answers "not found"
    await require_within_limit(db, claims, "writeoff_limit", value[0], "stock write-off")


async def write_off_value(
    db: AsyncSession, tenant_id: str, product_id: str, quantity: float, *, unit_id: str | None = None
) -> tuple[float, str] | None:
    """Cost value and product name for stock leaving without a sale."""
    product = (
        await db.execute(select(m.Product).where(m.Product.id == product_id, m.Product.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if product is None:
        return None
    if unit_id:
        from app import uom as uom_svc

        quantity, _, _ = await uom_svc.to_stock_qty(
            db, tenant_id=tenant_id, product=product, quantity=quantity, from_unit_id=unit_id
        )
    return float(quantity) * money_json(product.cost_price or 0), product.name


# ---- rules: each returns candidate dicts --------------------------------------------------

def _candidate(rule, key, severity, title, detail, *, entity_type, entity_id, user_id, amount, at):
    return {
        "rule": rule, "dedupe_key": f"{rule}:{key}"[:160], "severity": severity, "title": title[:160],
        "detail": detail, "entity_type": entity_type, "entity_id": entity_id, "subject_user_id": user_id,
        "amount": amount, "occurred_at": at,
    }


async def _refunds(db, tenant_id, since, s):
    rows = (
        await db.execute(
            select(m.SalesReturn).where(
                m.SalesReturn.tenant_id == tenant_id,
                m.SalesReturn.status == "posted",
                m.SalesReturn.posted_at >= since,
            )
        )
    ).scalars().all()
    out = []
    per_day: Counter = Counter()
    for r in rows:
        amount = money_json(r.total_amount)
        if amount >= s["refund_amount"]:
            out.append(_candidate(
                "large_refund", r.id, "medium", f"Large return {r.return_number}",
                f"Return of {amount:,.2f} ({r.reason}).",
                entity_type="sales_return", entity_id=r.id, user_id=r.created_by, amount=amount, at=r.posted_at))
        if r.transaction_id and r.created_by:
            per_day[(r.created_by, r.posted_at.date())] += 1
    for (user_id, day), count in per_day.items():
        if count >= s["refunds_per_day"]:
            out.append(_candidate(
                "frequent_refunds", f"{user_id}:{day}", "medium", f"{count} till refunds on {day}",
                f"One person gave {count} till refunds on {day}.",
                entity_type="user", entity_id=user_id, user_id=user_id, amount=None,
                at=datetime(day.year, day.month, day.day)))
    return out


async def _pos_discounts(db, tenant_id, since, s):
    rows = (
        await db.execute(
            select(m.Transaction).where(
                m.Transaction.tenant_id == tenant_id,
                m.Transaction.tx_type == "pos_sale",
                m.Transaction.created_at >= since,
            )
        )
    ).scalars().all()
    out = []
    for tx in rows:
        p = tx.payload or {}
        gross = sum(float(i.get("quantity") or 0) * float(i.get("unit_price") or 0) for i in p.get("items") or [])
        given = float(p.get("discount_amount") or 0) + float(p.get("line_discounts") or 0)
        if gross <= 0 or given <= 0:
            continue
        pct = min(given / gross * 100, 100)
        if pct >= s["discount_pct"]:
            out.append(_candidate(
                "high_discount", tx.id, "medium", f"{pct:.0f}% discount on {tx.reference}",
                f"{given:,.2f} taken off {gross:,.2f}.",
                entity_type="pos_sale", entity_id=tx.id, user_id=p.get("cashier_user_id"),
                amount=round(given, 2), at=tx.created_at))
    return out


async def _invoice_discounts(db, tenant_id, since, s):
    invoices = (
        await db.execute(
            select(m.SalesInvoice).where(
                m.SalesInvoice.tenant_id == tenant_id,
                m.SalesInvoice.status.not_in(("draft", "cancelled")),
                m.SalesInvoice.created_at >= since,
            )
        )
    ).scalars().all()
    if not invoices:
        return []
    totals: dict[str, list[float]] = {}
    items = (
        await db.execute(
            select(m.SalesInvoiceItem).where(
                m.SalesInvoiceItem.tenant_id == tenant_id,
                m.SalesInvoiceItem.sales_invoice_id.in_([i.id for i in invoices]),
            )
        )
    ).scalars().all()
    for it in items:
        row = totals.setdefault(it.sales_invoice_id, [0.0, 0.0])
        row[0] += money_json(it.quantity) * money_json(it.unit_price)
        row[1] += money_json(it.discount or 0)
    out = []
    for inv in invoices:
        # Invoices raised from a till sale are judged on the till sale.
        if (inv.notes or "").startswith("POS "):
            continue
        gross, line_disc = totals.get(inv.id, [0.0, 0.0])
        given = line_disc + money_json(inv.discount_amount or 0)
        if gross <= 0 or given <= 0:
            continue
        pct = min(given / gross * 100, 100)
        if pct >= s["discount_pct"]:
            out.append(_candidate(
                "high_discount", inv.id, "medium", f"{pct:.0f}% discount on {inv.invoice_number}",
                f"{given:,.2f} taken off {gross:,.2f}.",
                entity_type="sales_invoice", entity_id=inv.id, user_id=inv.created_by,
                amount=round(given, 2), at=inv.created_at))
    return out


async def _write_offs(db, tenant_id, since, s):
    rows = (
        await db.execute(
            select(m.StockMovement, m.Product.name, m.Product.cost_price)
            .join(m.Product, m.Product.id == m.StockMovement.product_id)
            .where(
                m.StockMovement.tenant_id == tenant_id,
                m.StockMovement.created_at >= since,
                m.StockMovement.quantity_after < m.StockMovement.quantity_before,
                or_(
                    m.StockMovement.reason.in_(WRITE_OFF_REASONS),
                    m.StockMovement.reference_type.in_(("damage", "stock_adjustment")),
                ),
            )
        )
    ).all()
    out = []
    for mv, name, cost in rows:
        qty = abs(money_json(mv.quantity_before) - money_json(mv.quantity_after))
        value = round(qty * money_json(cost or 0), 2)
        if value >= s["writeoff_value"]:
            why = mv.reason or mv.reference_type or "adjustment"
            out.append(_candidate(
                "stock_write_off", mv.id, "high" if mv.reason == "theft" else "medium",
                f"Stock written off: {name}", f"{qty:g} removed ({why}), cost value {value:,.2f}.",
                entity_type="stock_movement", entity_id=mv.id, user_id=mv.created_by, amount=value,
                at=mv.created_at))
    return out


async def _till_variance(db, tenant_id, since, s):
    rows = (
        await db.execute(
            select(m.PosSession).where(
                m.PosSession.tenant_id == tenant_id,
                m.PosSession.status == "closed",
                m.PosSession.closed_at >= since,
                func.abs(m.PosSession.variance) >= s["variance_amount"],
            )
        )
    ).scalars().all()
    return [
        _candidate(
            "till_variance", x.id, "high" if money_json(x.variance) < 0 else "medium",
            f"Till {x.session_number} counted {'short' if money_json(x.variance) < 0 else 'over'}",
            f"Expected {money_json(x.expected_cash):,.2f}, counted {money_json(x.actual_cash or 0):,.2f}, "
            f"difference {money_json(x.variance):,.2f}.",
            entity_type="pos_session", entity_id=x.id, user_id=x.user_id,
            amount=abs(money_json(x.variance)), at=x.closed_at)
        for x in rows
    ]


async def _audited_changes(db, tenant_id, since, s):
    rows = (
        await db.execute(
            select(m.AuditLog).where(
                m.AuditLog.tenant_id == tenant_id,
                m.AuditLog.created_at >= since,
                m.AuditLog.action.in_((
                    "product_update", "user_updated", "user_created", "custom_role_created",
                    "custom_role_updated", "custom_role_deleted", "journal_unposted",
                    "control_settings_changed",
                )),
            )
        )
    ).scalars().all()
    out = []
    for log in rows:
        d = log.details or {}
        common = {"entity_type": log.entity, "entity_id": log.entity_id, "user_id": log.user_id, "at": log.created_at}
        if log.action == "product_update":
            change = (d.get("changes") or {}).get("selling_price")
            if not change:
                continue
            old, new = float(change.get("before") or 0), float(change.get("after") or 0)
            if old <= 0:
                continue
            pct = (new - old) / old * 100
            if abs(pct) >= s["price_change_pct"]:
                out.append(_candidate(
                    "price_change", log.id, "medium", f"Price changed {pct:+.0f}%: {d.get('sku') or 'product'}",
                    f"Selling price {old:,.2f} to {new:,.2f}.", amount=round(abs(new - old), 2), **common))
        elif log.action == "journal_unposted":
            out.append(_candidate(
                "journal_unposted", log.id, "high", "A ledger entry was unposted",
                f"Reason given: {d.get('reason') or 'none recorded'}.", amount=d.get("total_debit"), **common))
        elif log.action == "control_settings_changed":
            out.append(_candidate(
                "controls_changed", log.id, "medium", "Control limits or thresholds were changed",
                ", ".join(sorted(d)) or "settings saved", amount=None, **common))
        else:
            touched = sorted(k for k in d if k in ("role", "permissions", "record_scope"))
            if log.action == "user_updated" and not touched:
                continue
            if log.action == "user_created" and d.get("role") not in ADMIN_ROLES:
                continue
            what = {
                "user_updated": f"Access changed for a user ({', '.join(touched)})",
                "user_created": "A new administrator account was created",
                "custom_role_created": "A custom role was created",
                "custom_role_updated": "A custom role was changed",
                "custom_role_deleted": "A custom role was deleted",
            }[log.action]
            out.append(_candidate(
                "access_change", log.id, "medium", what, "Confirm this change was asked for.",
                amount=None, **common))
    return out


RULES = (_refunds, _pos_discounts, _invoice_discounts, _write_offs, _till_variance, _audited_changes)


async def scan(db: AsyncSession, tenant_id: str, *, days: int = LOOKBACK_DAYS) -> dict:
    """Add an alert for anything new in the window. Running again adds nothing twice."""
    settings = await get_settings(db, tenant_id)
    since = datetime.utcnow() - timedelta(days=days)
    found: dict[str, dict] = {}
    for rule in RULES:
        for c in await rule(db, tenant_id, since, settings):
            found[c["dedupe_key"]] = c
    if found:
        known = set(
            (
                await db.execute(
                    select(m.ControlAlert.dedupe_key).where(
                        m.ControlAlert.tenant_id == tenant_id,
                        m.ControlAlert.dedupe_key.in_(list(found)),
                    )
                )
            ).scalars().all()
        )
    else:
        known = set()
    new = [c for key, c in found.items() if key not in known]
    for c in new:
        db.add(m.ControlAlert(tenant_id=tenant_id, status="open", **c))
    await db.flush()
    return {"matched": len(found), "created": len(new)}


async def nightly(db: AsyncSession, tenant_id: str) -> dict:
    from app import notifications as notifications_svc

    result = await scan(db, tenant_id)
    if result["created"]:
        admins = (
            await db.execute(
                select(m.User.id).where(
                    m.User.tenant_id == tenant_id, m.User.is_active.is_(True), m.User.role.in_(ADMIN_ROLES)
                )
            )
        ).scalars().all()
        for user_id in admins:
            await notifications_svc.create_notification(
                db, tenant_id=tenant_id, user_id=user_id, category="system",
                title="Activity waiting for review",
                message=f"{result['created']} new item(s) to review under Audit, Activity review.",
            )
    return result


def _visible(stmt, claims):
    # A reviewer who is not an administrator does not see alerts about their own activity.
    if claims.get("role") not in ADMIN_ROLES:
        stmt = stmt.where(
            or_(m.ControlAlert.subject_user_id.is_(None), m.ControlAlert.subject_user_id != claims["sub"])
        )
    return stmt


async def _names(db, tenant_id, ids) -> dict[str, str]:
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    rows = (
        await db.execute(select(m.User.id, m.User.full_name).where(m.User.tenant_id == tenant_id, m.User.id.in_(ids)))
    ).all()
    return {r.id: r.full_name for r in rows}


def _serialize(a: m.ControlAlert, names: dict) -> dict:
    return {
        "id": a.id, "rule": a.rule, "severity": a.severity, "status": a.status, "title": a.title,
        "detail": a.detail, "entity_type": a.entity_type, "entity_id": a.entity_id,
        "person": names.get(a.subject_user_id), "subject_user_id": a.subject_user_id,
        "amount": None if a.amount is None else money_json(a.amount),
        "occurred_at": a.occurred_at, "outcome": a.outcome,
    }


async def list_alerts(db: AsyncSession, claims: dict, *, status: str | None, limit: int) -> dict:
    tenant_id = claims["tenant_id"]
    stmt = _visible(select(m.ControlAlert).where(m.ControlAlert.tenant_id == tenant_id), claims)
    if status:
        stmt = stmt.where(m.ControlAlert.status == status)
    rows = (await db.execute(stmt.order_by(m.ControlAlert.occurred_at.desc()).limit(limit))).scalars().all()
    names = await _names(db, tenant_id, [r.subject_user_id for r in rows])
    return {"items": [_serialize(r, names) for r in rows]}


async def get_alert(db: AsyncSession, claims: dict, alert_id: str) -> m.ControlAlert:
    row = (
        await db.execute(
            _visible(
                select(m.ControlAlert).where(
                    m.ControlAlert.id == alert_id, m.ControlAlert.tenant_id == claims["tenant_id"]
                ),
                claims,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return row


async def detail(db: AsyncSession, claims: dict, alert_id: str) -> dict:
    alert = await get_alert(db, claims, alert_id)
    decisions = (
        await db.execute(
            select(m.ControlAlertDecision)
            .where(m.ControlAlertDecision.tenant_id == claims["tenant_id"], m.ControlAlertDecision.alert_id == alert.id)
            .order_by(m.ControlAlertDecision.created_at)
        )
    ).scalars().all()
    names = await _names(db, claims["tenant_id"], [alert.subject_user_id, *[d.user_id for d in decisions]])
    return {
        **_serialize(alert, names),
        "decisions": [
            {"action": d.action, "note": d.note, "by": names.get(d.user_id), "at": d.created_at,
             "self_review": d.self_review}
            for d in decisions
        ],
    }


async def _other_reviewers(db: AsyncSession, claims: dict) -> bool:
    mine = [i for i in (claims["sub"], claims.get("login_user_id")) if i]
    row = (
        await db.execute(
            select(m.User.id).where(
                m.User.tenant_id == claims["tenant_id"], m.User.is_active.is_(True),
                m.User.role.in_((*ADMIN_ROLES, "accountant")), m.User.id.not_in(mine),
            ).limit(1)
        )
    ).first()
    return row is not None


async def decide(db: AsyncSession, claims: dict, alert_id: str, *, action: str, note: str) -> dict:
    alert = await get_alert(db, claims, alert_id)
    if action not in DECISIONS:
        raise HTTPException(status_code=422, detail=f"action must be one of {sorted(DECISIONS)}")
    mine = bool(alert.subject_user_id) and alert.subject_user_id in (claims["sub"], claims.get("login_user_id"))
    # A company with nobody else able to review may close its own items; the log says so.
    if mine and (claims.get("role") not in ADMIN_ROLES or await _other_reviewers(db, claims)):
        raise HTTPException(
            status_code=403,
            detail={"code": "CANNOT_REVIEW_OWN", "message": "Someone else must review activity recorded under your name."},
        )
    if (action == "reopen") != (alert.status == "closed"):
        raise HTTPException(status_code=409, detail=f"Cannot {action.replace('_', ' ')} an alert that is {alert.status}")
    note = require_honest_narrative(note, label="review note", min_length=3, max_length=500)
    alert.status = DECISIONS[action]
    alert.outcome = action if alert.status == "closed" else None
    alert.updated_at = datetime.utcnow()
    db.add(m.ControlAlertDecision(
        tenant_id=claims["tenant_id"], alert_id=alert.id, user_id=claims["sub"], action=action, note=note,
        self_review=mine))
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], module="settings",
        action="control_alert_decision", entity="control_alert", entity_id=alert.id,
        details={"decision": action, "note": note, "self_review": mine},
    )
    await db.flush()
    return await detail(db, claims, alert.id)
