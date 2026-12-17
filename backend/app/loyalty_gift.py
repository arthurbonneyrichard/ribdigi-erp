"""Loyalty points and gift cards.

One point equals one currency unit. Cards and points stay inside the tenant.
"""

from __future__ import annotations

import secrets
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.locks import lock_row
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative


# One point equals one currency unit. A named sale earns this share of the amount
# that was not itself paid with points. The full ticket is not awarded, because
# that would cancel the sale in the ledger.
LOYALTY_EARN_RATE = 0.01


def _code() -> str:
    return secrets.token_hex(4).upper()


def serialize_card(row: m.GiftCard) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "balance": money_json(row.balance or 0),
        "status": row.status,
        "issued_to_party_id": row.issued_to_party_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def issue_gift_card(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    amount: float,
    party_id: str | None = None,
) -> m.GiftCard:
    value = money_json(round(money_json(amount), 2))
    if value <= 0:
        raise HTTPException(status_code=400, detail="Gift card amount must be greater than zero")
    row = m.GiftCard(
        tenant_id=tenant_id,
        code=_code(),
        balance=value,
        status="active",
        issued_to_party_id=party_id,
        created_by=user_id,
        created_at=datetime.utcnow(),
    )
    db.add(row)
    await db.flush()
    from app.accounting import ensure_default_accounts, post_journal_entry

    await ensure_default_accounts(db, tenant_id)
    await post_journal_entry(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        description=f"Gift card {row.code} issued",
        reference=row.code,
        source_type="gift_card_issue",
        source_id=row.id,
        lines=[
            {
                "account_code": "6100",
                "debit": value,
                "credit": 0,
                "description": "Gift card issued",
            },
            {
                "account_code": "2150",
                "debit": 0,
                "credit": value,
                "description": "Gift card liability",
            },
        ],
    )
    return row


SALE_METHODS = {"cash": "Cash", "card": "Card", "mobile_money": "Mobile Money", "bank_transfer": "Bank transfer"}
SALE_SOURCE = "gift_card_sale"


async def sell_gift_card(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    amount: float,
    method: str,
    reference: str | None = None,
    request_id: str | None = None,
) -> tuple[m.GiftCard, bool]:
    """Sell a card for money. Returns the card and whether this call created it.

    The money is owed to the holder (2150) until the card is spent: selling it is not revenue,
    tax or a promotion cost. ``request_id`` makes a repeated press sell one card, not two.
    """
    value = money_json(round(money_json(amount), 2))
    if value <= 0:
        raise HTTPException(status_code=422, detail="The gift card amount must be more than zero")
    key = (method or "").strip().lower()
    if key not in SALE_METHODS:
        raise HTTPException(status_code=422, detail="Choose cash, card, Mobile Money or bank transfer")
    paid_ref = optional_honest_narrative(reference, label="payment reference", max_length=80) if reference else None

    # One sale at a time per company, so two presses of the same request cannot both pass the check.
    await db.execute(select(m.Tenant.id).where(m.Tenant.id == tenant_id).with_for_update())
    entry_ref = f"GCS-{request_id}" if request_id else None
    if entry_ref:
        done = (
            await db.execute(
                select(m.JournalEntry.source_id).where(
                    m.JournalEntry.tenant_id == tenant_id,
                    m.JournalEntry.source_type == SALE_SOURCE,
                    m.JournalEntry.reference == entry_ref,
                )
            )
        ).scalar_one_or_none()
        if done:
            row = await db.get(m.GiftCard, done)
            if row is not None and row.tenant_id == tenant_id:
                return row, False

    code = _code()
    if key == "mobile_money" and paid_ref:
        from app import till_payments

        await till_payments.claim(db, tenant_id=tenant_id, reference=paid_ref, amount=value, used_ref=f"Gift card {code}")

    row = m.GiftCard(
        tenant_id=tenant_id, code=code, balance=value, status="active",
        created_by=user_id, created_at=datetime.utcnow(),
    )
    db.add(row)
    await db.flush()
    from app.accounting import ensure_default_accounts, liquid_gl_for_payment_method, post_journal_entry

    await ensure_default_accounts(db, tenant_id)
    account, _label = liquid_gl_for_payment_method(key)
    description = f"Gift card {code} sold ({SALE_METHODS[key]})" + (f", ref {paid_ref}" if paid_ref else "")
    await post_journal_entry(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        description=description,
        reference=entry_ref or code,
        source_type=SALE_SOURCE,
        source_id=row.id,
        lines=[
            {"account_code": account, "debit": value, "credit": 0, "description": description},
            {"account_code": "2150", "debit": 0, "credit": value, "description": "Gift card liability"},
        ],
    )
    if key == "cash":
        from app.pos import record_till_cash

        await record_till_cash(
            db, tenant_id=tenant_id, user_id=user_id, movement_type="cash_in", amount=value,
            reason=f"Gift card {code} sold",
        )
    await db.flush()
    return row, True


