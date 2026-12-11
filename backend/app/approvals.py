"""Approval queue for actions above a company limit.

One person sends the request; someone else, who is an administrator or holds an approver role and
could do that kind of work themselves, decides. Stock write-offs and journals are entered at the moment of approval, in the author's name
and with the author's permissions checked again. A till refund is only authorised by the approval:
the cashier gives it afterwards from their own shift, so the drawer shows cash leaving when it
really leaves. Limits set to 0 mean nothing here is ever needed.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import controls as controls_svc
from app import limited_actions
from app import models as m
from app import notifications as notifications_svc
from app import rbac
from app import store_access as store_access_svc
from app.honesty import money_json, require_honest_narrative
from app.schemas import JournalCreate, PosTillReturnCreate, StockAdjust, StockOut

PENDING_DAYS = 14
APPROVED_REFUND_HOURS = 72

# kind -> (limit setting, module whose write permission the author needs, label)
KINDS = {
    "stock_adjust": ("writeoff_limit", "inventory", "Stock write-off"),
    "stock_out": ("writeoff_limit", "inventory", "Stock write-off"),
    "journal": ("journal_limit", "accounting", "Journal entry"),
    "till_refund": ("refund_limit", "pos", "Till refund"),
}


def _who(claims: dict) -> set[str]:
    return {i for i in (claims.get("sub"), claims.get("login_user_id")) if i}


def _bad(code: str, message: str, status: int = 409) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


async def _warehouse_store(db: AsyncSession, tenant_id: str, warehouse_id: str | None) -> str | None:
    if not warehouse_id:
        return None
    row = (
        await db.execute(
            select(m.Warehouse.store_id).where(m.Warehouse.id == warehouse_id, m.Warehouse.tenant_id == tenant_id)
        )
    ).first()
    return row.store_id if row else None


async def _store(
    db: AsyncSession, claims: dict, *, kind: str, target_id: str | None, amount: float, summary: str,
    note: str, payload: dict, store_id: str | None,
) -> dict:
    tenant_id = claims["tenant_id"]
    limit_key, _module, label = KINDS[kind]
    if await controls_svc.limit_exceeded(db, claims, limit_key, amount) is None:
        raise _bad("APPROVAL_NOT_NEEDED", "This is within your limit. Enter it directly.")
    note = require_honest_narrative(note, label="reason for the request", min_length=3, max_length=500)
    waiting = (
        await db.execute(
            select(m.ApprovalRequest).where(
                m.ApprovalRequest.tenant_id == tenant_id, m.ApprovalRequest.requested_by == claims["sub"],
                m.ApprovalRequest.kind == kind, m.ApprovalRequest.status.in_(("pending", "approved")),
                m.ApprovalRequest.expires_at > datetime.utcnow(),
            )
        )
    ).scalars().all()
    if any(r.target_id == target_id and r.payload == payload for r in waiting):
        raise _bad("ALREADY_REQUESTED", "The same request is already waiting.")
    row = m.ApprovalRequest(
        tenant_id=tenant_id, kind=kind, status="pending", requested_by=claims["sub"],
        requested_login=claims.get("login_user_id"), target_id=target_id, store_id=store_id,
        payload=payload, amount=round(amount, 2), summary=summary[:300], request_note=note,
        expires_at=datetime.utcnow() + timedelta(days=PENDING_DAYS),
    )
    db.add(row)
    await db.flush()
    await _log(db, claims, row, "approval_requested", {"amount": money_json(row.amount), "note": note})
    await _tell_approvers(db, claims, row, label)
    return await serialize(db, claims, row)


async def request_stock_adjust(db: AsyncSession, claims: dict, product_id: str, body: StockAdjust, note: str) -> dict:
    await limited_actions.check_stock_adjust(db, claims, body)
    quantity = money_json(body.quantity)
    if quantity >= 0:
        raise _bad("APPROVAL_NOT_NEEDED", "Adding stock does not need approval.")
    value = await controls_svc.write_off_value(db, claims["tenant_id"], product_id, -quantity)
    if value is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return await _store(
        db, claims, kind="stock_adjust", target_id=product_id, amount=value[0], note=note,
        summary=f"{value[1]}: remove {-quantity:g} ({body.reason})", payload=body.model_dump(mode="json"),
        store_id=await _warehouse_store(db, claims["tenant_id"], body.warehouse_id),
    )


async def request_stock_out(db: AsyncSession, claims: dict, body: StockOut, note: str) -> dict:
    ref, _ = await limited_actions.check_stock_out(db, claims, body)
    if ref in ("sale", "transfer"):
        raise _bad("APPROVAL_NOT_NEEDED", "Stock leaving for a sale or transfer does not need approval.")
    quantity = money_json(body.quantity)
    value = await controls_svc.write_off_value(
        db, claims["tenant_id"], body.product_id, quantity, unit_id=body.unit_id
    )
    if value is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return await _store(
        db, claims, kind="stock_out", target_id=body.product_id, amount=value[0], note=note,
        summary=f"{value[1]}: stock out {quantity:g} ({ref})", payload=body.model_dump(mode="json"),
        store_id=await _warehouse_store(db, claims["tenant_id"], body.warehouse_id),
    )


async def request_journal(db: AsyncSession, claims: dict, body: JournalCreate, note: str) -> dict:
    from app.accounting import lines_are_balanced

    lines = [ln.model_dump() for ln in body.lines]
    if not lines_are_balanced(lines):
        raise HTTPException(status_code=400, detail="Debits and credits do not balance")
    amount = sum(money_json(ln.debit or 0) for ln in body.lines)
    return await _store(
        db, claims, kind="journal", target_id=None, amount=amount, note=note,
        summary=f"Journal: {body.description}", payload=body.model_dump(mode="json"), store_id=None,
    )


async def request_till_refund(
    db: AsyncSession, claims: dict, sale_id: str, body: PosTillReturnCreate, note: str
) -> dict:
    from app import pos_returns as returns_svc

    payload = body.model_dump(mode="json")
    sale, prepared, _subtotal, total = await returns_svc.prepare_return(
        db, claims["tenant_id"], sale_id, payload["items"]
    )
    origin = await db.get(m.PosSession, sale.session_id) if sale.session_id else None
    count = sum(p["quantity"] for p in prepared)
    return await _store(
        db, claims, kind="till_refund", target_id=sale_id, amount=total, note=note,
        summary=f"Refund on receipt {sale.reference}: {count:g} item(s), {body.reason.replace('_', ' ')}",
        payload=payload, store_id=origin.store_id if origin else None,
    )


# ---- reading ------------------------------------------------------------------------------

async def _has_write(db: AsyncSession, claims: dict, kind: str) -> bool:
    """The permission the direct route asks for, with the same package and industry rules."""
    from app.security import require_permission

    try:
        await require_permission(KINDS[kind][1], "write")(None, claims, db)
    except HTTPException:
        return False
    return True


def _as_user(company: dict, user: m.User) -> dict:
    """Claims for a stored user, taking company-wide facts from the current request."""
    claims = {
        k: company.get(k)
        for k in ("tenant_id", "industry", "enabled_modules", "package_code", "read_only", "tenant_status")
    }
    claims.update(sub=user.id, role=user.role, permissions=user.permissions or rbac.permissions_for_role(user.role))
    return claims


async def _may_decide(db: AsyncSession, claims: dict, row: m.ApprovalRequest, settings: dict) -> str | None:
    """None when this person may decide; otherwise why not."""
    if not controls_svc.can_approve(claims, settings):
        return "Only an administrator or an approver role can decide."
    if _who(claims) & {i for i in (row.requested_by, row.requested_login) if i}:
        return "Someone else must decide on your own request."
    # An approver role covers amounts, not work the person has no permission to do.
    if not await _has_write(db, {**claims, "read_only": False}, row.kind):
        return "You do not have permission for this kind of work."
    allowed = await store_access_svc.assigned_store_ids(db, tenant_id=claims["tenant_id"], user_id=claims["sub"])
    if allowed is not None and row.store_id and row.store_id not in allowed:
        return "This belongs to a store you are not assigned to."
    return None


def _status(row: m.ApprovalRequest) -> str:
    if row.status in ("pending", "approved") and row.expires_at <= datetime.utcnow():
        return "expired"
    return row.status


async def _facts(db: AsyncSession, row: m.ApprovalRequest) -> list[str]:
    """What exactly would be entered, in words, for the person deciding."""
    p = row.payload or {}
    out: list[str] = []
    if row.kind == "journal":
        accounts = (
            await db.execute(select(m.Account).where(m.Account.tenant_id == row.tenant_id))
        ).scalars().all()
        by_id = {a.id: a for a in accounts}
        by_code = {a.code: a for a in accounts}
        for line in p.get("lines") or []:
            a = by_id.get(line.get("account_id")) or by_code.get(line.get("account_code"))
            side, value = ("Debit", line.get("debit")) if money_json(line.get("debit") or 0) > 0 else (
                "Credit", line.get("credit"))
            name = f"{a.code} {a.name}" if a else "unknown account"
            out.append(f"{side} {money_json(value or 0):,.2f} {name}")
        out.append(f"Date {p.get('entry_date') or 'when approved'}")
        if p.get("reference"):
            out.append(f"Reference {p['reference']}")
    elif row.kind == "till_refund":
        ids = [i.get("product_id") for i in p.get("items") or []]
        names = dict(
            (await db.execute(
                select(m.Product.id, m.Product.name).where(
                    m.Product.tenant_id == row.tenant_id, m.Product.id.in_(ids))
            )).all()
        )
        for item in p.get("items") or []:
            fit = "back to stock" if item.get("restock", True) else "not fit to sell"
            out.append(f"{money_json(item.get('quantity') or 0):g} x {names.get(item.get('product_id'), 'item')}, {fit}")
        out.append(f"Refund by {(p.get('refund_method') or 'the way they paid').replace('_', ' ')}")
    else:
        warehouse = await db.get(m.Warehouse, p["warehouse_id"]) if p.get("warehouse_id") else None
        if warehouse is not None and warehouse.tenant_id == row.tenant_id:
            out.append(f"Warehouse {warehouse.name}")
    if p.get("notes"):
        out.append(f"Notes: {p['notes']}")
    return out


async def serialize(db: AsyncSession, claims: dict, row: m.ApprovalRequest, settings: dict | None = None) -> dict:
    settings = settings or await controls_svc.get_settings(db, claims["tenant_id"])
    names = await controls_svc._names(db, claims["tenant_id"], [row.requested_by, row.decided_by])
    status = _status(row)
    mine = row.requested_by == claims["sub"]
    return {
        "id": row.id, "kind": row.kind, "label": KINDS[row.kind][2], "status": status,
        "summary": row.summary, "amount": money_json(row.amount), "note": row.request_note,
        "target_id": row.target_id, "facts": await _facts(db, row),
        "requested_by": names.get(row.requested_by), "requested_at": row.created_at,
        "decided_by": names.get(row.decided_by), "decision_note": row.decision_note,
        "result": row.result_ref, "expires_at": row.expires_at, "mine": mine,
        "can_decide": status == "pending" and await _may_decide(db, claims, row, settings) is None,
        "can_cancel": mine and status in ("pending", "approved"),
        "can_give": mine and status == "approved" and row.kind == "till_refund",
    }


async def list_requests(db: AsyncSession, claims: dict, *, kinds: list[str] | None, limit: int = 100) -> dict:
    """Your own requests, and for approvers those of others that they may decide."""
    tenant_id = claims["tenant_id"]
    settings = await controls_svc.get_settings(db, tenant_id)
    approver = controls_svc.can_approve(claims, settings)
    stmt = select(m.ApprovalRequest).where(m.ApprovalRequest.tenant_id == tenant_id)
    if kinds:
        stmt = stmt.where(m.ApprovalRequest.kind.in_(kinds))
    own = m.ApprovalRequest.requested_by == claims["sub"]
    stmt = stmt.where(or_(own, m.ApprovalRequest.status == "pending") if approver else own)
    rows = (await db.execute(stmt.order_by(m.ApprovalRequest.created_at.desc()).limit(limit))).scalars().all()
    items = [await serialize(db, claims, r, settings) for r in rows]
    items = [i for i in items if i["mine"] or i["can_decide"]]
    return {"items": items, "can_approve": approver}


# ---- deciding -----------------------------------------------------------------------------

async def _get(db: AsyncSession, claims: dict, request_id: str) -> m.ApprovalRequest:
    row = (
        await db.execute(
            select(m.ApprovalRequest).where(
                m.ApprovalRequest.id == request_id, m.ApprovalRequest.tenant_id == claims["tenant_id"]
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    return row


async def _move(db: AsyncSession, row: m.ApprovalRequest, expected: tuple[str, ...], to: str, **values) -> None:
    """Change state only if nobody else has. On Postgres a second caller waits here, then loses."""
    done = await db.execute(
        update(m.ApprovalRequest)
        .where(
            m.ApprovalRequest.id == row.id, m.ApprovalRequest.status.in_(expected),
            m.ApprovalRequest.expires_at > datetime.utcnow(),
        )
        .values(status=to, **values)
        .execution_options(synchronize_session=False)
    )
    if done.rowcount != 1:
        raise _bad("REQUEST_NOT_OPEN", "This request has already been dealt with or has expired.")
    await db.refresh(row)


async def _author_claims(db: AsyncSession, approver: dict, row: m.ApprovalRequest) -> dict:
    """The author as they are now: still active and still allowed to do this."""
    from app.security import require_permission

    user = (
        await db.execute(
            select(m.User).where(m.User.id == row.requested_by, m.User.tenant_id == row.tenant_id)
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise _bad("AUTHOR_NOT_ACTIVE", "The person who asked no longer has an active account. Reject the request.")
    claims = _as_user(approver, user)
    await require_permission(KINDS[row.kind][1], "write")(None, claims, db)
    return claims


async def decide(db: AsyncSession, claims: dict, request_id: str, *, approve: bool, note: str) -> dict:
    row = await _get(db, claims, request_id)
    settings = await controls_svc.get_settings(db, claims["tenant_id"])
    why_not = await _may_decide(db, claims, row, settings)
    if why_not:
        raise _bad("CANNOT_DECIDE", why_not, 403)
    note = require_honest_narrative(note, label="decision note", min_length=3, max_length=500)
    decided = {"decided_by": claims["sub"], "decision_note": note, "decided_at": datetime.utcnow()}
    if not approve:
        await _move(db, row, ("pending",), "rejected", **decided)
        await _log(db, claims, row, "approval_rejected", {"note": note})
    elif row.kind == "till_refund":
        from app import pos_returns as returns_svc

        # Still returnable? The money moves later, when the cashier gives it.
        await returns_svc.prepare_return(db, row.tenant_id, row.target_id, row.payload["items"])
        await _move(
            db, row, ("pending",), "approved",
            expires_at=datetime.utcnow() + timedelta(hours=APPROVED_REFUND_HOURS), **decided,
        )
        await _log(db, claims, row, "approval_approved", {"note": note})
    else:
        await _move(db, row, ("pending",), "done", done_at=datetime.utcnow(), **decided)
        author = await _author_claims(db, claims, row)
        row.result_ref = await _enter(db, author, row)
        await _log(db, claims, row, "approval_approved", {"note": note, "entered": row.result_ref})
    await _tell_author(db, claims, row)
    await db.flush()
    return await serialize(db, claims, row, settings)


async def _enter(db: AsyncSession, author: dict, row: m.ApprovalRequest) -> str:
    """Run the action from scratch, so today's stock, periods and rules apply."""
    if row.kind == "stock_adjust":
        body = StockAdjust.model_validate(row.payload)
        await limited_actions.check_stock_adjust(db, author, body)
        await limited_actions.stock_adjust(db, author, row.target_id, body)
        return "Stock adjusted"
    if row.kind == "stock_out":
        body = StockOut.model_validate(row.payload)
        ref, ref_id = await limited_actions.check_stock_out(db, author, body)
        await limited_actions.stock_out(db, author, body, ref, ref_id)
        return "Stock out recorded"
    entry = await limited_actions.journal(db, author, JournalCreate.model_validate(row.payload))
    return f"Journal {entry.entry_number}"


