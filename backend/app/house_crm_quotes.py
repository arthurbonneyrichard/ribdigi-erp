"""Quotations for CRM contacts, using the ERP's own quotation engine in Ribdigi House's workspace.

Nothing here prices, taxes or books anything itself: ``sales_docs`` makes the quotation, the print
engine draws it, and an accepted one becomes an ERP sales order.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_contacts as contacts
from app import house_crm_inbox as inbox
from app import models as m
from app import sales as sales_svc
from app import sales_docs
from app.catalog import SERVICE_CATEGORY, SERVICE_SKU_PREFIX, allocate_sku
from app.document_print import build_sales_quotation_print, to_document_a4_pdf
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative
from app.house_crm_access import can
from app.house_crm_contacts import iso, utcnow
from app.tenants import get_tenant


async def house_currency(db: AsyncSession, tenant_id: str) -> str:
    """The currency quotations are printed in."""
    return (await get_tenant(db, tenant_id)).currency or "GHS"


async def items(db: AsyncSession, tenant_id: str) -> list[dict]:
    """What can be quoted: Ribdigi House's own active products and services."""
    rows = (
        await db.execute(
            select(m.Product).where(m.Product.tenant_id == tenant_id, m.Product.is_active.is_(True)).order_by(m.Product.name).limit(500)
        )
    ).scalars()
    currency = await house_currency(db, tenant_id)
    return [{"id": p.id, "name": p.name, "sku": p.sku, "currency": currency, "price": money_json(p.selling_price), "category": p.category, "description": p.description} for p in rows]


async def add_item(db: AsyncSession, claims: dict, *, name: str, price: float, description: str | None) -> dict:
    tenant_id = claims["tenant_id"]
    name = require_honest_narrative(name, label="name", max_length=200)
    if await db.scalar(select(m.Product.id).where(m.Product.tenant_id == tenant_id, func.lower(m.Product.name) == name.lower())):
        raise HTTPException(status_code=409, detail="There is already an item with that name")
    row = m.Product(
        id=str(uuid.uuid4()), tenant_id=tenant_id, name=name, sku=await allocate_sku(db, tenant_id, prefix=SERVICE_SKU_PREFIX),
        category=SERVICE_CATEGORY, selling_price=money_json(round(price, 2)), cost_price=0, stock_qty=0,
        description=optional_honest_narrative(description, label="description", max_length=500),
    )
    db.add(row)
    await db.flush()
    await contacts.audit(db, claims, "quote_item_created", "product", row.id, {"name": name, "price": price})
    return {"id": row.id, "name": row.name, "sku": row.sku, "price": money_json(row.selling_price), "category": row.category, "description": row.description}


async def _customer_for(db: AsyncSession, contact: m.HcContact) -> m.Party:
    """The ERP customer behind a contact, made the first time a quotation is needed."""
    if contact.linked_party_id:
        party = await db.get(m.Party, contact.linked_party_id)
        if party is not None and party.tenant_id == contact.tenant_id and party.kind == "customer":
            return party
    party = m.Party(
        id=str(uuid.uuid4()), tenant_id=contact.tenant_id, kind="customer", name=(contact.business_name or contact.name)[:180],
        phone=contact.phone, email=contact.email, address=contact.address,
    )
    db.add(party)
    await db.flush()
    contact.linked_party_id = party.id
    return party


def _mine(claims: dict) -> list:
    where = [m.HcQuote.tenant_id == claims["tenant_id"]]
    if not can(claims, "view_all"):
        where.append(m.HcQuote.created_by == claims["sub"])
    return where


async def _get(db: AsyncSession, claims: dict, quote_id: str) -> tuple[m.HcQuote, m.SalesQuotation, m.HcContact]:
    link = (await db.execute(select(m.HcQuote).where(m.HcQuote.id == quote_id, *_mine(claims)))).scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Quotation not found")
    quote = await sales_docs.get_quotation(db, claims["tenant_id"], link.quotation_id)
    return link, quote, await contacts.get(db, claims["tenant_id"], link.contact_id)


def _status(quote: m.SalesQuotation) -> str:
    if quote.status in {"draft", "sent"} and quote.valid_until and quote.valid_until < datetime.utcnow():
        return "expired"
    return quote.status


