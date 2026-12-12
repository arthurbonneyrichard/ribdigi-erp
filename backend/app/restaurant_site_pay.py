"""Pay for a restaurant website order online, through the company's own Paystack account.

The guest places the order; it waits (payment method "online") until Paystack says it is paid.
Only the server's own check with Paystack counts: the return page and the webhook both end in
`refresh`, which asks Paystack for the transaction and compares the amount. A paid order is
recorded as a card payment, so staff just complete it at the till (no money to take). An unpaid
one cannot be sent to the kitchen or completed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import till_payments as tp
from app.config import settings
from app.honesty import money_json

AWAITING = "online"
PAID_AS = "card"


async def available(db: AsyncSession, tenant_id: str) -> bool:
    """Guests can pay online: the company has a Paystack key (outside production, test mode counts)."""
    from app.ecommerce_payments import get_gateway

    row = await get_gateway(db, tenant_id)
    if row is not None and row.provider == "paystack" and row.secret_enc:
        return True
    return not tp._production()


async def _gateway(db: AsyncSession, tenant_id: str) -> tuple[str, str | None]:
    try:
        return await tp._gateway(db, tenant_id)
    except HTTPException:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ONLINE_PAY_NOT_SET_UP",
                "message": "Online payment is not set up for this restaurant. Please pay at the restaurant.",
            },
        ) from None


async def latest_intent(db: AsyncSession, order_id: str) -> m.TillPaymentIntent | None:
    return (
        await db.execute(
            select(m.TillPaymentIntent)
            .where(m.TillPaymentIntent.order_id == order_id)
            .order_by(m.TillPaymentIntent.created_at.desc())
        )
    ).scalars().first()


async def paid_intent(db: AsyncSession, order: m.RestaurantOrder) -> m.TillPaymentIntent | None:
    return (
        await db.execute(
            select(m.TillPaymentIntent).where(
                m.TillPaymentIntent.order_id == order.id, m.TillPaymentIntent.status == "success"
            )
        )
    ).scalars().first()


async def paid_order_ids(db: AsyncSession, order_ids: set[str]) -> set[str]:
    if not order_ids:
        return set()
    rows = await db.execute(
        select(m.TillPaymentIntent.order_id).where(
            m.TillPaymentIntent.order_id.in_(order_ids), m.TillPaymentIntent.status == "success"
        )
    )
    return {r for r in rows.scalars() if r}


async def start(db: AsyncSession, *, tenant: m.Tenant, order: m.RestaurantOrder, email: str | None) -> dict:
    """Begin (or begin again) paying the whole bill. Returns where to send the guest."""
    if order.payment_method != AWAITING or order.status in {"completed", "cancelled", "voided", "refunded"}:
        raise HTTPException(status_code=409, detail="This order is not waiting for online payment")
    kind, secret = await _gateway(db, tenant.id)
    for old in (
        await db.execute(
            select(m.TillPaymentIntent).where(
                m.TillPaymentIntent.order_id == order.id, m.TillPaymentIntent.status.in_(("pending", "otp"))
            )
        )
    ).scalars():
        old.status = "failed"
        old.message = "Replaced by a new payment attempt"
    amount = money_json(order.total_amount)
    row = m.TillPaymentIntent(
        tenant_id=tenant.id,
        reference=f"site_{secrets.token_hex(12)}",
        desk="restaurant",
        amount=amount,
        currency=(tenant.currency or "GHS")[:3],
        provider="paystack",
        order_id=order.id,
        status="pending",
        message="Waiting for payment",
    )
    db.add(row)
    await db.flush()
    base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    back = f"{base}/order/{tenant.slug}"
    if kind == "mock":
        return {"reference": row.reference, "pay_url": f"{back}?paid={row.reference}", "test_mode": True}
    payer = (email or "").strip() or f"guest-{order.order_number.lower()}@{tenant.slug}.ribdigi.com"
    data = await tp._call(
        secret or "",
        "POST",
        "/transaction/initialize",
        {
            "email": payer,
            "amount": int(round(amount * 100)),
            "currency": row.currency,
            "reference": row.reference,
            "callback_url": f"{back}?paid={row.reference}",
            "channels": ["card", "mobile_money"],
            "metadata": {"source": "ribdigi_restaurant_site", "order": order.order_number},
        },
    )
    url = str((data.get("data") or {}).get("authorization_url") or "")
    if data.get("status") is False or not url.startswith("https://"):
        row.status = "failed"
        row.message = str(data.get("message") or "Paystack refused the payment")[:255]
        await db.flush()
        raise HTTPException(status_code=502, detail="Online payment could not start. Please pay at the restaurant.")
    return {"reference": row.reference, "pay_url": url, "test_mode": False}


async def refresh(db: AsyncSession, tenant: m.Tenant, order: m.RestaurantOrder) -> m.TillPaymentIntent | None:
    """Ask Paystack about an order's open payment; when it is paid, record the order as paid."""
    intent = await latest_intent(db, order.id)
    if intent is None:
        return None
    if intent.status in {"pending", "otp"}:
        # A guest watching the page asks every few seconds; Paystack hears from us at most every 3.
        checked_before = intent.message != "Waiting for payment"  # a fresh payment is checked at once
        recent = checked_before and (datetime.utcnow() - (intent.updated_at or intent.created_at)).total_seconds() < 3
        kind, _ = await tp._gateway(db, tenant.id) if await available(db, tenant.id) else ("none", None)
        if kind == "none" or (recent and kind != "mock"):
            return intent
        intent = await tp.check(db, tenant_id=tenant.id, reference=intent.reference)
    if intent.status == "success" and order.payment_method == AWAITING:
        await _mark_paid(db, tenant, order, intent)
    return intent


