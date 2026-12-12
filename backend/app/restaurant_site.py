"""Restaurant public website: menu, online food orders (pickup or delivery) and table bookings.

One page per restaurant (/book/<slug> and /order/<slug>). Ordering follows the
restaurant's "online orders" switch; booking follows its saved booking link.
Orders land on restaurant_orders and bookings on restaurant_bookings, so the
restaurant sees them on its Orders board and booking desk. Nothing is charged
here: the guest pays when they collect, on delivery, or at the table.
"""

from __future__ import annotations

import base64
import hashlib
import hmac

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import restaurant as rs
from app import restaurant_site_pay as site_pay
from app import site_favicon as _site_favicon
from app.barcodes import render_qr_png
from app.config import settings
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative

MAX_LINES = 30
SITE_PAY_METHODS = {"cash", "mobile_money", "card", "online"}
DELIVERY_WORDS = {
    "assigned": "A rider has been assigned",
    "out": "On the way to you",
    "delivered": "Delivered",
}

TRACK_WORDS = {
    "open": "Received",
    "sent": "In the kitchen",
    "preparing": "Cooking",
    "ready": "Ready",
    "completed": "Done",
    "refunded": "Refunded",
    "cancelled": "Cancelled",
    "voided": "Cancelled",
}


async def _booking_link(db: AsyncSession, tenant_id: str) -> m.RestaurantBookingLink | None:
    return (
        await db.execute(select(m.RestaurantBookingLink).where(m.RestaurantBookingLink.tenant_id == tenant_id))
    ).scalar_one_or_none()


async def _site_tenant(db: AsyncSession, slug: str, *, selling: bool = True) -> tuple[m.Tenant, bool, bool]:
    tenant = await rs._restaurant_tenant(db, slug=slug)
    from app import entitlements

    # An order already placed can still be followed and rated after the package changes.
    if selling and not await entitlements.allowed_for(db, tenant, "restaurant_website"):
        raise HTTPException(status_code=404, detail="This restaurant is not taking orders or bookings online")
    booking_open = await _booking_link(db, tenant.id) is not None
    ordering_open = rs._online_orders_open(tenant)
    if not booking_open and not ordering_open:
        raise HTTPException(status_code=404, detail="This restaurant is not taking orders or bookings online")
    return tenant, booking_open, ordering_open


async def _active_stores(db: AsyncSession, tenant_id: str) -> list[m.Store]:
    return list(
        (
            await db.execute(
                select(m.Store)
                .where(m.Store.tenant_id == tenant_id, m.Store.is_active.is_(True))
                .order_by(m.Store.name.asc())
            )
        ).scalars()
    )


async def _menu(db: AsyncSession, tenant: m.Tenant) -> list[dict]:
    rows = await rs.list_public_menu(db, tenant.id)
    if not rows:
        return []
    products = {
        p.id: p
        for p in (
            await db.execute(
                select(m.Product).where(m.Product.tenant_id == tenant.id, m.Product.id.in_([r["id"] for r in rows]))
            )
        ).scalars()
    }
    out = []
    for row in rows:
        product = products.get(row["id"])
        station = (getattr(product, "prep_station", None) or "").strip().lower()
        out.append({
            **row,
            "category": (getattr(product, "category", None) or ("Drinks" if station == "bar" else "Food")).strip(),
            "description": (getattr(product, "description", None) or "").strip() or None,
            "has_image": bool(getattr(product, "image_url", None)),
            "kind": "drink" if station == "bar" else "food",
        })
    return out


async def _design(db: AsyncSession, tenant: m.Tenant) -> dict:
    from app import logo_media as logo_media_svc
    from app import restaurant_menu as menu_svc

    row = await menu_svc._settings_row(db, tenant.id)
    key = (row.site_image_url or row.banner_url) if row is not None else None
    return {
        "design": menu_svc.site_design_of(row),
        "favicon_version": _site_favicon.version_of(tenant),
        "banner_version": logo_media_svc.logo_version(tenant.id, key) if key else None,
    }


async def site_banner_key(db: AsyncSession, slug: str) -> tuple[m.Tenant, str]:
    from app import restaurant_menu as menu_svc

    tenant, _booking, _ordering = await _site_tenant(db, slug)
    row = await menu_svc._settings_row(db, tenant.id)
    key = (row.site_image_url or row.banner_url) if row is not None else None
    if not key:
        raise HTTPException(status_code=404, detail="No display image uploaded")
    return tenant, key


async def _branch_choices(db: AsyncSession, tenant_id: str) -> list[dict]:
    """Only a company with more than one branch asks the guest which one."""
    stores = await _active_stores(db, tenant_id)
    return [{"id": row.id, "name": row.name} for row in stores] if len(stores) > 1 else []