def _row(link: m.HcQuote, quote: m.SalesQuotation, contact: m.HcContact, names: dict, read: str | None, currency: str) -> dict:
    return {
        "currency": currency,
        "id": link.id,
        "quotation_id": quote.id,
        "number": quote.quotation_number,
        "contact_id": contact.id,
        "customer": contact.business_name or contact.name,
        "status": _status(quote),
        "total": money_json(quote.total_amount),
        "valid_until": iso(quote.valid_until),
        "created_by": names.get(link.created_by),
        "created_at": iso(link.created_at),
        "sent_at": iso(link.sent_at),
        # What WhatsApp itself reports about the message that carried it.
        "delivery": read,
        "order_id": quote.converted_order_id,
        "rejection_reason": quote.rejection_reason,
    }


async def search(db: AsyncSession, claims: dict, *, contact_id: str | None, status: str | None, limit: int, offset: int) -> dict:
    where = _mine(claims)
    if contact_id:
        where.append(m.HcQuote.contact_id == contact_id)
    if status == "expired":
        where += [m.SalesQuotation.status.in_(("draft", "sent", "expired")), (m.SalesQuotation.status == "expired") | (m.SalesQuotation.valid_until < datetime.utcnow())]
    elif status == "accepted":
        where.append(m.SalesQuotation.status.in_(("accepted", "converted")))
    elif status in {"draft", "sent"}:
        where += [m.SalesQuotation.status == status, (m.SalesQuotation.valid_until.is_(None)) | (m.SalesQuotation.valid_until >= datetime.utcnow())]
    elif status:
        where.append(m.SalesQuotation.status == status)
    base = (
        select(m.HcQuote, m.SalesQuotation, m.HcContact, m.HcMessage.status)
        .join(m.SalesQuotation, m.SalesQuotation.id == m.HcQuote.quotation_id)
        .join(m.HcContact, m.HcContact.id == m.HcQuote.contact_id)
        .outerjoin(m.HcMessage, m.HcMessage.id == m.HcQuote.sent_message_id)
        .where(*where)
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery()))
    rows = (await db.execute(base.order_by(m.HcQuote.created_at.desc()).limit(limit).offset(offset))).all()
    names = await contacts.staff_names(db, claims["tenant_id"], [link.created_by for link, *_ in rows])
    currency = await house_currency(db, claims["tenant_id"])
    return {"total": int(total or 0), "items": [_row(link, quote, contact, names, read, currency) for link, quote, contact, read in rows]}


async def detail(db: AsyncSession, claims: dict, quote_id: str) -> dict:
    link, quote, contact = await _get(db, claims, quote_id)
    data = await sales_docs.serialize_quotation(db, quote)
    names = await contacts.staff_names(db, claims["tenant_id"], [link.created_by])
    read = (await db.get(m.HcMessage, link.sent_message_id)).status if link.sent_message_id else None
    products = dict(
        (await db.execute(select(m.Product.id, m.Product.name).where(m.Product.id.in_([i["product_id"] for i in data.get("items", [])] or [""])))).all()
    )
    return {
        **_row(link, quote, contact, names, read, await house_currency(db, claims["tenant_id"])),
        "subtotal": data["subtotal"],
        "tax_amount": data["tax_amount"],
        "discount_amount": data["discount_amount"],
        "notes": quote.notes,
        "payment_terms": link.payment_terms,
        "lines": [
            {"product": products.get(i["product_id"]), "quantity": i["quantity"], "unit_price": i["unit_price"], "tax_rate": i.get("tax_rate"), "discount": i.get("discount"), "total": i.get("line_total")}
            for i in data.get("items", [])
        ],
    }


async def create(
    db: AsyncSession,
    claims: dict,
    *,
    contact_id: str,
    conversation_id: str | None,
    lines: list[dict],
    discount_amount: float,
    valid_days: int,
    payment_terms: str | None,
    notes: str | None,
) -> dict:
    tenant_id = claims["tenant_id"]
    contact = await contacts.get(db, tenant_id, contact_id)
    if conversation_id:
        conversation = await inbox.require_conversation(db, claims, conversation_id)
        if conversation.contact_id != contact.id:
            raise HTTPException(status_code=422, detail="That conversation is with somebody else")
    customer = await _customer_for(db, contact)
    terms = optional_honest_narrative(payment_terms, label="payment terms", max_length=300)
    # Payment terms go on the printed quotation with the notes.
    printed = "\n".join(part for part in (notes, f"Payment terms: {terms}" if terms else None) if part) or None
    quote = await sales_docs.create_quotation(
        db, tenant_id=tenant_id, user_id=claims["sub"], customer_id=customer.id, items=lines,
        discount_amount=discount_amount, notes=printed, valid_days=valid_days,
    )
    link = m.HcQuote(
        id=str(uuid.uuid4()), tenant_id=tenant_id, contact_id=contact.id, quotation_id=quote.id,
        conversation_id=conversation_id, payment_terms=terms, created_by=claims["sub"], created_at=utcnow(),
    )
    db.add(link)
    await db.flush()
    await contacts.audit(db, claims, "quotation_created", "hc_quote", link.id, {"number": quote.quotation_number, "total": money_json(quote.total_amount)})
    return await detail(db, claims, link.id)


