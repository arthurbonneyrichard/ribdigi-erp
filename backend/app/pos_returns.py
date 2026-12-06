"""Till returns (BR-7.5 / BR-8): take items back against a till receipt and refund.

A till sale has no sales invoice, so it is returned here rather than through
``sales_docs.create_return``. The return is created and posted in one step:
stock goes back to the store's warehouse (unless the item is not fit to sell),
the sale is reversed in the books, and the refund is paid the chosen way. A cash
refund is also recorded as a drawer cash-out on the open shift, so the cash count
stays right. A customer on the receipt can take store credit instead.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.doc_numbers import next_credit_note_number, next_sales_return_number
from app.honesty import money_json, optional_honest_narrative
from app.locks import lock_row
from app.sales_docs import RETURN_REASONS

REFUND_METHODS = frozenset({"cash", "card", "mobile_money", "bank_transfer", "store_credit"})
# Methods that hand real money back. Only money that actually came in can leave this way.
MONEY_REFUNDS = frozenset({"cash", "card", "mobile_money", "bank_transfer"})
MONEY_TENDERS = MONEY_REFUNDS | {"wallet", "other"}


def _line_key(product_id: str | None, variant_id: str | None) -> tuple[str, str | None]:
    return (str(product_id or ""), variant_id or None)


async def get_till_sale(db: AsyncSession, tenant_id: str, sale_id: str) -> m.Transaction:
    sale = await db.get(m.Transaction, sale_id)
    if sale is None or sale.tenant_id != tenant_id or sale.tx_type != "pos_sale":
        raise HTTPException(status_code=404, detail="Till receipt not found")
    return sale


async def returned_qty_by_line(
    db: AsyncSession, tenant_id: str, sale_id: str, invoice_id: str | None = None
) -> dict[tuple[str, str | None], float]:
    belongs = m.SalesReturn.transaction_id == sale_id
    if invoice_id:
        belongs = or_(belongs, m.SalesReturn.sales_invoice_id == invoice_id)
    rows = (
        await db.execute(
            select(m.SalesReturnItem.product_id, m.SalesReturnItem.variant_id, m.SalesReturnItem.quantity)
            .join(m.SalesReturn, m.SalesReturn.id == m.SalesReturnItem.sales_return_id)
            .where(
                m.SalesReturn.tenant_id == tenant_id,
                belongs,
                m.SalesReturn.status != "cancelled",
            )
        )
    ).all()
    out: dict[tuple[str, str | None], float] = {}
    for pid, vid, qty in rows:
        key = _line_key(pid, vid)
        out[key] = money_json(round(out.get(key, 0.0) + money_json(qty or 0), 3))
    return out


async def _receipt_invoice(db: AsyncSession, tenant_id: str, sale: m.Transaction) -> m.SalesInvoice | None:
    """The receivable a credit sale opened, locked while this return changes it."""
    invoice_id = (sale.payload or {}).get("sales_invoice_id")
    return await lock_row(db, m.SalesInvoice, invoice_id, tenant_id)


async def _money_available(
    db: AsyncSession, tenant_id: str, sale: m.Transaction, invoice: m.SalesInvoice | None
) -> float:
    """Money received for this receipt that has not already been paid back out."""
    payload = sale.payload or {}
    tenders = payload.get("payments") or []
    if tenders:
        received = sum(
            money_json(t.get("amount") or 0)
            for t in tenders
            if str(t.get("payment_method") or "") in MONEY_TENDERS
        )
    else:
        method = str(payload.get("payment_method") or "cash")
        received = money_json(sale.total or 0) if method in MONEY_TENDERS else 0.0
    if invoice is not None:
        # What the customer has since paid against the receivable.
        later = sum(
            money_json(amount or 0)
            for amount in (
                await db.execute(
                    select(m.CustomerPayment.amount).where(
                        m.CustomerPayment.tenant_id == tenant_id,
                        m.CustomerPayment.sales_invoice_id == invoice.id,
                    )
                )
            ).scalars()
        )
        received += min(later, money_json(invoice.paid_amount or 0))
    prior = (
        await db.execute(
            select(m.SalesReturn.refunded_amount, m.SalesReturn.refund_payment_method).where(
                m.SalesReturn.tenant_id == tenant_id,
                m.SalesReturn.transaction_id == sale.id,
                m.SalesReturn.status != "cancelled",
            )
        )
    ).all()
    refunded = sum(money_json(a or 0) for a, method in prior if method in MONEY_REFUNDS)
    return money_json(round(max(received - refunded, 0.0), 2))


def _gift_card_of(sale: m.Transaction) -> str | None:
    tenders = (sale.payload or {}).get("payments") or []
    return next((t.get("reference") for t in tenders if t.get("payment_method") == "gift_card"), None)


def _sale_payment_method(sale: m.Transaction) -> str:
    payload = sale.payload or {}
    payments = payload.get("payments") or []
    if len(payments) == 1:
        return str(payments[0].get("payment_method") or "cash")
    return str(payload.get("payment_method") or "cash")


async def returnable_lines(db: AsyncSession, tenant_id: str, sale: m.Transaction) -> list[dict]:
    """Receipt lines with what can still be returned and the refund per unit.

    The refund per unit is what the customer actually paid for it: the line total
    after line discount, scaled by any cart discount on the receipt.
    """
    payload = sale.payload or {}
    items = payload.get("items") or []
    gross = sum(money_json(i.get("line_total") or 0) for i in items)
    factor = money_json(sale.total or 0) / gross if gross > 0 else 1.0
    already = await returned_qty_by_line(db, tenant_id, sale.id, payload.get("sales_invoice_id"))
    lines = []
    for item in items:
        qty = money_json(item.get("quantity") or 0)
        if qty <= 0:
            continue
        key = _line_key(item.get("product_id"), item.get("variant_id"))
        returned = already.get(key, 0.0)
        line_total = money_json(item.get("line_total") or 0) * factor
        line_sub = money_json(item.get("line_subtotal") or 0) * factor
        lines.append(
            {
                "product_id": key[0],
                "variant_id": key[1],
                "unit_id": item.get("unit_id"),
                "name": item.get("name"),
                "sku": item.get("sku"),
                "quantity": qty,
                "returned_quantity": returned,
                "returnable_quantity": money_json(round(max(qty - returned, 0.0), 3)),
                "unit_refund": money_json(round(line_total / qty, 2)),
                "unit_net": line_sub / qty,
                "tax_rate": money_json(item.get("tax_rate") or 0),
            }
        )
    # Serial-tracked lines: the serials this receipt sold that are still out with the customer.
    sold = (
        await db.execute(
            select(m.ProductSerial.product_id, m.ProductSerial.serial).where(
                m.ProductSerial.tenant_id == tenant_id,
                m.ProductSerial.sold_ref == (sale.reference or ""),
                m.ProductSerial.status == "sold",
            )
        )
    ).all()
    by_product: dict[str, list[str]] = {}
    for product_id, serial in sold:
        by_product.setdefault(product_id, []).append(serial)
    for line in lines:
        serials = by_product.get(line["product_id"])
        line["tracks_serials"] = bool(serials)
        line["serials"] = sorted(serials or [])
    return lines


async def serialize_till_receipt(db: AsyncSession, tenant_id: str, sale: m.Transaction) -> dict:
    payload = sale.payload or {}
    customer_name = payload.get("customer_name")
    if sale.party_id and not customer_name:
        party = await db.get(m.Party, sale.party_id)
        customer_name = party.name if party else None
    lines = await returnable_lines(db, tenant_id, sale)
    return {
        "id": sale.id,
        "reference": sale.reference,
        "created_at": sale.created_at,
        "total": money_json(sale.total or 0),
        "payment_method": _sale_payment_method(sale),
        "customer_id": sale.party_id,
        "customer_name": customer_name or "Walk-in",
        "lines": lines,
        "fully_returned": all(line["returnable_quantity"] <= 0 for line in lines),
    }


async def find_till_receipts(
    db: AsyncSession, tenant_id: str, *, q: str | None = None, limit: int = 20
) -> list[m.Transaction]:
    stmt = (
        select(m.Transaction)
        .where(m.Transaction.tenant_id == tenant_id, m.Transaction.tx_type == "pos_sale")
        .order_by(m.Transaction.created_at.desc())
        .limit(limit)
    )
    text = (q or "").strip()
    if text:
        stmt = stmt.where(m.Transaction.reference.ilike(f"%{text}%"))
    return list((await db.execute(stmt)).scalars().all())


async def prepare_return(db: AsyncSession, tenant_id: str, sale_id: str, items: list[dict]):
    """The receipt, the lines being returned with their refund, and the totals. Writes nothing."""
    sale = await get_till_sale(db, tenant_id, sale_id)
    if not items:
        raise HTTPException(status_code=400, detail="Choose at least one item to return")

    by_key = {_line_key(line["product_id"], line["variant_id"]): line for line in await returnable_lines(db, tenant_id, sale)}
    prepared: list[dict] = []
    subtotal = 0.0
    total = 0.0
    for item in items:
        key = _line_key(item.get("product_id"), item.get("variant_id"))
        line = by_key.get(key)
        if line is None and key[1] is None:
            matches = [v for (pid, _), v in by_key.items() if pid == key[0]]
            line = matches[0] if len(matches) == 1 else None
        if line is None:
            raise HTTPException(status_code=400, detail="That item is not on this receipt")
        qty = money_json(item.get("quantity") or 0)
        if qty <= 0 or qty > line["returnable_quantity"] + 1e-9:
            raise HTTPException(
                status_code=400,
                detail=f"You can return at most {line['returnable_quantity']:g} of {line.get('name') or 'this item'}",
            )
        sellable = bool(item.get("restock", True))
        line_total = money_json(round(line["unit_refund"] * qty, 2))
        line_net = money_json(round(line["unit_net"] * qty, 2))
        subtotal += line_net
        total += line_total
        prepared.append(
            {
                "product_id": line["product_id"],
                "variant_id": line["variant_id"],
                "unit_id": line["unit_id"],
                "quantity": qty,
                "unit_price": line["unit_refund"],
                "tax_rate": line["tax_rate"],
                "line_total": line_total,
                "condition": "sellable" if sellable else "discard",
                "serials": list(item.get("serials") or []),
            }
        )
    subtotal = money_json(round(subtotal, 2))
    total = money_json(round(total, 2))
    # Rounding the refund per unit must not add up to more than the receipt was for.
    earlier = (
        await db.execute(
            select(m.SalesReturn.total_amount).where(
                m.SalesReturn.tenant_id == tenant_id,
                m.SalesReturn.transaction_id == sale.id,
                m.SalesReturn.status != "cancelled",
            )
        )
    ).scalars()
    left = money_json(round(max(money_json(sale.total or 0) - sum(money_json(v or 0) for v in earlier), 0.0), 2))
    if total > left:
        total = left
        subtotal = min(subtotal, total)

    return sale, prepared, subtotal, total


async def create_till_return(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    sale_id: str,
    items: list[dict],
    reason: str,
    refund_method: str | None = None,
    notes: str | None = None,
) -> m.SalesReturn:
    from app import pos as pos_svc
    from app import stores as stores_svc
    from app.accounting import post_sales_return_journal, post_sales_return_refund_journal
    from app.inventory import apply_line_items_stock

    if reason not in RETURN_REASONS:
        raise HTTPException(status_code=400, detail=f"reason must be one of {sorted(RETURN_REASONS)}")
    # One return at a time per receipt: quantities and money are re-read after this lock.
    await lock_row(db, m.Transaction, sale_id, tenant_id)
    sale, prepared, subtotal, total = await prepare_return(db, tenant_id, sale_id, items)

    requested = (refund_method or "").strip().lower() or None
    if requested == "store_credit" and not sale.party_id:
        raise HTTPException(status_code=400, detail="Store credit needs a customer on the receipt")

    if sale.party_id:
        await lock_row(db, m.Party, sale.party_id, tenant_id)
    invoice = await _receipt_invoice(db, tenant_id, sale)
    # A return first cancels what is still owed on the receipt; only the rest is paid back.
    owed = 0.0
    if invoice is not None and invoice.status not in {"cancelled", "draft"}:
        owed = money_json(
            round(max(money_json(invoice.total_amount) - money_json(invoice.paid_amount or 0), 0.0), 2)
        )
    applied = money_json(round(min(total, owed), 2))
    payback = money_json(round(total - applied, 2))
    available = await _money_available(db, tenant_id, sale, invoice)

    method = requested or _sale_payment_method(sale)
    if method == "wallet":
        method = "mobile_money"
    if method not in REFUND_METHODS:
        method = "store_credit" if sale.party_id else "cash"
    gift_card_code = None
    to_card = 0.0
    if payback <= 0:
        method = "store_credit"
    elif method in MONEY_REFUNDS and payback > available + 0.009 and not sale.party_id and _gift_card_of(sale):
        # A walk-in who paid partly by gift card: money back up to what came in, the rest onto the card.
        gift_card_code = _gift_card_of(sale)
        to_card = money_json(round(payback - available, 2))
        if available <= 0.009:
            method, to_card = "gift_card", payback
    elif method in MONEY_REFUNDS and payback > available + 0.009:
        if requested:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Only {available:.2f} of this receipt was paid in money. "
                    "Refund the rest as store credit."
                    if sale.party_id
                    else f"Only {available:.2f} of this receipt was paid in money."
                ),
            )
        if not sale.party_id:
            raise HTTPException(
                status_code=409, detail=f"Only {available:.2f} of this receipt was paid in money."
            )
        method = "store_credit"
    if method == "gift_card" and not to_card:
        to_card = payback
    money_out = money_json(round(payback - to_card, 2))

    session = None
    if money_out > 0 and method == "cash":
        session = (
            await db.execute(
                select(m.PosSession).where(
                    m.PosSession.tenant_id == tenant_id,
                    m.PosSession.user_id == user_id,
                    m.PosSession.status == "open",
                )
            )
        ).scalars().first()
        if session is None:
            raise HTTPException(status_code=409, detail="Open your till shift before giving a cash refund")

    origin = await db.get(m.PosSession, sale.session_id) if sale.session_id else None
    store_id = (session.store_id if session else None) or (origin.store_id if origin else None)

    ret = m.SalesReturn(
        tenant_id=tenant_id,
        return_number=await next_sales_return_number(db, tenant_id),
        customer_id=sale.party_id,
        sales_invoice_id=invoice.id if invoice is not None else None,
        transaction_id=sale.id,
        session_id=session.id if session else None,
        store_id=store_id,
        status="posted",
        reason=reason,
        restock=any(p["condition"] == "sellable" for p in prepared),
        subtotal=subtotal,
        tax_amount=money_json(round(total - subtotal, 2)),
        total_amount=total,
        notes=optional_honest_narrative(notes, label="sales return notes"),
        created_by=user_id,
        posted_at=datetime.utcnow(),
    )
    from app import pos_extras as pos_extras_svc

    for p in prepared:
        product = await db.get(m.Product, p["product_id"])
        if product is not None and getattr(product, "tracks_serials", False):
            await pos_extras_svc.return_serials(
                db,
                tenant_id=tenant_id,
                product=product,
                serials=p["serials"],
                quantity=p["quantity"],
                sale_ref=sale.reference or "",
                return_ref=ret.return_number,
                back_in_stock=p["condition"] == "sellable",
            )
    ret.credit_note_number = await next_credit_note_number(db, tenant_id)
    db.add(ret)
    await db.flush()
    for line in prepared:
        db.add(
            m.SalesReturnItem(
                tenant_id=tenant_id,
                sales_return_id=ret.id,
                **{k: v for k, v in line.items() if k not in {"unit_id", "serials"}},
            )
        )
    await db.flush()

    restock_items = [
        {k: line[k] for k in ("product_id", "variant_id", "unit_id", "quantity")}
        for line in prepared
        if line["condition"] == "sellable"
    ]
    if restock_items:
        warehouse_id = None
        receipt_store_id = origin.store_id if origin else None
        if receipt_store_id:
            warehouse_id = (await stores_svc.warehouse_for_store(db, tenant_id, receipt_store_id)).id
        await apply_line_items_stock(
            db,
            tenant_id=tenant_id,
            items=restock_items,
            movement_type="stock_in",
            user_id=user_id,
            reference_type="sales_return",
            reference_id=ret.id,
            outbound=False,
            warehouse_id=warehouse_id,
        )
    for line in prepared:
        if line["condition"] != "sellable":
            db.add(
                m.AuditLog(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    action="return_discarded",
                    entity="sales_return",
                    entity_id=ret.id,
                    details={"product_id": line["product_id"], "quantity": line["quantity"]},
                )
            )

    # Reverse the sale (revenue, tax, cost of goods for restocked items) against AR,
    # then pay that credit out, or leave it as the customer's store credit.
    await post_sales_return_journal(db, tenant_id=tenant_id, user_id=user_id, sales_return=ret)
    if applied > 0:
        from app.sales import apply_invoice_status

        invoice.paid_amount = money_json(round(money_json(invoice.paid_amount or 0) + applied, 2))
        apply_invoice_status(invoice)
        invoice.updated_at = datetime.utcnow()
    # The customer balance falls by whatever is not handed back: debt cleared or credit kept.
    kept = total if method == "store_credit" else applied
    if sale.party_id and kept > 0:
        party = await db.get(m.Party, sale.party_id)
        if party is not None:
            party.balance = money_json(round(money_json(party.balance or 0) - kept, 2))
    if method == "store_credit":
        ret.settlement_method = "adjust"
        ret.refunded_amount = 0
    else:
        if to_card > 0:
            from app.loyalty_gift import get_gift_card

            card = await get_gift_card(db, tenant_id=tenant_id, code=str(gift_card_code))
            await lock_row(db, m.GiftCard, card.id, tenant_id)
            card.balance = money_json(round(money_json(card.balance or 0) + to_card, 2))
            card.status = "active"
        for part, paid_by in ((money_out, method), (to_card, "gift_card")):
            if part > 0:
                await post_sales_return_refund_journal(
                    db,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    sales_return=ret,
                    amount=part,
                    payment_method=paid_by,
                )
        ret.settlement_method = "refund"
        ret.refund_payment_method = method
        ret.refunded_amount = payback
        if session is not None:
            await pos_svc.record_cash_movement(
                db,
                session=session,
                user_id=user_id,
                movement_type="cash_out",
                amount=money_out,
                reason=f"Refund {ret.return_number} for {sale.reference}",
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
                "till_receipt": sale.reference,
                "total_amount": total,
                "refund_method": method,
            },
        )
    )
    await db.flush()
    # Not stored: tells the till how much of the refund is not money to hand over.
    ret.gift_card_restored = to_card
    return ret