async def site_page(db: AsyncSession, slug: str) -> dict:
    tenant, booking_open, ordering_open = await _site_tenant(db, slug)
    return {
        "slug": tenant.slug,
        "company_name": tenant.company_name,
        "phone": tenant.phone,
        "email": tenant.email,
        "address": tenant.address,
        "currency": tenant.currency or "GHS",
        "has_logo": bool(getattr(tenant, "logo_url", None)),
        "booking_open": booking_open,
        "ordering_open": ordering_open,
        "online_payment": bool(ordering_open and await site_pay.available(db, tenant.id)),
        "branches": await _branch_choices(db, tenant.id) if ordering_open else [],
        "delivery_zones": await rs.list_delivery_zones(db, tenant.id) if ordering_open else [],
        "service_percent": await rs.service_percent(db, tenant.id),
        "menu": await _menu(db, tenant),
        **await _design(db, tenant),
    }


async def menu_image_key(db: AsyncSession, slug: str, product_id: str) -> tuple[m.Tenant, str]:
    tenant, _booking, _ordering = await _site_tenant(db, slug)
    product = await db.get(m.Product, product_id)
    if (
        product is None
        or product.tenant_id != tenant.id
        or not product.image_url
        or not await rs._is_public_menu_item(db, tenant.id, product)
    ):
        raise HTTPException(status_code=404, detail="Menu photo not found")
    return tenant, product.image_url


async def site_logo_tenant(db: AsyncSession, slug: str) -> m.Tenant:
    tenant, _booking, _ordering = await _site_tenant(db, slug)
    if not getattr(tenant, "logo_url", None):
        raise HTTPException(status_code=404, detail="No logo uploaded")
    return tenant


async def _public_lines(db: AsyncSession, tenant: m.Tenant, lines: list) -> list[tuple[m.Product, float]]:
    if not lines or len(lines) > MAX_LINES:
        raise HTTPException(status_code=422, detail=f"Choose from 1 to {MAX_LINES} dishes or drinks.")
    sold_out = set(rs._stored_sold_out(tenant))
    out = []
    for line in lines:
        product = await rs._product(db, tenant.id, line.product_id)
        if not await rs._is_public_menu_item(db, tenant.id, product):
            raise HTTPException(status_code=422, detail="Choose from the menu.")
        if product.id in sold_out:
            raise HTTPException(status_code=409, detail=f"{product.name} is sold out today.")
        out.append((product, float(line.quantity)))
    return out


class _SiteOrder:
    """The shape rs.create_order reads."""

    def __init__(self, **fields):
        self.store_id = None
        self.table_id = None
        self.delivery_zone = None
        self.delivery_address = None
        for key, value in fields.items():
            setattr(self, key, value)


# ---------------------------------------------------------------- ordering from the table

# Orders from one table that staff have not sent yet. Past this, somebody is playing with the code.
MAX_WAITING_PER_TABLE = 5


def table_token(tenant_id: str, table_id: str) -> str:
    """What a table's QR code carries. Signed, so a guest cannot make one up for another table."""
    secret = (settings.JWT_SECRET_KEY or "").encode()
    mark = hmac.new(secret, f"table:{tenant_id}:{table_id}".encode(), hashlib.sha256).hexdigest()[:20]
    return f"{table_id}.{mark}"


async def _table_for_token(db: AsyncSession, tenant: m.Tenant, token: str) -> m.RestaurantTable:
    table_id, _, _mark = str(token or "").partition(".")
    table = None
    if table_id and hmac.compare_digest(table_token(tenant.id, table_id).encode(), str(token).encode()):
        table = await db.get(m.RestaurantTable, table_id)
    if table is None or table.tenant_id != tenant.id or not table.is_active:
        raise HTTPException(status_code=404, detail="This table code is no longer in use. Please ask a member of staff.")
    return table


async def site_table(db: AsyncSession, slug: str, token: str) -> dict:
    tenant, _booking, ordering_open = await _site_tenant(db, slug)
    if not ordering_open:
        raise HTTPException(status_code=404, detail="Online food orders are closed")
    table = await _table_for_token(db, tenant, token)
    return {"code": table.code}