async def pdf(db: AsyncSession, claims: dict, quote_id: str) -> tuple[bytes, str]:
    _link, quote, _contact = await _get(db, claims, quote_id)
    data = await sales_docs.serialize_quotation(db, quote)
    customer = await sales_svc.get_customer(db, claims["tenant_id"], quote.customer_id)
    tenant = await get_tenant(db, claims["tenant_id"])
    payload = build_sales_quotation_print(data, tenant=tenant, customer=customer, store_name="")
    return to_document_a4_pdf(payload), f"{quote.quotation_number}.pdf"


async def send(db: AsyncSession, claims: dict, quote_id: str, *, client_ref: str, template_name: str | None, template_language: str | None, template_params: list[str]) -> dict:
    """The PDF on WhatsApp: as a file inside the 24-hour window, else with an approved template."""
    link, quote, contact = await _get(db, claims, quote_id)
    if _status(quote) not in {"draft", "sent"}:
        raise HTTPException(status_code=409, detail=f"A quotation that is {_status(quote)} cannot be sent")
    # A chat made here is only kept if the message is accepted for sending.
    conversation = await inbox.thread_for(db, claims["tenant_id"], contact, status="pending", department="sales")
    try:
        conversation = await inbox.require_conversation(db, claims, conversation.id, lock=True)
    except HTTPException as exc:
        raise HTTPException(status_code=409, detail="This customer's chat is with another team. Ask a manager to send it or to assign you.") from exc
    data, name = await pdf(db, claims, quote_id)
    template = (template_name, template_language or "en", template_params) if template_name else None
    caption = None if template else f"Quotation {quote.quotation_number}"
    message, _ = await inbox.deliver(
        db, conversation, contact, client_ref=client_ref, sent_by=claims["sub"], by_person=True,
        text=caption, template=template, media=(data, "application/pdf", name),
    )
    link, quote, contact = await _get(db, claims, quote_id)
    if message.status != "failed":
        link.sent_message_id, link.sent_at, link.conversation_id = message.id, utcnow(), conversation.id
        if quote.status == "draft":
            quote.status, quote.updated_at = "sent", utcnow()
        await contacts.audit(db, claims, "quotation_sent", "hc_quote", link.id, {"number": quote.quotation_number})
    return {"sent": message.status != "failed", "error": message.error, "conversation_id": conversation.id}


async def decide(db: AsyncSession, claims: dict, quote_id: str, *, accept: bool, reason: str | None) -> dict:
    link, quote, _contact = await _get(db, claims, quote_id)
    if accept:
        await sales_docs.accept_quotation(db, claims["tenant_id"], quote.id)
        link.accepted_at = utcnow()
    else:
        await sales_docs.reject_quotation(db, claims["tenant_id"], quote.id, reason=reason)
    await contacts.audit(db, claims, "quotation_accepted" if accept else "quotation_rejected", "hc_quote", link.id, {"number": quote.quotation_number})
    return await detail(db, claims, link.id)


async def to_order(db: AsyncSession, claims: dict, quote_id: str) -> dict:
    link, quote, _contact = await _get(db, claims, quote_id)
    if quote.status != "accepted":
        raise HTTPException(status_code=409, detail="Only an accepted quotation becomes a sales order")
    order = await sales_docs.convert_quotation_to_order(db, tenant_id=claims["tenant_id"], user_id=claims["sub"], quotation_id=quote.id)
    await contacts.audit(db, claims, "quotation_converted", "hc_quote", link.id, {"order": order.order_number})
    return {"order_id": order.id, "order_number": order.order_number}