async def give_till_refund(db: AsyncSession, claims: dict, request_id: str):
    """The cashier gives an approved refund from their own shift. Usable once."""
    from app import pos_returns as returns_svc

    row = await _get(db, claims, request_id)
    if row.kind != "till_refund" or row.requested_by != claims["sub"]:
        raise HTTPException(status_code=404, detail="Request not found")
    await _move(db, row, ("approved",), "done", done_at=datetime.utcnow())
    body = PosTillReturnCreate.model_validate(row.payload)
    ret = await returns_svc.create_till_return(
        db, tenant_id=row.tenant_id, user_id=claims["sub"], sale_id=row.target_id,
        items=[i.model_dump() for i in body.items], reason=body.reason,
        refund_method=body.refund_method, notes=body.notes,
    )
    if money_json(ret.total_amount) > money_json(row.amount) + 0.005:
        raise _bad("AMOUNT_CHANGED", "The refund is now more than was approved. Cancel and ask again.")
    row.result_ref = ret.return_number
    await _log(db, claims, row, "approval_completed", {"return_number": ret.return_number})
    await db.flush()
    return ret


async def cancel(db: AsyncSession, claims: dict, request_id: str, *, till_only: bool = False) -> dict:
    row = await _get(db, claims, request_id)
    if row.requested_by != claims["sub"] or (till_only and row.kind != "till_refund"):
        raise HTTPException(status_code=404, detail="Request not found")
    await _move(db, row, ("pending", "approved"), "cancelled")
    await _log(db, claims, row, "approval_cancelled", {})
    return await serialize(db, claims, row)