async def table_qr_codes(db: AsyncSession, tenant_id: str, *, user_id: str | None) -> dict:
    """One QR per table for staff to print."""
    tenant = await db.get(m.Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Company not found")
    base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    tables = []
    for row in await rs.list_tables(db, tenant_id, user_id=user_id):
        if not row.is_active:
            continue
        url = f"{base}/order/{tenant.slug}?table={table_token(tenant.id, row.id)}"
        png = render_qr_png(url, box_size=8, border=3)
        tables.append({"id": row.id, "code": row.code, "url": url, "qr": "data:image/png;base64," + base64.b64encode(png).decode("ascii")})
    return {"ordering_open": rs._online_orders_open(tenant), "company_name": tenant.company_name, "tables": tables}


async def create_site_order(db: AsyncSession, slug: str, payload) -> m.RestaurantOrder:
    tenant, _booking, ordering_open = await _site_tenant(db, slug)
    if not ordering_open:
        raise HTTPException(status_code=404, detail="Online food orders are closed")
    table = await _table_for_token(db, tenant, payload.table) if payload.table else None
    if table is not None:
        waiting = [
            row for row in (
                await db.execute(
                    select(m.RestaurantOrder.notes).where(
                        m.RestaurantOrder.tenant_id == tenant.id,
                        m.RestaurantOrder.table_id == table.id,
                        m.RestaurantOrder.status == "open",
                    )
                )
            ).scalars() if rs.channel_for_order(row)
        ]
        if len(waiting) >= MAX_WAITING_PER_TABLE:
            raise HTTPException(status_code=429, detail="This table already has orders waiting. Please ask a member of staff.")
    name = (
        require_honest_narrative(payload.customer_name, label="name", max_length=180)
        if payload.customer_name
        else f"Table {table.code}"
    )
    picked = await _public_lines(db, tenant, payload.lines)
    service = "dine_in" if table is not None else "delivery" if payload.service == "delivery" else "takeaway"
    address = None
    if service == "delivery":
        address = optional_honest_narrative(payload.delivery_address, label="delivery address")
        if not address:
            raise HTTPException(status_code=422, detail="Add the delivery address.")
    store_id = table.store_id if table is not None else None
    if table is None:
        stores = await _active_stores(db, tenant.id)
        if payload.store_id:
            if payload.store_id not in {row.id for row in stores}:
                raise HTTPException(status_code=422, detail="Choose one of the restaurant's branches.")
            store_id = payload.store_id
        elif len(stores) == 1:
            store_id = stores[0].id
        elif len(stores) > 1:
            raise HTTPException(status_code=422, detail="Choose which branch should make your order.")
    method = payload.pay_with if payload.pay_with in SITE_PAY_METHODS else "cash"
    online = method == "online"
    if online:
        if not await site_pay.available(db, tenant.id):
            raise HTTPException(status_code=409, detail="Online payment is not set up for this restaurant. Please pay at the restaurant.")
        method = "card"  # held as "online" until Paystack says it is paid
    order = await rs.create_order(
        db,
        tenant.id,
        _SiteOrder(
            store_id=store_id,
            table_id=table.id if table is not None else None,
            service_mode=service,
            payment_method=method,
            customer_name=name,
            notes=payload.notes,
            delivery_address=address,
            delivery_zone=payload.delivery_zone if service == "delivery" else None,
            phone=payload.phone,
            guest_email=payload.email,
            allergy=payload.allergy,
            ready_by=payload.ready_by if service == "takeaway" else None,
            lines=[rs._GuestLine(product.id, qty) for product, qty in picked],
        ),
        user_id=None,
    )
    order.notes = rs.write_order_channel(order.notes)
    if online:
        order.payment_method = site_pay.AWAITING
    await db.flush()
    return order


async def create_site_booking(db: AsyncSession, slug: str, payload) -> m.RestaurantBooking:
    tenant, booking_open, _ordering = await _site_tenant(db, slug)
    if not booking_open:
        raise HTTPException(status_code=404, detail="Restaurant booking is not open")
    note = optional_honest_narrative(payload.notes, label="booking note", max_length=300)
    if payload.pre_order:
        # Dishes to have ready: kept on the booking for staff, rung on the till when the party sits.
        picked = await _public_lines(db, tenant, payload.pre_order)
        words = ", ".join(f"{int(qty) if qty == int(qty) else qty}× {product.name}" for product, qty in picked)
        pre = f"Pre-order: {words}"
        note = f"{note}. {pre}" if note else pre
        if len(note) > 500:
            raise HTTPException(status_code=422, detail="That pre-order is too long. Order fewer dishes, or order at the table.")
    return await rs._new_booking(
        db,
        tenant.id,
        guest_name=payload.guest_name,
        phone=payload.phone,
        party_size=payload.party_size,
        booked_for=payload.booked_for,
        notes=note,
    )


async def track_order(db: AsyncSession, slug: str, order_id: str, *, verify: bool = True) -> dict:
    tenant, _booking, _ordering = await _site_tenant(db, slug, selling=False)
    order = await db.get(m.RestaurantOrder, order_id)
    if order is None or order.tenant_id != tenant.id or not rs.channel_for_order(order.notes):
        raise HTTPException(status_code=404, detail="Order not found")
    from app import restaurant_extras as extras

    if verify:
        await site_pay.refresh(db, tenant, order)
    presented = (await rs.present_orders(db, tenant.id, [order]))[0]
    return {
        "awaiting_payment": order.payment_method == site_pay.AWAITING and order.status not in {"cancelled", "voided"},
        "paid_online": presented.get("paid_online", False),
        "id": order.id,
        "order_number": order.order_number,
        "status": order.status,
        "status_words": TRACK_WORDS.get(order.status, order.status),
        "service": {"delivery": "delivery", "dine_in": "table"}.get(order.service_mode, "pickup"),
        "total_amount": money_json(order.total_amount),
        "delivery_status": order.delivery_status,
        "delivery_words": DELIVERY_WORDS.get(order.delivery_status or "", ""),
        "rider_name": order.rider_name if order.delivery_status in {"assigned", "out"} else None,
        "rider_phone": order.rider_phone if order.delivery_status in {"assigned", "out"} else None,
        "can_rate": order.status == "completed" and not await extras.feedback_given(db, tenant.id, order.id),
        "items": [
            {"name": item["name"], "quantity": item["quantity"], "line_total": item["line_total"]}
            for item in presented["items"]
        ],
    }
