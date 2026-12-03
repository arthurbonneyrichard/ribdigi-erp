"""Wholesale order documents: proforma invoice, pick list, delivery note, dispatch details.

These are printouts of an existing sales order (no new stock or ledger movement). The delivery
note number is the one already allocated when the order ships.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import document_print as dp
from app import sales as sales_svc
from app import sales_docs as sales_docs_svc
from app import tenants as tenants_svc
from app.db import get_db
from app.honesty import optional_honest_narrative
from app.rbac import assert_record_access
from app.schemas import DocumentPrintFormatValue, UuidIdValue
from app.security import require_permission

router = APIRouter(prefix="/sales/orders", tags=["sales"])
Read = Depends(require_permission("sales", "read"))
Write = Depends(require_permission("sales", "write"))
_VEHICLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 -]{1,29}$")


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


class DispatchBody(BaseModel):
    """Omit a key to leave it unchanged; null clears it."""

    model_config = ConfigDict(extra="forbid")
    driver_name: Annotated[str, Field(max_length=150)] | None = None
    vehicle_number: Annotated[str, Field(max_length=30)] | None = None
    dispatch_notes: Annotated[str, Field(max_length=500)] | None = None


class PodBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    received_by: Annotated[str, Field(min_length=1, max_length=150)]
    notes: Annotated[str, Field(max_length=500)] | None = None


async def _load(db: AsyncSession, claims: dict, order_id: str):
    order = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, order.created_by)
    data = await sales_docs_svc.serialize_order(db, order)
    customer = await sales_svc.get_customer(db, claims["tenant_id"], order.customer_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    store = await dp.store_name_by_id(db, tenant_id=claims["tenant_id"], store_id=getattr(order, "store_id", None))
    return order, data, customer, tenant, store


def _base(data, customer, tenant, store, *, heading: str, title: str, table: str) -> dict:
    currency = (getattr(tenant, "currency", None) if tenant else None) or "GHS"
    p = dp.letterhead_payload(
        tenant, company_name=getattr(tenant, "company_name", "") or "", store_name=store, currency=currency
    )
    name = (getattr(customer, "name", None) or data.get("customer_name") or "").strip()
    p.update(
        {
            "document_type": "sales_order",
            "title": title,
            "doc_heading": heading,
            "table": table,
            "party_label": "Customer",
            "party_name": name,
            "party_detail": (getattr(customer, "phone", None) or "") or None,
            "meta_right": [],
        }
    )
    return p


def _meta(p: dict, lines: list[str]) -> None:
    clean = [x for x in lines if x]
    p["meta_left"] = clean
    p["meta_html_lines"] = [html.escape(x) for x in clean]


def _qty_items(data: dict, note: str = "") -> list[dict]:
    return [
        {"name": i["name"], "quantity": i["quantity"], "notes": note}
        for i in dp.labeled_items(data.get("items"))
    ]


@router.get("/{order_id}/proforma")
async def proforma(
    order_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    """Priced quote-style invoice. Not a tax invoice; moves no stock and posts nothing."""
    order, data, customer, tenant, store = await _load(db, claims, order_id)
    if order.status in ("cancelled", "invoiced"):
        raise HTTPException(status_code=409, detail="A proforma is only for an order that is still open")
    currency = (getattr(tenant, "currency", None) if tenant else None) or "GHS"
    number = f"PF-{order.order_number}"
    p = _base(data, customer, tenant, store, heading="PROFORMA INVOICE", title=f"Proforma {number}", table="lines")
    _meta(p, [f"Proforma {number}", f"Order    {order.order_number}", "Not a tax invoice"])
    p["items"] = dp.labeled_items(data.get("items"))
    p["totals"] = dp._standard_totals(data, currency)
    p["notes"] = "Proforma only. Prices and availability are confirmed when the order is invoiced."
    return dp.print_response(p, tenant=tenant, fmt=format, filename=f"proforma_{order.order_number}.pdf")


@router.get("/{order_id}/pick-list")
async def pick_list(
    order_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    """What the warehouse must pick for a confirmed or processing order."""
    order, data, customer, tenant, store = await _load(db, claims, order_id)
    if order.status not in ("confirmed", "processing"):
        raise HTTPException(status_code=409, detail="Only a confirmed or processing order can be picked")
    p = _base(data, customer, tenant, store, heading="PICK LIST", title=f"Pick list {order.order_number}", table="request")
    _meta(p, [f"Order    {order.order_number}", f"Status   {order.status.upper()}"])
    p["items"] = _qty_items(data, "Picked ____")
    p["totals"] = []
    p["notes"] = "Picked by: __________   Checked by: __________"
    return dp.print_response(p, tenant=tenant, fmt=format, filename=f"pick_list_{order.order_number}.pdf")


@router.get("/{order_id}/delivery-note")
async def delivery_note(
    order_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    """Goods-out note with no prices, driver and vehicle, and a receiver signature line."""
    order, data, customer, tenant, store = await _load(db, claims, order_id)
    number = getattr(order, "delivery_note_number", None)
    if order.status not in ("shipped", "delivered") or not number:
        raise HTTPException(status_code=409, detail="A delivery note exists once the order has shipped")
    ship = str(data.get("delivery_address") or "").strip()
    p = _base(data, customer, tenant, store, heading="DELIVERY NOTE", title=f"Delivery note {number}", table="request")
    _meta(
        p,
        [
            f"Delivery note {number}",
            f"Order    {order.order_number}",
            f"Driver   {order.driver_name}" if order.driver_name else "",
            f"Vehicle  {order.vehicle_number}" if order.vehicle_number else "",
            f"Deliver to {ship}" if ship else "",
        ],
    )
    p["items"] = _qty_items(data)
    p["totals"] = []
    if getattr(order, "pod_recorded_at", None):
        day = order.pod_recorded_at.date().isoformat()
        sign = f"Received in good order by: {order.pod_received_by}   Date: {day}"
        if order.pod_notes:
            sign += "\n" + order.pod_notes
    else:
        sign = "Received in good order by: __________   Date: __________"
    p["notes"] = (f"{order.dispatch_notes}\n" if order.dispatch_notes else "") + sign
    return dp.print_response(p, tenant=tenant, fmt=format, filename=f"delivery_note_{number}.pdf")


@router.post("/{order_id}/proof-of-delivery")
async def record_pod(order_id: UuidIdValue, payload: PodBody, claims=Write, db: AsyncSession = Depends(get_db)):
    """Record who received a delivered order. Written once so it stays evidence."""
    order = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, order.created_by)
    if order.status != "delivered":
        raise HTTPException(status_code=409, detail="Proof of delivery is recorded once the order is delivered")
    if order.pod_recorded_at:
        raise HTTPException(status_code=409, detail="Proof of delivery is already recorded for this order")
    who = optional_honest_narrative(payload.received_by, label="receiver name", max_length=150)
    if not who:
        raise HTTPException(status_code=400, detail="Enter the name of the person who received the goods")
    order.pod_received_by = who
    order.pod_notes = optional_honest_narrative(payload.notes, label="delivery notes", max_length=500)
    order.pod_recorded_at = datetime.utcnow()
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="sales_order_pod_recorded",
        entity="sales_order",
        entity_id=order.id,
        details={"has_notes": bool(order.pod_notes)},
    )
    await db.commit()
    return _env(
        {"id": order.id, "received_by": order.pod_received_by, "notes": order.pod_notes,
         "recorded_at": order.pod_recorded_at.isoformat()},
        "Proof of delivery recorded",
    )


@router.patch("/{order_id}/dispatch")
async def set_dispatch(
    order_id: UuidIdValue, payload: DispatchBody, claims=Write, db: AsyncSession = Depends(get_db)
):
    order = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, order.created_by)
    if order.status not in ("confirmed", "processing", "shipped"):
        raise HTTPException(status_code=409, detail="Dispatch details can be set from confirmation until delivery")
    changes = payload.model_dump(exclude_unset=True)
    if "driver_name" in changes:
        order.driver_name = optional_honest_narrative(changes["driver_name"], label="driver name", max_length=150)
    if "vehicle_number" in changes:
        raw = (changes["vehicle_number"] or "").strip().upper()
        if raw and not _VEHICLE.match(raw):
            raise HTTPException(status_code=400, detail="Vehicle number must be letters, digits, spaces or hyphens")
        order.vehicle_number = raw or None
    if "dispatch_notes" in changes:
        order.dispatch_notes = optional_honest_narrative(
            changes["dispatch_notes"], label="dispatch notes", max_length=500
        )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="sales_order_dispatch_set",
        entity="sales_order",
        entity_id=order.id,
        details={k: bool(v) for k, v in changes.items()},
    )
    await db.commit()
    return _env(
        {
            "id": order.id,
            "driver_name": order.driver_name,
            "vehicle_number": order.vehicle_number,
            "dispatch_notes": order.dispatch_notes,
        },
        "Dispatch details saved",
    )