# ---- history and notices ------------------------------------------------------------------

async def _log(db: AsyncSession, claims: dict, row: m.ApprovalRequest, action: str, details: dict) -> None:
    await audit_svc.record_event(
        db, tenant_id=row.tenant_id, user_id=claims["sub"], module="settings", action=action,
        entity="approval_request", entity_id=row.id,
        details={"kind": row.kind, "summary": row.summary, "requested_by": row.requested_by, **details},
    )


async def _tell_approvers(db: AsyncSession, claims: dict, row: m.ApprovalRequest, label: str) -> None:
    settings = await controls_svc.get_settings(db, row.tenant_id)
    roles = (*controls_svc.ADMIN_ROLES, *settings["approver_roles"])
    users = (
        await db.execute(
            select(m.User).where(
                m.User.tenant_id == row.tenant_id, m.User.is_active.is_(True), m.User.role.in_(roles),
                m.User.id.not_in(list(_who(claims))),
            )
        )
    ).scalars().all()
    for user in users:
        if not await _has_write(db, {**_as_user(claims, user), "read_only": False}, row.kind):
            continue
        await notifications_svc.create_notification(
            db, tenant_id=row.tenant_id, user_id=user.id, category="system",
            title=f"{label} waiting for approval",
            message=f"{row.summary}. Amount {money_json(row.amount):,.2f}. Open Notifications to decide.",
            entity_type="approval_request", entity_id=row.id,
        )


async def _tell_author(db: AsyncSession, claims: dict, row: m.ApprovalRequest) -> None:
    outcome = {"done": "approved and entered", "approved": "approved", "rejected": "rejected"}[row.status]
    extra = " Give it from the till, under Return." if row.status == "approved" else ""
    await notifications_svc.create_notification(
        db, tenant_id=row.tenant_id, user_id=row.requested_by, category="system",
        title=f"Your request was {outcome}", message=f"{row.summary}. Note: {row.decision_note}.{extra}",
        entity_type="approval_request", entity_id=row.id,
    )