async def _mark_paid(db: AsyncSession, tenant: m.Tenant, order: m.RestaurantOrder, intent: m.TillPaymentIntent) -> None:
    from app.locks import lock_row

    await lock_row(db, m.RestaurantOrder, order.id, tenant.id)
    await db.refresh(order)
    if order.payment_method != AWAITING:
        return  # a second answer for the same payment
    intent.used_ref = order.order_number[:80]
    if order.status in {"cancelled", "voided", "refunded"}:
        from app import notifications as notifications_svc

        await notifications_svc.create_notification(
            db,
            tenant_id=tenant.id,
            category="system",
            title="Refund needed: online order payment",
            message=(
                f"{intent.currency} {money_json(intent.amount):.2f} was paid online (reference {intent.reference}) "
                f"for order {order.order_number}, which was cancelled. Refund it at Paystack."
            )[:500],
            roles=["company_admin", "super_admin", "accountant"],
            entity_type="restaurant_order",
            entity_id=order.id,
        )
        await db.flush()
        return
    order.payment_method = PAID_AS
    await db.flush()


def verify_signature(secret: str, body: bytes, signature: str | None) -> bool:
    provided = (signature or "").strip()
    if not provided or not (secret or "").strip():
        return False
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(digest, provided)


async def handle_webhook(db: AsyncSession, tenant: m.Tenant, body: bytes, signature: str | None) -> dict:
    """Paystack's own event. Signed with the company's secret key; the payment is still checked with Paystack."""
    from app.ecommerce_payments import get_gateway
    from app.ecommerce_secrets import decrypt_ecommerce_secret

    row = await get_gateway(db, tenant.id)
    if row is None or row.provider != "paystack" or not row.secret_enc:
        raise HTTPException(status_code=404, detail="Online payment is not set up")
    if not verify_signature(decrypt_ecommerce_secret(row.secret_enc), body, signature):
        raise HTTPException(status_code=401, detail="Invalid signature")
    try:
        event = json.loads(body.decode("utf-8") or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Body must be JSON") from exc
    reference = str(((event.get("data") or {}) if isinstance(event, dict) else {}).get("reference") or "")
    if event.get("event") != "charge.success" or not reference.startswith("site_"):
        return {"ok": True, "ignored": True}
    intent = (
        await db.execute(
            select(m.TillPaymentIntent).where(
                m.TillPaymentIntent.tenant_id == tenant.id, m.TillPaymentIntent.reference == reference
            )
        )
    ).scalar_one_or_none()
    order = await db.get(m.RestaurantOrder, intent.order_id) if intent is not None and intent.order_id else None
    if order is None or order.tenant_id != tenant.id:
        return {"ok": True, "ignored": True}
    await refresh(db, tenant, order)
    return {"ok": True}
