"""Sales quotations, orders, and returns."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.locks import lock_row, lock_with_party
from app.document_display import enrich_document_items
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative
from app.inventory import apply_stock_change
from app.doc_numbers import (
    next_credit_note_number,
    next_quotation_number,
    next_sales_order_number,
    next_sales_return_number,
)
from app.sales import create_sales_invoice, get_customer, require_active_customer, get_invoice, list_invoice_items
from app.tax import resolve_product_tax
from app.catalog import get_variant, resolve_sale_line

RETURN_REASONS = frozenset({"damaged", "wrong_item", "defective", "customer_change", "other"})
RETURN_CONDITIONS = frozenset({"sellable", "discard"})
# Manage list statuses (full quotation lifecycle).
QT_MANAGE_STATUSES = frozenset(
    {"draft", "sent", "accepted", "rejected", "expired", "converted"}
)
# Manage list statuses (full sales order fulfillment lifecycle).
SO_MANAGE_STATUSES = frozenset(
    {
        "draft",
        "confirmed",
        "processing",
        "shipped",
        "delivered",
        "invoiced",
        "cancelled",
    }
)


async def _prepare_lines(
    db: AsyncSession,
    tenant_id: str,
    items: list[dict],
    *,
    customer_id: str | None = None,
    sales_channel: str | None = None,
) -> tuple[float, float, list[tuple[dict, float]]]:
    from app.uom import resolve_line_unit
    from app.sale_discounts import resolve_discount
    from app.trade import assert_moq

    if not items:
        raise HTTPException(status_code=400, detail="At least one line item is required")
    subtotal = 0.0
    tax_total = 0.0
    prepared: list[tuple[dict, float]] = []
    for item in items:
        product, variant, unit = await resolve_sale_line(
            db, tenant_id, item, customer_id=customer_id, sales_channel=sales_channel
        )
        unit_id, qty, qty_base = await resolve_line_unit(
            db,
            tenant_id=tenant_id,
            product=product,
            unit_id=item.get("unit_id"),
            quantity=money_json(item["quantity"]),
        )
        assert_moq(product, qty_base or qty, sales_channel or "retail")
        gross = money_json(round(qty * unit, 2))
        discount = money_json(item.get("discount") or 0)
        discount, line_disc_type, line_disc_pct = resolve_discount(
            base_amount=gross,
            discount=discount,
            discount_type=item.get("discount_type") or "fixed",
            discount_percent=item.get("discount_percent") or 0,
            label="Line discount",
        )
        # Auto-apply best FMCG trade scheme when no explicit line discount.
        if discount <= 0 and item.get("apply_fmcg_scheme", True) is not False:
            try:
                from app import fmcg as fmcg_svc
                from app import packages as packages_svc
                from app import tenants as tenants_svc

                tenant = await tenants_svc.get_tenant(db, tenant_id)
                if packages_svc.module_allowed(tenant, "fmcg"):
                    scheme_disc, _meta = await fmcg_svc.best_line_scheme_discount(
                        db,
                        tenant_id=tenant_id,
                        product_id=product.id,
                        line_qty=float(qty),
                        line_amount=float(gross),
                    )
                    if scheme_disc > 0:
                        discount = money_json(min(scheme_disc, gross))
                        line_disc_type = "fixed"
                        line_disc_pct = 0
            except Exception:
                pass
        explicit = item.get("tax_rate")
        if explicit is not None:
            spec = await resolve_product_tax(
                db, tenant_id, product, explicit_rate=money_json(explicit)
            )
        else:
            spec = await resolve_product_tax(db, tenant_id, product, explicit_rate=None)
        taxable_base = money_json(round(gross - discount, 2))
        line_sub, line_tax, line_total = spec.compute_amounts(taxable_base)
        subtotal += line_sub
        if not spec.is_reverse_charge:
            tax_total += line_tax
        prepared.append(
            (
                {
                    "product_id": product.id,
                    "variant_id": variant.id if variant else None,
                    "quantity": qty,
                    "unit_id": unit_id,
                    "unit_price": unit,
                    "tax_rate": spec.rate_pct,
                    "discount": discount,
                    "discount_type": line_disc_type,
                    "discount_percent": line_disc_pct,
                    "line_total": line_total,
                },
                line_total,
            )
        )
    return money_json(round(subtotal, 2)), money_json(round(tax_total, 2)), prepared


def _doc_line_tax(item) -> float:
    """Tax inside one quote/order line (lines store rate and total, not the tax amount)."""
    rate = money_json(item.tax_rate or 0)
    total = money_json(item.line_total)
    if rate <= 0 or total <= 0:
        return money_json(0)
    base = money_json(round(money_json(item.quantity) * money_json(item.unit_price) - money_json(getattr(item, "discount", 0) or 0), 2))
    if total > base + 0.005:
        return money_json(round(total - base, 2))
    # Tax-inclusive price: the tax sits inside the line total.
    return money_json(round(total - total / (1 + rate / 100.0), 2))


def _stamp(prefix: str) -> str:
    return f"{prefix}-{datetime.utcnow():%Y%m%d%H%M%S%f}"


# --- Quotations ---


async def get_quotation(db: AsyncSession, tenant_id: str, quotation_id: str) -> m.SalesQuotation:
    row = (
        await db.execute(
            select(m.SalesQuotation).where(
                m.SalesQuotation.id == quotation_id,
                m.SalesQuotation.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Quotation not found")
    return row


async def list_quotation_items(db: AsyncSession, tenant_id: str, quotation_id: str) -> list[m.SalesQuotationItem]:
    return (
        await db.execute(
            select(m.SalesQuotationItem).where(
                m.SalesQuotationItem.tenant_id == tenant_id,
                m.SalesQuotationItem.quotation_id == quotation_id,
            )
        )
    ).scalars().all()


async def _party_name(db: AsyncSession, party_id: str | None) -> str | None:
    """Customer name for list screens (the party may be hidden from the customer picker)."""
    if not party_id:
        return None
    party = await db.get(m.Party, party_id)
    return party.name if party else None


async def serialize_quotation(db: AsyncSession, quote: m.SalesQuotation) -> dict:
    items = await list_quotation_items(db, quote.tenant_id, quote.id)
    payload = {
        "id": quote.id,
        "quotation_number": quote.quotation_number,
        "customer_id": quote.customer_id,
        "customer_name": await _party_name(db, quote.customer_id),
        "status": quote.status,
        "subtotal": money_json(quote.subtotal),
        "tax_amount": money_json(quote.tax_amount),
        "discount_amount": money_json(quote.discount_amount),
        "discount_type": getattr(quote, "discount_type", None) or "fixed",
        "discount_percent": money_json(getattr(quote, "discount_percent", None) or 0),
        "total_amount": money_json(quote.total_amount),
        "valid_until": quote.valid_until,
        "notes": quote.notes,
        "rejection_reason": quote.rejection_reason,
        "converted_order_id": quote.converted_order_id,
        "converted_invoice_id": quote.converted_invoice_id,
        "emailed_at": quote.emailed_at,
        "emailed_to": quote.emailed_to,
        "sales_channel": getattr(quote, "sales_channel", None) or "retail",
        "created_at": quote.created_at,
        "items": [
            {
                "id": i.id,
                "product_id": i.product_id,
                "variant_id": i.variant_id,
                "quantity": money_json(i.quantity),
                "unit_id": i.unit_id,
                "unit_price": money_json(i.unit_price),
                "tax_rate": money_json(i.tax_rate),
                "discount": money_json(i.discount),
                "discount_type": getattr(i, "discount_type", None) or "fixed",
                "discount_percent": money_json(getattr(i, "discount_percent", None) or 0),
                "line_total": money_json(i.line_total),
                "line_tax": _doc_line_tax(i),
            }
            for i in items
        ],
    }
    await enrich_document_items(db, quote.tenant_id, payload["items"])
    return payload


async def create_quotation(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    customer_id: str,
    items: list[dict],
    discount_amount: float = 0,
    discount_type: str | None = "fixed",
    discount_percent: float = 0,
    notes: str | None = None,
    valid_days: int = 14,
    sales_channel: str | None = None,
) -> m.SalesQuotation:
    await require_active_customer(db, tenant_id, customer_id)
    from app.trade import resolve_document_channel

    channel = await resolve_document_channel(
        db, tenant_id=tenant_id, requested=sales_channel, source="quote"
    )
    subtotal, tax_total, prepared = await _prepare_lines(
        db, tenant_id, items, customer_id=customer_id, sales_channel=channel
    )
    from app.sale_discounts import resolve_discount

    header_base = money_json(round(subtotal + tax_total, 2))
    discount_amount = money_json(discount_amount or 0)
    discount_amount, header_disc_type, header_disc_pct = resolve_discount(
        base_amount=header_base,
        discount=discount_amount,
        discount_type=discount_type,
        discount_percent=discount_percent or 0,
        label="Sale discount",
    )
    total = money_json(round(subtotal + tax_total - discount_amount, 2))
    if total < 0:
        raise HTTPException(status_code=400, detail="Total cannot be negative")
    quote = m.SalesQuotation(
        tenant_id=tenant_id,
        quotation_number=await next_quotation_number(db, tenant_id),
        customer_id=customer_id,
        status="draft",
        subtotal=subtotal,
        tax_amount=tax_total,
        discount_amount=discount_amount,
        discount_type=header_disc_type,
        discount_percent=header_disc_pct,
        total_amount=total,
        valid_until=datetime.utcnow() + timedelta(days=max(valid_days, 1)),
        notes=optional_honest_narrative(notes, label="quotation notes"),
        created_by=user_id,
        sales_channel=channel,
    )
    db.add(quote)
    await db.flush()
    for line, _ in prepared:
        db.add(m.SalesQuotationItem(tenant_id=tenant_id, quotation_id=quote.id, **line))
    await db.flush()
    return quote


async def send_quotation(
    db: AsyncSession,
    tenant_id: str,
    quotation_id: str,
    *,
    to: str | None = None,
) -> tuple[m.SalesQuotation, dict]:
    """Email quotation to customer, then mark status=sent. Delivery must succeed first."""
    from app import emailer

    quote = await get_quotation(db, tenant_id, quotation_id)
    if quote.status not in {"draft", "sent"}:
        raise HTTPException(status_code=409, detail=f"Cannot send quotation in status {quote.status}")
    if quote.valid_until and quote.valid_until < datetime.utcnow() and quote.status == "draft":
        quote.status = "expired"
        await db.flush()
        raise HTTPException(status_code=409, detail="Quotation has expired")

    customer = await get_customer(db, tenant_id, quote.customer_id)
    recipient = (to or customer.email or "").strip()
    if not recipient:
        raise HTTPException(
            status_code=400,
            detail="This customer has no email address. Add one to the customer, or type an address in Email to.",
        )

    tenant = await db.get(m.Tenant, tenant_id)
    company_name = tenant.company_name if tenant else "RIBDIGI ERP"
    currency = (tenant.currency if tenant else None) or "GHS"
    payload = await serialize_quotation(db, quote)

    result = await emailer.send_quotation_email(
        to=recipient,
        company_name=company_name,
        currency=currency,
        customer_name=customer.name,
        quotation=payload,
        tenant=tenant,
    )
    if not result.sent:
        if result.mode == "disabled":
            raise HTTPException(status_code=503, detail="Email delivery is disabled")
        raise HTTPException(status_code=502, detail=result.error or "Email send failed")

    now = datetime.utcnow()
    quote.status = "sent"
    quote.emailed_at = now
    quote.emailed_to = recipient
    quote.updated_at = now
    await db.flush()
    delivery = {
        "sent": result.sent,
        "mode": result.mode,
        "to": recipient,
        "emailed_at": now.isoformat(),
    }
    return quote, delivery


async def accept_quotation(db: AsyncSession, tenant_id: str, quotation_id: str) -> m.SalesQuotation:
    await lock_row(db, m.SalesQuotation, quotation_id, tenant_id)
    quote = await get_quotation(db, tenant_id, quotation_id)
    if quote.status not in {"draft", "sent"}:
        raise HTTPException(status_code=409, detail=f"Cannot accept quotation in status {quote.status}")
    if quote.valid_until and quote.valid_until < datetime.utcnow():
        quote.status = "expired"
        await db.flush()
        raise HTTPException(status_code=409, detail="Quotation has expired")
    quote.status = "accepted"
    quote.updated_at = datetime.utcnow()
    await db.flush()
    return quote


async def reject_quotation(
    db: AsyncSession,
    tenant_id: str,
    quotation_id: str,
    *,
    reason: str | None = None,
) -> m.SalesQuotation:
    await lock_row(db, m.SalesQuotation, quotation_id, tenant_id)
    quote = await get_quotation(db, tenant_id, quotation_id)
    if quote.status not in {"draft", "sent"}:
        raise HTTPException(status_code=409, detail=f"Cannot reject quotation in status {quote.status}")
    if quote.valid_until and quote.valid_until < datetime.utcnow():
        quote.status = "expired"
        await db.flush()
        raise HTTPException(status_code=409, detail="Quotation has expired")
    reason_s = require_honest_narrative(reason, label="rejection reason")
    quote.status = "rejected"
    quote.rejection_reason = reason_s
    quote.updated_at = datetime.utcnow()
    await db.flush()
    return quote


# --- Orders ---


async def get_order(db: AsyncSession, tenant_id: str, order_id: str) -> m.SalesOrder:
    row = (
        await db.execute(
            select(m.SalesOrder).where(m.SalesOrder.id == order_id, m.SalesOrder.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Sales order not found")
    return row


async def list_order_items(db: AsyncSession, tenant_id: str, order_id: str) -> list[m.SalesOrderItem]:
    return (
        await db.execute(
            select(m.SalesOrderItem).where(
                m.SalesOrderItem.tenant_id == tenant_id,
                m.SalesOrderItem.sales_order_id == order_id,
            )
        )
    ).scalars().all()


async def serialize_order(db: AsyncSession, order: m.SalesOrder) -> dict:
    items = await list_order_items(db, order.tenant_id, order.id)
    from app.reservations import list_order_reservations

    reservations = await list_order_reservations(db, order.tenant_id, order.id, status=None)
    active = [r for r in reservations if r.status == "active"]
    reserved_by_item = {
        r.sales_order_item_id: money_json(r.quantity) for r in active if r.sales_order_item_id
    }
    payload = {
        "id": order.id,
        "order_number": order.order_number,
        "customer_id": order.customer_id,
        "customer_name": await _party_name(db, order.customer_id),
        "quotation_id": order.quotation_id,
        "store_id": getattr(order, "store_id", None),
        "delivery_date": getattr(order, "delivery_date", None),
        "delivery_address": getattr(order, "delivery_address", None),
        "status": order.status,
        "subtotal": money_json(order.subtotal),
        "tax_amount": money_json(order.tax_amount),
        "discount_amount": money_json(order.discount_amount),
        "discount_type": getattr(order, "discount_type", None) or "fixed",
        "discount_percent": money_json(getattr(order, "discount_percent", None) or 0),
        "total_amount": money_json(order.total_amount),
        "notes": order.notes,
        "converted_invoice_id": order.converted_invoice_id,
        "confirmed_at": order.confirmed_at,
        "processing_at": getattr(order, "processing_at", None),
        "shipped_at": getattr(order, "shipped_at", None),
        "delivered_at": getattr(order, "delivered_at", None),
        "delivery_note_number": getattr(order, "delivery_note_number", None),
        "sales_channel": getattr(order, "sales_channel", None) or "retail",
        "created_at": order.created_at,
        "reserved_qty": money_json(round(sum(money_json(r.quantity) for r in active), 3)),
        "reservation_status": (
            "active"
            if active
            else ("consumed" if any(r.status == "consumed" for r in reservations) else None)
        ),
        "can_process": order.status == "confirmed",
        "can_fulfill": order.status in {"confirmed", "processing"},
        "can_ship": order.status == "processing",
        "can_deliver": order.status == "shipped",
        "can_cancel": order.status in {"draft", "confirmed", "processing"},
        "can_invoice": order.status in {"draft", "confirmed", "processing", "shipped", "delivered"},
        "items": [
            {
                "id": i.id,
                "product_id": i.product_id,
                "variant_id": i.variant_id,
                "quantity": money_json(i.quantity),
                "unit_id": i.unit_id,
                "unit_price": money_json(i.unit_price),
                "tax_rate": money_json(i.tax_rate),
                "discount": money_json(i.discount),
                "discount_type": getattr(i, "discount_type", None) or "fixed",
                "discount_percent": money_json(getattr(i, "discount_percent", None) or 0),
                "line_total": money_json(i.line_total),
                "line_tax": _doc_line_tax(i),
                "qty_fulfilled": money_json(getattr(i, "qty_fulfilled", 0) or 0),
                "reserved_qty": reserved_by_item.get(i.id, 0.0),
            }
            for i in items
        ],
    }
    await enrich_document_items(db, order.tenant_id, payload["items"])
    return payload


async def create_order(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    customer_id: str,
    items: list[dict],
    discount_amount: float = 0,
    discount_type: str | None = "fixed",
    discount_percent: float = 0,
    notes: str | None = None,
    quotation_id: str | None = None,
    store_id: str | None = None,
    delivery_date: datetime | None = None,
    delivery_address: str | None = None,
    sales_channel: str | None = None,
) -> m.SalesOrder:
    await require_active_customer(db, tenant_id, customer_id)
    if quotation_id:
        quote = await get_quotation(db, tenant_id, quotation_id)
        if quote.customer_id != customer_id:
            raise HTTPException(status_code=400, detail="Quotation customer mismatch")
        if sales_channel is None:
            sales_channel = getattr(quote, "sales_channel", None)
    resolved_store_id = None
    if store_id:
        from app.stores import get_store
        from app import store_access as store_access_svc

        store = await get_store(db, tenant_id, store_id)
        await store_access_svc.assert_store_access(
            db, tenant_id=tenant_id, user_id=user_id, store_id=store.id
        )
        resolved_store_id = store.id
    from app.trade import resolve_document_channel

    channel = await resolve_document_channel(
        db, tenant_id=tenant_id, requested=sales_channel, source="order"
    )
    subtotal, tax_total, prepared = await _prepare_lines(
        db, tenant_id, items, customer_id=customer_id, sales_channel=channel
    )
    from app.sale_discounts import resolve_discount

    header_base = money_json(round(subtotal + tax_total, 2))
    discount_amount = money_json(discount_amount or 0)
    discount_amount, header_disc_type, header_disc_pct = resolve_discount(
        base_amount=header_base,
        discount=discount_amount,
        discount_type=discount_type,
        discount_percent=discount_percent or 0,
        label="Sale discount",
    )
    total = money_json(round(subtotal + tax_total - discount_amount, 2))
    order = m.SalesOrder(
        tenant_id=tenant_id,
        order_number=await next_sales_order_number(db, tenant_id),
        customer_id=customer_id,
        quotation_id=quotation_id,
        store_id=resolved_store_id,
        delivery_date=delivery_date,
        delivery_address=optional_honest_narrative(
            delivery_address, label="sales order delivery address", max_length=500
        ),
        status="draft",
        subtotal=subtotal,
        tax_amount=tax_total,
        discount_amount=discount_amount,
        discount_type=header_disc_type,
        discount_percent=header_disc_pct,
        total_amount=total,
        notes=optional_honest_narrative(notes, label="sales order notes"),
        created_by=user_id,
        sales_channel=channel,
    )
    db.add(order)
    await db.flush()
    for line, _ in prepared:
        db.add(m.SalesOrderItem(tenant_id=tenant_id, sales_order_id=order.id, **line))
    await db.flush()

    from app.notifications import create_notification

    await create_notification(
        db,
        tenant_id=tenant_id,
        category="new_order",
        title="Sales order created",
        message=f"Order {order.order_number} created for {money_json(order.total_amount or 0):.2f}.",
        entity_type="sales_order",
        entity_id=order.id,
    )
    return order


async def convert_quotation_to_order(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    quotation_id: str,
) -> m.SalesOrder:
    await lock_row(db, m.SalesQuotation, quotation_id, tenant_id)
    quote = await get_quotation(db, tenant_id, quotation_id)
    if quote.status not in {"draft", "sent", "accepted"}:
        raise HTTPException(status_code=409, detail=f"Cannot convert quotation in status {quote.status}")
    if quote.valid_until and quote.valid_until < datetime.utcnow() and quote.status != "accepted":
        quote.status = "expired"
        await db.flush()
        raise HTTPException(status_code=409, detail="Quotation has expired")
    items = await list_quotation_items(db, tenant_id, quote.id)
    order = await create_order(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        customer_id=quote.customer_id,
        items=[
            {
                "product_id": i.product_id,
                "variant_id": i.variant_id,
                "quantity": money_json(i.quantity),
                "unit_id": i.unit_id,
                "unit_price": money_json(i.unit_price),
                "tax_rate": money_json(i.tax_rate),
                "discount": money_json(i.discount),
            }
            for i in items
        ],
        discount_amount=money_json(quote.discount_amount or 0),
        notes=quote.notes,
        quotation_id=quote.id,
        sales_channel=getattr(quote, "sales_channel", None),
    )
    quote.status = "converted"
    quote.converted_order_id = order.id
    quote.updated_at = datetime.utcnow()
    await db.flush()
    return order


async def confirm_order(
    db: AsyncSession,
    tenant_id: str,
    order_id: str,
    *,
    user_id: str,
    store_id: str | None = None,
    delivery_date: datetime | None = None,
    delivery_address: str | None = None,
) -> m.SalesOrder:
    await lock_row(db, m.SalesOrder, order_id, tenant_id)
    order = await get_order(db, tenant_id, order_id)
    if order.status != "draft":
        raise HTTPException(status_code=409, detail=f"Cannot confirm order in status {order.status}")
    if store_id:
        from app.stores import get_store
        from app import store_access as store_access_svc

        store = await get_store(db, tenant_id, store_id)
        await store_access_svc.assert_store_access(
            db, tenant_id=tenant_id, user_id=user_id, store_id=store.id
        )
        order.store_id = store.id
    if delivery_date is not None:
        order.delivery_date = delivery_date
    if delivery_address is not None:
        order.delivery_address = optional_honest_narrative(
            delivery_address, label="sales order delivery address", max_length=500
        )
    if not order.store_id:
        raise HTTPException(
            status_code=400,
            detail="store_id is required to confirm a sales order (soft inventory reservation)",
        )
    from app import store_access as store_access_svc

    await store_access_svc.assert_store_access(
        db, tenant_id=tenant_id, user_id=user_id, store_id=order.store_id
    )

    from app.stores import warehouse_for_store
    from app.reservations import reserve_order

    wh = await warehouse_for_store(db, tenant_id, order.store_id)
    items = await list_order_items(db, tenant_id, order.id)
    await reserve_order(db, tenant_id=tenant_id, order=order, items=items, warehouse_id=wh.id)

    order.status = "confirmed"
    order.confirmed_at = datetime.utcnow()
    order.updated_at = datetime.utcnow()
    from app.notifications import create_notification

    await create_notification(
        db,
        tenant_id=tenant_id,
        category="new_order",
        title="Sales order confirmed",
        message=f"Order {order.order_number} confirmed; inventory reserved.",
        entity_type="sales_order",
        entity_id=order.id,
    )
    await db.flush()
    return order


ORDER_CANCELABLE = frozenset({"draft", "confirmed", "processing"})
ORDER_INVOICEABLE = frozenset({"draft", "confirmed", "processing", "shipped", "delivered"})
# Soft holds remain active through fulfillment until cancel or invoice post.
ORDER_RESERVED_STATUSES = frozenset({"confirmed", "processing", "shipped", "delivered"})


async def _advance_order(
    db: AsyncSession,
    *,
    tenant_id: str,
    order_id: str,
    from_status: str,
    to_status: str,
    stamp_field: str,
    notify_title: str,
    notify_message: str,
) -> m.SalesOrder:
    await lock_row(db, m.SalesOrder, order_id, tenant_id)
    order = await get_order(db, tenant_id, order_id)
    if order.status != from_status:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot move order to {to_status} from status {order.status}",
        )
    order.status = to_status
    setattr(order, stamp_field, datetime.utcnow())
    order.updated_at = datetime.utcnow()
    from app.notifications import create_notification

    await create_notification(
        db,
        tenant_id=tenant_id,
        category="system",
        title=notify_title,
        message=notify_message.format(number=order.order_number),
        entity_type="sales_order",
        entity_id=order.id,
    )
    await db.flush()
    return order


async def start_processing_order(db: AsyncSession, tenant_id: str, order_id: str) -> m.SalesOrder:
    return await _advance_order(
        db,
        tenant_id=tenant_id,
        order_id=order_id,
        from_status="confirmed",
        to_status="processing",
        stamp_field="processing_at",
        notify_title="Sales order processing",
        notify_message="Order {number} is now processing.",
    )


async def _order_warehouse_id(db: AsyncSession, tenant_id: str, order: m.SalesOrder) -> str | None:
    if not order.store_id:
        return None
    from app.stores import warehouse_for_store

    warehouse = await warehouse_for_store(db, tenant_id, order.store_id)
    return warehouse.id


async def issue_order_stock(
    db: AsyncSession,
    *,
    tenant_id: str,
    order: m.SalesOrder,
    product_id: str,
    quantity: float,
    user_id: str | None = None,
) -> None:
    """Remove fulfilled quantity from stock once. Invoice posting skips this quantity."""
    qty = money_json(quantity)
    if qty <= 0:
        return
    warehouse_id = await _order_warehouse_id(db, tenant_id, order)
    if warehouse_id:
        from app.inventory import allocate_unlocated_stock

        await allocate_unlocated_stock(
            db,
            tenant_id=tenant_id,
            warehouse_id=warehouse_id,
            product_id=product_id,
        )
    await apply_stock_change(
        db,
        tenant_id=tenant_id,
        product_id=product_id,
        quantity_delta=-qty,
        movement_type="stock_out",
        user_id=user_id,
        reference_type="sales_order",
        reference_id=order.id,
        notes=f"Sales order {order.order_number} fulfilled",
        warehouse_id=warehouse_id,
    )
    if not warehouse_id:
        return
    from app.reservations import list_order_reservations

    left = qty
    now = datetime.utcnow()
    for row in await list_order_reservations(db, tenant_id, order.id, status="active"):
        if row.product_id != product_id or left <= 1e-9:
            continue
        held = money_json(row.quantity or 0)
        use = min(held, left)
        row.quantity = money_json(held - use)
        left = money_json(left - use)
        if money_json(row.quantity or 0) <= 1e-9:
            row.quantity = 0
            row.status = "consumed"
            row.consumed_at = now
    await db.flush()


async def ship_order(db: AsyncSession, tenant_id: str, order_id: str) -> m.SalesOrder:
    order = await _advance_order(
        db,
        tenant_id=tenant_id,
        order_id=order_id,
        from_status="processing",
        to_status="shipped",
        stamp_field="shipped_at",
        notify_title="Sales order shipped",
        notify_message="Order {number} has been shipped.",
    )
    if not getattr(order, "delivery_note_number", None):
        from app.trade import allocate_delivery_note_number

        order.delivery_note_number = await allocate_delivery_note_number(db, tenant_id)
        await db.flush()
    items = await list_order_items(db, tenant_id, order.id)
    for item in items:
        already = money_json(getattr(item, "qty_fulfilled", 0) or 0)
        ordered = money_json(item.quantity or 0)
        if already <= 1e-9 and ordered > 0:
            await issue_order_stock(
                db,
                tenant_id=tenant_id,
                order=order,
                product_id=item.product_id,
                quantity=ordered,
            )
            item.qty_fulfilled = ordered
    await db.flush()
    return order


async def fulfill_order(
    db: AsyncSession,
    *,
    tenant_id: str,
    order_id: str,
    items: list[dict],
) -> m.SalesOrder:
    """Record a partial fill and remove that quantity from stock."""
    order = await get_order(db, tenant_id, order_id)
    if order.status not in {"confirmed", "processing"}:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot fulfill order in status {order.status}",
        )
    if not items:
        raise HTTPException(status_code=400, detail="At least one fulfill line is required")
    lines = await list_order_items(db, tenant_id, order.id)
    by_product: dict[str, m.SalesOrderItem] = {i.product_id: i for i in lines}
    for raw in items:
        product_id = str(raw.get("product_id") or "").strip()
        take = money_json(raw.get("quantity") or 0)
        if take <= 0:
            raise HTTPException(status_code=400, detail="Fulfill quantity must be greater than zero")
        line = by_product.get(product_id)
        if not line:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ORDER_LINE_MISMATCH",
                    "message": "Product is not on this sales order",
                    "product_id": product_id,
                },
            )
        already = money_json(getattr(line, "qty_fulfilled", 0) or 0)
        remaining = money_json(max(money_json(line.quantity or 0) - already, 0))
        if take - remaining > 1e-9:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "FULFILL_QTY_EXCEEDED",
                    "message": "Cannot fulfill more than remaining ordered quantity",
                    "remaining": remaining,
                    "requested": take,
                },
            )
        await issue_order_stock(
            db,
            tenant_id=tenant_id,
            order=order,
            product_id=product_id,
            quantity=take,
        )
        line.qty_fulfilled = money_json(already + take)
    if order.status == "confirmed":
        order.status = "processing"
        order.processing_at = order.processing_at or datetime.utcnow()
    order.updated_at = datetime.utcnow()
    await db.flush()
    return order


async def deliver_order(db: AsyncSession, tenant_id: str, order_id: str) -> m.SalesOrder:
    return await _advance_order(
        db,
        tenant_id=tenant_id,
        order_id=order_id,
        from_status="shipped",
        to_status="delivered",
        stamp_field="delivered_at",
        notify_title="Sales order delivered",
        notify_message="Order {number} has been delivered.",
    )


async def cancel_order(
    db: AsyncSession,
    tenant_id: str,
    order_id: str,
    *,
    user_id: str | None = None,
    reason: str | None = None,
) -> m.SalesOrder:
    await lock_row(db, m.SalesOrder, order_id, tenant_id)
    reason_s = require_honest_narrative(reason, label="cancel reason")
    order = await get_order(db, tenant_id, order_id)
    if order.status not in ORDER_CANCELABLE:
        raise HTTPException(status_code=409, detail=f"Cannot cancel order in status {order.status}")
    if order.status in ORDER_RESERVED_STATUSES:
        from app.reservations import release_order_reservations

        await release_order_reservations(db, tenant_id=tenant_id, order_id=order.id)
    order.status = "cancelled"
    order.notes = ((order.notes or "") + f"\nCancel: {reason_s}").strip()
    order.updated_at = datetime.utcnow()
    db.add(
        m.AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            action="so_cancelled",
            entity="sales_order",
            entity_id=order.id,
            details={"order_number": order.order_number, "reason": reason_s},
        )
    )
    await db.flush()
    return order


async def convert_order_to_invoice(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    order_id: str,
) -> m.SalesInvoice:
    await lock_row(db, m.SalesOrder, order_id, tenant_id)
    order = await get_order(db, tenant_id, order_id)
    if order.status not in ORDER_INVOICEABLE:
        raise HTTPException(status_code=409, detail=f"Cannot invoice order in status {order.status}")
    items = await list_order_items(db, tenant_id, order.id)
    invoice = await create_sales_invoice(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        customer_id=order.customer_id,
        store_id=order.store_id,
        items=[
            {
                "product_id": i.product_id,
                "variant_id": i.variant_id,
                "quantity": money_json(i.quantity),
                "unit_id": i.unit_id,
                "unit_price": money_json(i.unit_price),
                "tax_rate": money_json(i.tax_rate),
                "discount": money_json(i.discount),
            }
            for i in items
        ],
        discount_amount=money_json(order.discount_amount or 0),
        notes=order.notes,
    )
    invoice.sales_order_id = order.id
    invoice.quotation_id = order.quotation_id
    if hasattr(invoice, "sales_channel"):
        invoice.sales_channel = getattr(order, "sales_channel", None) or invoice.sales_channel
    order.status = "invoiced"
    order.converted_invoice_id = invoice.id
    order.updated_at = datetime.utcnow()
    if order.quotation_id:
        quote = await get_quotation(db, tenant_id, order.quotation_id)
        quote.converted_invoice_id = invoice.id
        quote.status = "converted"
        quote.updated_at = datetime.utcnow()
    await db.flush()
    return invoice


async def convert_quotation_to_invoice(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    quotation_id: str,
) -> m.SalesInvoice:
    await lock_row(db, m.SalesQuotation, quotation_id, tenant_id)
    order = await convert_quotation_to_order(
        db, tenant_id=tenant_id, user_id=user_id, quotation_id=quotation_id
    )
    return await convert_order_to_invoice(db, tenant_id=tenant_id, user_id=user_id, order_id=order.id)


# --- Returns ---


async def get_return(db: AsyncSession, tenant_id: str, return_id: str) -> m.SalesReturn:
    row = (
        await db.execute(
            select(m.SalesReturn).where(m.SalesReturn.id == return_id, m.SalesReturn.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Sales return not found")
    return row


async def list_return_items(db: AsyncSession, tenant_id: str, return_id: str) -> list[m.SalesReturnItem]:
    return (
        await db.execute(
            select(m.SalesReturnItem).where(
                m.SalesReturnItem.tenant_id == tenant_id,
                m.SalesReturnItem.sales_return_id == return_id,
            )
        )
    ).scalars().all()


async def serialize_return(db: AsyncSession, ret: m.SalesReturn) -> dict:
    items = await list_return_items(db, ret.tenant_id, ret.id)
    till_sale = await db.get(m.Transaction, ret.transaction_id) if getattr(ret, "transaction_id", None) else None
    payload = {
        "id": ret.id,
        "return_number": ret.return_number,
        "credit_note_number": getattr(ret, "credit_note_number", None),
        "customer_id": ret.customer_id,
        "sales_invoice_id": ret.sales_invoice_id,
        # Set for a return taken at the till against a receipt (no invoice).
        "transaction_id": getattr(ret, "transaction_id", None),
        "till_receipt": till_sale.reference if till_sale else None,
        "status": ret.status,
        "reason": ret.reason,
        "restock": ret.restock,
        "subtotal": money_json(ret.subtotal),
        "tax_amount": money_json(ret.tax_amount),
        "total_amount": money_json(ret.total_amount),
        "settlement_method": getattr(ret, "settlement_method", None),
        "refund_payment_method": getattr(ret, "refund_payment_method", None),
        "refunded_amount": money_json(getattr(ret, "refunded_amount", None)),
        "notes": ret.notes,
        "posted_at": ret.posted_at,
        "created_at": ret.created_at,
        "can_cancel": ret.status == "draft",
        "items": [
            {
                "id": i.id,
                "product_id": i.product_id,
                "variant_id": i.variant_id,
                "quantity": money_json(i.quantity),
                "unit_price": money_json(i.unit_price),
                "tax_rate": money_json(i.tax_rate),
                "line_total": money_json(i.line_total),
                "line_tax": _doc_line_tax(i),
                "condition": i.condition,
            }
            for i in items
        ],
    }
    await enrich_document_items(db, ret.tenant_id, payload["items"])
    return payload


async def cancel_return(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    return_id: str,
    reason: str | None = None,
) -> m.SalesReturn:
    await lock_row(db, m.SalesReturn, return_id, tenant_id)
    reason_s = require_honest_narrative(reason, label="cancel reason")
    ret = await get_return(db, tenant_id, return_id)
    if ret.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft sales returns can be cancelled")
    ret.status = "cancelled"
    ret.notes = ((ret.notes or "") + f"\nCancel: {reason_s}").strip()
    db.add(
        m.AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            action="sales_return_cancelled",
            entity="sales_return",
            entity_id=ret.id,
            details={"return_number": ret.return_number, "reason": reason_s},
        )
    )
    return ret


async def create_return(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    sales_invoice_id: str,
    items: list[dict],
    reason: str,
    restock: bool = True,
    notes: str | None = None,
) -> m.SalesReturn:
    await lock_row(db, m.SalesInvoice, sales_invoice_id, tenant_id)
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="reason is required")
    if reason not in RETURN_REASONS:
        raise HTTPException(status_code=400, detail=f"reason must be one of {sorted(RETURN_REASONS)}")
    invoice = await get_invoice(db, tenant_id, sales_invoice_id)
    if invoice.status not in {"posted", "sent", "partial", "paid", "overdue"}:
        raise HTTPException(status_code=409, detail="Returns require a posted invoice")
    inv_items = {
        (i.product_id, i.variant_id): i for i in await list_invoice_items(db, tenant_id, invoice.id)
    }
    if not items:
        raise HTTPException(status_code=400, detail="Return requires line items")

    subtotal = 0.0
    tax_total = 0.0
    prepared: list[dict] = []
    for item in items:
        pid = item["product_id"]
        vid = item.get("variant_id")
        src = inv_items.get((pid, vid))
        if not src and vid is None:
            # Allow omitting variant_id when the invoice has a single matching product line
            matches = [v for (p, _), v in inv_items.items() if p == pid]
            if len(matches) == 1:
                src = matches[0]
                vid = src.variant_id
        if not src:
            raise HTTPException(status_code=400, detail=f"Product {pid} not on original invoice")
        qty = money_json(item["quantity"])
        if qty <= 0 or qty > money_json(src.quantity) + 1e-9:
            raise HTTPException(status_code=400, detail="Return quantity exceeds invoice quantity")
        unit = money_json(src.unit_price)
        rate = money_json(src.tax_rate or 0)
        line_net = money_json(round(qty * unit, 2))
        line_tax = money_json(round(line_net * (rate / 100.0), 2))
        line_total = money_json(round(line_net + line_tax, 2))
        subtotal += line_net
        tax_total += line_tax
        condition = (item.get("condition") or "").strip()
        if not condition:
            raise HTTPException(status_code=400, detail="items[].condition is required")
        if condition not in RETURN_CONDITIONS:
            raise HTTPException(
                status_code=400,
                detail=f"condition must be one of {sorted(RETURN_CONDITIONS)}",
            )
        prepared.append(
            {
                "product_id": pid,
                "variant_id": vid,
                "quantity": qty,
                "unit_price": unit,
                "tax_rate": rate,
                "line_total": line_total,
                "condition": condition,
            }
        )

    ret = m.SalesReturn(
        tenant_id=tenant_id,
        return_number=await next_sales_return_number(db, tenant_id),
        customer_id=invoice.customer_id,
        sales_invoice_id=invoice.id,
        status="draft",
        reason=reason,
        restock=restock,
        subtotal=money_json(round(subtotal, 2)),
        tax_amount=money_json(round(tax_total, 2)),
        total_amount=money_json(round(subtotal + tax_total, 2)),
        notes=optional_honest_narrative(notes, label="sales return notes"),
        created_by=user_id,
    )
    db.add(ret)
    await db.flush()
    for line in prepared:
        db.add(m.SalesReturnItem(tenant_id=tenant_id, sales_return_id=ret.id, **line))
    await db.flush()
    return ret


async def post_return(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    return_id: str,
    settlement_method: str | None = None,
    payment_method: str = "cash",
    liquid_account_id: str | None = None,
) -> m.SalesReturn:
    await lock_with_party(db, m.SalesReturn, return_id, tenant_id, "customer_id")
    ret = await get_return(db, tenant_id, return_id)
    await db.refresh(ret, with_for_update=True)  # serialise concurrent post/approve (no double booking)
    if ret.status != "draft":
        raise HTTPException(status_code=409, detail=f"Cannot post return in status {ret.status}")
    items = await list_return_items(db, tenant_id, ret.id)
    if not items:
        raise HTTPException(status_code=400, detail="Cannot post empty return")

    for item in items:
        if ret.restock and item.condition == "sellable":
            qty = money_json(item.quantity)
            await apply_stock_change(
                db,
                tenant_id=tenant_id,
                product_id=item.product_id,
                quantity_delta=qty,
                movement_type="stock_in",
                user_id=user_id,
                reference_type="sales_return",
                reference_id=ret.id,
                notes=f"Return {ret.return_number}",
                variant_id=item.variant_id,
            )
            if item.variant_id:
                variant = await get_variant(db, tenant_id, item.variant_id)
                variant.stock_qty = money_json(variant.stock_qty or 0) + qty
        else:
            db.add(
                m.AuditLog(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    action="return_discarded",
                    entity="sales_return_item",
                    entity_id=item.id,
                    details={
                        "product_id": item.product_id,
                        "variant_id": item.variant_id,
                        "quantity": money_json(item.quantity),
                    },
                )
            )

    return_total = money_json(round(money_json(ret.total_amount), 2))
    await lock_row(db, m.SalesInvoice, ret.sales_invoice_id, tenant_id)
    invoice = await get_invoice(db, tenant_id, ret.sales_invoice_id)
    open_ar = max(money_json(invoice.total_amount) - money_json(invoice.paid_amount or 0), 0.0)
    apply_to_invoice = min(return_total, open_ar)
    excess = money_json(round(return_total - apply_to_invoice, 2))

    method = (settlement_method or "").strip().lower() or None
    # Defense in depth: SalesReturnPost Literal rejects blank/unknown with 422.
    # Invalid values used to persist as garbage when excess was 0 (method or "adjust").
    if method is not None and method not in {"adjust", "refund"}:
        raise HTTPException(
            status_code=400,
            detail="settlement_method must be adjust or refund",
        )
    if excess > 1e-9:
        if method not in {"adjust", "refund"}:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "SETTLEMENT_REQUIRED",
                    "message": (
                        "Return exceeds open invoice balance; "
                        "provide settlement_method=adjust (customer credit) or refund"
                    ),
                    "open_invoice_balance": open_ar,
                    "return_total": return_total,
                    "excess": excess,
                },
            )
    else:
        method = method or "adjust"

    invoice.paid_amount = min(
        money_json(invoice.total_amount),
        money_json(invoice.paid_amount or 0) + apply_to_invoice,
    )
    from app.sales import apply_invoice_status

    if invoice.status != "draft":
        apply_invoice_status(invoice)
        invoice.updated_at = datetime.utcnow()

    customer = await get_customer(db, tenant_id, ret.customer_id)
    # Negative balance = customer store credit after return
    customer.balance = money_json(round(money_json(customer.balance or 0) - return_total, 2))

    ret.credit_note_number = await next_credit_note_number(db, tenant_id)
    ret.settlement_method = method
    ret.refunded_amount = 0
    ret.status = "posted"
    ret.posted_at = datetime.utcnow()

    from app.accounting import post_sales_return_journal, post_sales_return_refund_journal

    await post_sales_return_journal(db, tenant_id=tenant_id, user_id=user_id, sales_return=ret)

    if method == "refund" and excess > 1e-9:
        pay_method = (payment_method or "cash").strip().lower() or "cash"
        await post_sales_return_refund_journal(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            sales_return=ret,
            amount=excess,
            payment_method=pay_method,
            liquid_account_id=liquid_account_id,
        )
        ret.refund_payment_method = pay_method
        ret.refund_liquid_account_id = liquid_account_id
        ret.refunded_amount = excess
        # Cash paid out instead of leaving store credit for the excess
        customer.balance = money_json(round(money_json(customer.balance or 0) + excess, 2))

    from app.notifications import create_notification

    await create_notification(
        db,
        tenant_id=tenant_id,
        category="system",
        title="Sales return posted",
        message=(
            f"Return {ret.return_number} / {ret.credit_note_number} posted for "
            f"{return_total:,.2f} ({method}"
            + (f", refunded {excess:,.2f}" if method == "refund" and excess > 1e-9 else "")
            + ")."
        ),
        entity_type="sales_return",
        entity_id=ret.id,
    )
    db.add(
        m.AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            action="sales_return_posted",
            entity="sales_return",
            entity_id=ret.id,
            details={
                "return_number": ret.return_number,
                "credit_note_number": ret.credit_note_number,
                "total_amount": return_total,
                "settlement_method": method,
                "refunded_amount": money_json(ret.refunded_amount or 0),
                "applied_to_invoice": apply_to_invoice,
            },
        )
    )
    await db.flush()
    return ret