async def get_gift_card(db: AsyncSession, *, tenant_id: str, code: str) -> m.GiftCard:
    key = (code or "").strip().upper()
    if not key:
        raise HTTPException(status_code=400, detail="Gift card code is required")
    row = (
        await db.execute(
            select(m.GiftCard).where(m.GiftCard.tenant_id == tenant_id, m.GiftCard.code == key)
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Gift card not found")
    return row


async def _customer(db: AsyncSession, tenant_id: str, party_id: str) -> m.Party:
    row = (
        await db.execute(
            select(m.Party).where(m.Party.id == party_id, m.Party.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Customer not found")
    return row


async def adjust_loyalty(
    db: AsyncSession,
    *,
    tenant_id: str,
    party_id: str,
    delta: float,
    post_journal: bool = True,
) -> m.Party:
    await lock_row(db, m.Party, party_id, tenant_id)
    party = await _customer(db, tenant_id, party_id)
    nxt = money_json(round(money_json(party.loyalty_points or 0) + money_json(delta), 2))
    if nxt < -1e-9:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INSUFFICIENT_LOYALTY",
                "message": "Not enough loyalty points",
                "available": money_json(party.loyalty_points or 0),
            },
        )
    party.loyalty_points = nxt
    await db.flush()
    if post_journal and abs(money_json(delta)) > 1e-9:
        from app.accounting import ensure_default_accounts, post_journal_entry

        await ensure_default_accounts(db, tenant_id)
        amount = money_json(round(abs(money_json(delta)), 2))
        if money_json(delta) > 0:
            lines = [
                {"account_code": "6110", "debit": amount, "credit": 0, "description": "Loyalty points added"},
                {"account_code": "2160", "debit": 0, "credit": amount, "description": "Loyalty liability"},
            ]
            description = "Loyalty points added"
        else:
            lines = [
                {"account_code": "2160", "debit": amount, "credit": 0, "description": "Loyalty points removed"},
                {"account_code": "6110", "debit": 0, "credit": amount, "description": "Loyalty promotion reversed"},
            ]
            description = "Loyalty points removed"
        await post_journal_entry(
            db,
            tenant_id=tenant_id,
            user_id=None,
            description=description,
            reference=party.id,
            source_type="loyalty_adjust",
            source_id=party.id,
            lines=lines,
        )
    return party


async def settle_pos_tenders(
    db: AsyncSession,
    *,
    tenant_id: str,
    party_id: str | None,
    payments: list[dict],
) -> None:
    """Spend gift-card balance and loyalty points for tenders already on the sale."""
    for pay in payments:
        method = pay.get("payment_method")
        amount = money_json(pay.get("amount") or 0)
        if method == "gift_card":
            code = pay.get("reference") or ""
            card = await get_gift_card(db, tenant_id=tenant_id, code=str(code))
            await lock_row(db, m.GiftCard, card.id, tenant_id)
            if card.status != "active":
                raise HTTPException(status_code=409, detail="Gift card is not active")
            if money_json(card.balance or 0) + 1e-9 < amount:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "INSUFFICIENT_GIFT_CARD",
                        "message": "Gift card balance is too low",
                        "available": money_json(card.balance or 0),
                    },
                )
            card.balance = money_json(round(money_json(card.balance or 0) - amount, 2))
            if card.balance <= 1e-9:
                card.balance = 0
                card.status = "redeemed"
        elif method == "loyalty":
            if not party_id:
                raise HTTPException(status_code=400, detail="Select a customer to spend loyalty points")
            await adjust_loyalty(
                db,
                tenant_id=tenant_id,
                party_id=party_id,
                delta=-amount,
                post_journal=False,
            )
    await db.flush()


async def award_sale_points(
    db: AsyncSession,
    *,
    tenant_id: str,
    party_id: str | None,
    total: float,
    payments: list[dict],
) -> float:
    if not party_id:
        return 0
    spent = sum(money_json(p.get("amount") or 0) for p in payments if p.get("payment_method") == "loyalty")
    basis = max(money_json(total) - spent, 0)
    earn = money_json(round(basis * LOYALTY_EARN_RATE, 2))
    if earn <= 0:
        return 0
    party = await adjust_loyalty(
        db, tenant_id=tenant_id, party_id=party_id, delta=earn, post_journal=True
    )
    return money_json(party.loyalty_points or 0)


def notice_payload(row: m.CheckoutPaymentNotice) -> dict:
    return {
        "id": row.id,
        "amount": money_json(row.amount),
        "method": row.method,
        "reference": row.reference,
        "note": row.note,
        "funds_captured": False,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def record_payment_notice(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    amount: float,
    method: str,
    reference: str,
    note: str | None,
) -> m.CheckoutPaymentNotice:
    value = money_json(round(money_json(amount), 2))
    if value <= 0:
        raise HTTPException(status_code=400, detail="Amount must be greater than zero")
    ref = require_honest_narrative(reference, label="payment reference", max_length=100)
    method_s = (method or "").strip().lower()
    if method_s not in {"cash", "card", "bank_transfer", "wallet", "other"}:
        raise HTTPException(status_code=400, detail="Unsupported payment method")
    row = m.CheckoutPaymentNotice(
        tenant_id=tenant_id,
        amount=value,
        method=method_s,
        reference=ref,
        note=optional_honest_narrative(note, label="payment note"),
        funds_captured=False,
        created_by=user_id,
        created_at=datetime.utcnow(),
    )
    db.add(row)
    await db.flush()
    return row
