"""In-app notifications, preferences, and alert helpers."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import schema_compat
from app.honesty import money_json
from app.models import uid

DEFAULT_PREFERENCES = {
    "low_stock": {"dashboard": True, "email": True, "sms": False},
    "expense_approval": {"dashboard": True, "email": True, "sms": False},
    "shift_variance": {"dashboard": True, "email": False, "sms": False},
    "credit_limit": {"dashboard": True, "email": False, "sms": False},
    "purchase_received": {"dashboard": True, "email": False, "sms": False},
    "payment_due": {"dashboard": True, "email": True, "sms": False},
        "quotation_expiry": {"dashboard": True, "email": False, "sms": False},
        "batch_expiry": {"dashboard": True, "email": True, "sms": False},
        "recurring_expense_due": {"dashboard": True, "email": True, "sms": False},
    "fleet_document": {"dashboard": True, "email": True, "sms": False},
    "new_order": {"dashboard": True, "email": False, "sms": False},
    "transfer": {"dashboard": True, "email": False, "sms": False},
    "billing": {"dashboard": True, "email": True, "sms": False},
    "security": {"dashboard": True, "email": True, "sms": False},
    "system": {"dashboard": True, "email": False, "sms": False},
    "platform": {"dashboard": True, "email": False, "sms": False},
    "provisioning": {"dashboard": True, "email": True, "sms": False},
    "platform_security": {"dashboard": True, "email": True, "sms": False},
    "server_health": {"dashboard": True, "email": True, "sms": False},
    "staff_account": {"dashboard": True, "email": False, "sms": False},
    "admin_password_reset": {"dashboard": True, "email": True, "sms": False},
    "hr": {"dashboard": True, "email": False, "sms": False},
    "field_marketing": {"dashboard": True, "email": False, "sms": False},
}

VALID_CATEGORIES = set(DEFAULT_PREFERENCES.keys())

# Store/POS operational alerts. Hidden from Platform Owner lists; still delivered
# to tenant users. Audience is the viewer's role, not a global mute.
OPERATIONAL_STORE_CATEGORIES = frozenset(
    {
        "low_stock",
        "hr",
        "expense_approval",
        "shift_variance",
        "credit_limit",
        "purchase_received",
        "payment_due",
        "quotation_expiry",
        "batch_expiry",
        "fleet_document",
        "recurring_expense_due",
        "new_order",
        "transfer",
    }
)
PLATFORM_AUDIENCE_CATEGORIES = frozenset(VALID_CATEGORIES - OPERATIONAL_STORE_CATEGORIES)

logger = logging.getLogger(__name__)

# BR-5.5 — low-stock alerts target inventory + store managers (admins included for visibility).
LOW_STOCK_NOTIFY_ROLES = (
    "inventory_officer",
    "store_manager",
    "company_admin",
    "super_admin",
)

def merge_preferences(raw: dict | None) -> dict:
    merged = {k: dict(v) for k, v in DEFAULT_PREFERENCES.items()}
    if not raw:
        return merged
    for key, channels in raw.items():
        if key in merged and isinstance(channels, dict):
            merged[key] = {**merged[key], **channels}
    return merged


def serialize_notification(note: m.Notification) -> dict:
    return {
        "id": note.id,
        "user_id": note.user_id,
        "category": note.category or "system",
        "title": note.title,
        "message": note.message,
        "status": note.status,
        "entity_type": note.entity_type,
        "entity_id": note.entity_id,
        "created_at": note.created_at,
    }


async def get_preferences(db: AsyncSession, tenant_id: str, user_id: str) -> dict:
    row = (
        await db.execute(
            select(m.NotificationPreference).where(
                m.NotificationPreference.tenant_id == tenant_id,
                m.NotificationPreference.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    return merge_preferences(row.preferences if row else None)


async def update_preferences(
    db: AsyncSession, tenant_id: str, user_id: str, preferences: dict
) -> dict:
    # Schema NotificationPreferencesMap rejects unknown category/channel → 422;
    # keep allow-list defense-in-depth (no silent drop of garbage keys).
    if preferences is None or not isinstance(preferences, dict):
        raise HTTPException(status_code=422, detail="preferences must be an object")
    for key, channels in preferences.items():
        if key not in VALID_CATEGORIES:
            raise HTTPException(
                status_code=422,
                detail=f"unknown preference category: {key}",
            )
        if channels is None:
            continue
        if not isinstance(channels, dict):
            raise HTTPException(
                status_code=422,
                detail=f"channels for {key} must be an object",
            )
        for ch, val in channels.items():
            if ch not in {"dashboard", "email", "sms"}:
                raise HTTPException(
                    status_code=422,
                    detail=f"unknown channel '{ch}' for category {key}",
                )
            if val is not None and not isinstance(val, bool):
                raise HTTPException(
                    status_code=422,
                    detail=f"channel '{ch}' for {key} must be a boolean",
                )
    merged = merge_preferences(preferences)
    row = (
        await db.execute(
            select(m.NotificationPreference).where(
                m.NotificationPreference.tenant_id == tenant_id,
                m.NotificationPreference.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if not row:
        row = m.NotificationPreference(
            tenant_id=tenant_id,
            user_id=user_id,
            preferences=merged,
        )
        db.add(row)
    else:
        row.preferences = merged
        row.updated_at = datetime.utcnow()
    await db.flush()
    return merged


async def channel_enabled(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    category: str,
    channel: str = "dashboard",
) -> bool:
    if not user_id:
        return True
    prefs = await get_preferences(db, tenant_id, user_id)
    cat = prefs.get(category) or prefs.get("system") or {}
    return bool(cat.get(channel, True))


async def users_for_roles(
    db: AsyncSession,
    tenant_id: str,
    roles: list[str],
    *,
    exclude_user_ids: set[str] | None = None,
) -> list[m.User]:
    """Active tenant users whose role is in ``roles`` (BR-9.3 approver fan-out)."""
    cleaned = [str(r).strip() for r in (roles or []) if str(r).strip()]
    if not cleaned:
        return []
    exclude = exclude_user_ids or set()
    rows = (
        await db.execute(
            select(m.User).where(
                m.User.tenant_id == tenant_id,
                m.User.is_active == True,  # noqa: E712
                m.User.role.in_(cleaned),
            )
        )
    ).scalars().all()
    return [u for u in rows if u.id not in exclude]


async def create_notification(
    db: AsyncSession,
    *,
    tenant_id: str,
    title: str,
    message: str,
    category: str = "system",
    user_id: str | None = None,
    roles: list[str] | None = None,
    exclude_user_ids: set[str] | list[str] | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    send_email: bool = True,
) -> m.Notification | None:
    category = category if category in VALID_CATEGORIES else "system"
    if user_id and not await channel_enabled(
        db, tenant_id=tenant_id, user_id=user_id, category=category, channel="dashboard"
    ):
        return None
    note = m.Notification(
        id=uid(),
        tenant_id=tenant_id,
        user_id=user_id,
        category=category,
        title=title,
        message=message,
        status="unread",
        entity_type=entity_type,
        entity_id=entity_id,
        created_at=datetime.utcnow(),
    )
    await schema_compat.insert_matching_row(
        db,
        "notifications",
        {
            "id": note.id,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "category": category,
            "title": title,
            "message": message,
            "status": "unread",
            "entity_type": entity_type,
            "entity_id": entity_id,
            "created_at": note.created_at,
            "company_id": None,
        },
    )
    await db.flush()

    # Best-effort email + SMS channels (do not fail the notification write)
    try:
        from app import emailer
        from app import sms as sms_svc

        excluded = {str(x) for x in (exclude_user_ids or []) if x}

        async def _recipients_for_channel(channel: str) -> list[m.User]:
            if user_id:
                if user_id in excluded:
                    return []
                if await channel_enabled(
                    db, tenant_id=tenant_id, user_id=user_id, category=category, channel=channel
                ):
                    user = await db.get(m.User, user_id)
                    return [user] if user else []
                return []
            candidates: list[m.User]
            if roles:
                candidates = await users_for_roles(
                    db, tenant_id, roles, exclude_user_ids=excluded
                )
            else:
                candidates = (
                    await db.execute(
                        select(m.User).where(
                            m.User.tenant_id == tenant_id,
                            m.User.is_active == True,  # noqa: E712
                            m.User.role.in_(["company_admin", "super_admin"]),
                        )
                    )
                ).scalars().all()
                candidates = [u for u in candidates if u.id not in excluded]
            out: list[m.User] = []
            for user in candidates:
                if await channel_enabled(
                    db, tenant_id=tenant_id, user_id=user.id, category=category, channel=channel
                ):
                    out.append(user)
            return out

        tenant = await db.get(m.Tenant, tenant_id)
        for admin in (await _recipients_for_channel("email")) if send_email else []:
            if admin.email:
                await emailer.send_notification_email(
                    to=admin.email,
                    title=title,
                    message=message,
                    category=category,
                    tenant=tenant,
                )
        for admin in await _recipients_for_channel("sms"):
            phone = getattr(admin, "phone", None)
            if phone:
                await sms_svc.send_notification_sms(
                    to=phone, title=title, message=message, tenant=tenant
                )
    except Exception:
        pass

    return note


def audience_for_role(role: str | None) -> str | None:
    """Platform staff see platform-audience events only. Tenant roles are unscoped."""
    from app.rbac import INTERNAL_ONLY_ROLES, is_platform_role

    if is_platform_role(role):
        return "platform"
    # Field marketers share the platform workspace: only notes addressed to them, never
    # the workspace-wide ones (billing, provisioning, server health).
    if (role or "") in INTERNAL_ONLY_ROLES:
        return "own"
    return None


async def notify_platform_event(
    db: AsyncSession,
    *,
    tenant_id: str,
    title: str,
    message: str,
    category: str = "platform",
    entity_type: str | None = None,
    entity_id: str | None = None,
    send_email: bool = True,
) -> m.Notification | None:
    """In-app note for Platform Owner staff. Failures must not roll back the action."""
    cat = category if category in PLATFORM_AUDIENCE_CATEGORIES else "platform"
    try:
        from app.rbac import PLATFORM_ROLES

        return await create_notification(
            db,
            tenant_id=tenant_id,
            category=cat,
            title=title,
            message=message,
            entity_type=entity_type,
            entity_id=entity_id,
            roles=sorted(PLATFORM_ROLES),
            send_email=send_email,
        )
    except Exception:
        logger.exception("platform notification failed category=%s", cat)
        return None


async def list_notifications(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None = None,
    status: str | None = None,
    category: str | None = None,
    limit: int = 100,
    audience: str | None = None,
) -> list[m.Notification]:
    if audience == "platform" and category and category not in PLATFORM_AUDIENCE_CATEGORIES:
        return []
    stmt = select(m.Notification).where(m.Notification.tenant_id == tenant_id)
    if audience == "platform":
        stmt = stmt.where(m.Notification.category.in_(tuple(PLATFORM_AUDIENCE_CATEGORIES)))
    if audience == "own":
        stmt = stmt.where(m.Notification.user_id == (user_id or ""))
    elif user_id:
        stmt = stmt.where(
            or_(m.Notification.user_id == user_id, m.Notification.user_id.is_(None))
        )
    if status:
        # Defense in depth: NotificationStatusValue Query Literal → 422 on blank/unknown.
        key = (status or "").strip().lower()
        if key not in {"unread", "read"}:
            raise HTTPException(status_code=422, detail="status must be unread or read")
        stmt = stmt.where(m.Notification.status == key)
    if category:
        # Defense in depth: NotificationCategoryValue Query Literal → 422 on blank/unknown.
        cat = (category or "").strip().lower()
        if cat not in VALID_CATEGORIES:
            raise HTTPException(
                status_code=422,
                detail=f"category must be one of {sorted(VALID_CATEGORIES)}",
            )
        stmt = stmt.where(m.Notification.category == cat)
    # Keep last ~90 days
    cutoff = datetime.utcnow() - timedelta(days=90)
    stmt = stmt.where(m.Notification.created_at >= cutoff)
    stmt = stmt.order_by(m.Notification.created_at.desc()).limit(limit)
    return (await db.execute(stmt)).scalars().all()


async def unread_count(
    db: AsyncSession,
    tenant_id: str,
    user_id: str | None = None,
    *,
    audience: str | None = None,
) -> int:
    rows = await list_notifications(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        status="unread",
        limit=500,
        audience=audience,
    )
    return len(rows)


def _visible_to_audience(note: m.Notification, audience: str | None) -> bool:
    if audience == "platform" and (note.category or "") not in PLATFORM_AUDIENCE_CATEGORIES:
        return False
    return True


async def mark_read(
    db: AsyncSession,
    *,
    tenant_id: str,
    notification_id: str,
    user_id: str | None = None,
    audience: str | None = None,
) -> m.Notification:
    note = (
        await db.execute(
            select(m.Notification).where(
                m.Notification.id == notification_id,
                m.Notification.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if not note or not _visible_to_audience(note, audience) or (audience == "own" and note.user_id != user_id):
        raise HTTPException(status_code=404, detail="Notification not found")
    if user_id and note.user_id and note.user_id != user_id:
        raise HTTPException(status_code=403, detail="Notification belongs to another user")
    note.status = "read"
    await db.flush()
    return note


async def mark_unread(
    db: AsyncSession,
    *,
    tenant_id: str,
    notification_id: str,
    user_id: str | None = None,
    audience: str | None = None,
) -> m.Notification:
    note = (
        await db.execute(
            select(m.Notification).where(
                m.Notification.id == notification_id,
                m.Notification.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if not note or not _visible_to_audience(note, audience) or (audience == "own" and note.user_id != user_id):
        raise HTTPException(status_code=404, detail="Notification not found")
    if user_id and note.user_id and note.user_id != user_id:
        raise HTTPException(status_code=403, detail="Notification belongs to another user")
    note.status = "unread"
    await db.flush()
    return note


async def mark_all_read(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None = None,
    audience: str | None = None,
) -> int:
    rows = await list_notifications(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        status="unread",
        limit=500,
        audience=audience,
    )
    for note in rows:
        note.status = "read"
    await db.flush()
    return len(rows)


def _qty_text(value) -> str:
    """Quantity for alert text: 8 not 8.0, 2.5 stays 2.5."""
    text = f"{money_json(value):.3f}".rstrip("0").rstrip(".")
    return text or "0"


async def notify_low_stock_if_needed(
    db: AsyncSession,
    *,
    tenant_id: str,
    product: m.Product,
) -> m.Notification | None:
    from app.catalog import is_service_item

    stock = money_json(product.stock_qty)
    reorder = money_json(product.reorder_level)
    if stock > reorder or is_service_item(product):
        return None
    # Avoid duplicate unread low-stock alerts for same product. Duplicates can already exist (scans, older
    # rows), so take the first instead of insisting on one: a stock move must never fail over an alert.
    existing = (
        await db.execute(
            select(m.Notification).where(
                m.Notification.tenant_id == tenant_id,
                m.Notification.category == "low_stock",
                m.Notification.entity_id == product.id,
                m.Notification.status == "unread",
            )
        )
    ).scalars().first()
    if existing:
        return None
    note = await create_notification(
        db,
        tenant_id=tenant_id,
        category="low_stock",
        title="Low Stock",
        message=(
            f"{product.name} ({product.sku}) is out of stock. Reorder level is {_qty_text(reorder)}."
            if stock <= 0
            else f"{product.name} ({product.sku}) has {_qty_text(stock)} left. Reorder level is {_qty_text(reorder)}."
        ),
        entity_type="product",
        entity_id=product.id,
        roles=list(LOW_STOCK_NOTIFY_ROLES),
    )
    from app import webhooks as webhooks_svc

    await webhooks_svc.emit_event(
        db,
        tenant_id=tenant_id,
        event="stock.low",
        data={
            "product_id": product.id,
            "sku": product.sku,
            "name": product.name,
            "stock_qty": stock,
            "reorder_level": reorder,
        },
    )
    return note


async def notify_warehouse_low_stock_if_needed(
    db: AsyncSession,
    *,
    tenant_id: str,
    product: m.Product,
    stock: m.WarehouseStock,
) -> m.Notification | None:
    qty = money_json(stock.quantity)
    reorder = money_json(getattr(stock, "reorder_level", 0) or 0)
    if reorder <= 0 or qty > reorder:
        return None
    entity_id = stock.id
    existing = (
        await db.execute(
            select(m.Notification).where(
                m.Notification.tenant_id == tenant_id,
                m.Notification.category == "low_stock",
                m.Notification.entity_type == "warehouse_stock",
                m.Notification.entity_id == entity_id,
                m.Notification.status == "unread",
            )
        )
    ).scalars().first()
    if existing:
        return None
    wh = (
        await db.execute(
            select(m.Warehouse).where(
                m.Warehouse.id == stock.warehouse_id, m.Warehouse.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    loc = wh.code if wh else stock.warehouse_id[:8]
    suggested = money_json(getattr(stock, "reorder_qty", 0) or 0) or max(
        money_json(round(reorder - qty, 3)), 0
    )
    note = await create_notification(
        db,
        tenant_id=tenant_id,
        category="low_stock",
        title="Store/warehouse low stock",
        message=(
            f"{product.name} ({product.sku}) at {loc}: {_qty_text(qty)} left. "
            f"Reorder level is {_qty_text(reorder)}; suggested order {_qty_text(suggested)}."
        ),
        entity_type="warehouse_stock",
        entity_id=entity_id,
        roles=list(LOW_STOCK_NOTIFY_ROLES),
    )
    from app import webhooks as webhooks_svc

    await webhooks_svc.emit_event(
        db,
        tenant_id=tenant_id,
        event="stock.low",
        data={
            "product_id": product.id,
            "sku": product.sku,
            "name": product.name,
            "stock_qty": qty,
            "reorder_level": reorder,
            "warehouse_id": stock.warehouse_id,
            "suggested_order_qty": suggested,
        },
    )
    return note


async def scan_low_stock(db: AsyncSession, tenant_id: str) -> int:
    """Create unread low-stock notifications for products and warehouse policies."""
    products = (
        await db.execute(select(m.Product).where(m.Product.tenant_id == tenant_id))
    ).scalars().all()
    created = 0
    for product in products:
        note = await notify_low_stock_if_needed(db, tenant_id=tenant_id, product=product)
        if note:
            created += 1

    rows = (
        await db.execute(
            select(m.WarehouseStock, m.Product)
            .join(m.Product, m.Product.id == m.WarehouseStock.product_id)
            .where(
                m.WarehouseStock.tenant_id == tenant_id,
                m.WarehouseStock.reorder_level > 0,
            )
        )
    ).all()
    for stock, product in rows:
        note = await notify_warehouse_low_stock_if_needed(
            db, tenant_id=tenant_id, product=product, stock=stock
        )
        if note:
            created += 1
    return created


async def scan_payment_due(db: AsyncSession, tenant_id: str, within_days: int = 3) -> int:
    from app.purchasing import PURCHASE_INVOICE_OPEN, refresh_overdue_purchase_invoices
    from app.sales import refresh_overdue_sales_invoices

    await refresh_overdue_sales_invoices(db, tenant_id)
    await refresh_overdue_purchase_invoices(db, tenant_id)
    now = datetime.utcnow()
    horizon = now + timedelta(days=within_days)
    created = 0

    ar_invoices = (
        await db.execute(
            select(m.SalesInvoice).where(
                m.SalesInvoice.tenant_id == tenant_id,
                m.SalesInvoice.status.in_(["posted", "sent", "partial", "overdue"]),
                m.SalesInvoice.due_date.is_not(None),
                m.SalesInvoice.due_date <= horizon,
            )
        )
    ).scalars().all()
    for inv in ar_invoices:
        due = max(money_json(inv.total_amount) - money_json(inv.paid_amount or 0), 0)
        if due <= 0:
            continue
        existing = (
            await db.execute(
                select(m.Notification).where(
                    m.Notification.tenant_id == tenant_id,
                    m.Notification.category == "payment_due",
                    m.Notification.entity_id == inv.id,
                    m.Notification.status == "unread",
                )
            )
        ).scalars().first()
        if existing:
            continue
        await create_notification(
            db,
            tenant_id=tenant_id,
            category="payment_due",
            title="Customer payment due",
            message=(
                f"Invoice {inv.invoice_number} has {due:,.2f} due "
                f"by {inv.due_date:%d %b %Y}."
            ),
            entity_type="sales_invoice",
            entity_id=inv.id,
        )
        created += 1

    ap_invoices = (
        await db.execute(
            select(m.PurchaseInvoice).where(
                m.PurchaseInvoice.tenant_id == tenant_id,
                m.PurchaseInvoice.status.in_(list(PURCHASE_INVOICE_OPEN)),
                m.PurchaseInvoice.due_date.is_not(None),
                m.PurchaseInvoice.due_date <= horizon,
            )
        )
    ).scalars().all()
    for inv in ap_invoices:
        due = max(money_json(inv.total_amount) - money_json(inv.paid_amount or 0), 0)
        if due <= 0:
            continue
        existing = (
            await db.execute(
                select(m.Notification).where(
                    m.Notification.tenant_id == tenant_id,
                    m.Notification.category == "payment_due",
                    m.Notification.entity_id == inv.id,
                    m.Notification.status == "unread",
                )
            )
        ).scalars().first()
        if existing:
            continue
        await create_notification(
            db,
            tenant_id=tenant_id,
            category="payment_due",
            title="Supplier payment due",
            message=(
                f"Bill {inv.invoice_number} has {due:,.2f} due "
                f"by {inv.due_date:%d %b %Y}."
            ),
            entity_type="purchase_invoice",
            entity_id=inv.id,
        )
        created += 1

    return created


async def scan_quotation_expiry(db: AsyncSession, tenant_id: str, within_days: int = 1) -> int:
    """Notify for draft/sent quotations expiring within ``within_days`` (BR-7.2).

    Default is 1 day before ``valid_until`` (also covers already-past validity while
    still open). Past-due open quotations are soft-lifecycle flipped to ``expired``
    even when an unread T−1 notification already exists (dedupe only skips a second
    alert). Dedupes unread notifications per quotation.
    """
    now = datetime.utcnow()
    horizon = now + timedelta(days=max(0, int(within_days)))
    quotes = (
        await db.execute(
            select(m.SalesQuotation).where(
                m.SalesQuotation.tenant_id == tenant_id,
                m.SalesQuotation.status.in_(["draft", "sent"]),
                m.SalesQuotation.valid_until.is_not(None),
                m.SalesQuotation.valid_until <= horizon,
            )
        )
    ).scalars().all()
    created = 0
    for quote in quotes:
        until = quote.valid_until
        past = bool(until and until < now)
        if past and quote.status in {"draft", "sent"}:
            quote.status = "expired"
            quote.updated_at = now
        existing = (
            await db.execute(
                select(m.Notification).where(
                    m.Notification.tenant_id == tenant_id,
                    m.Notification.category == "quotation_expiry",
                    m.Notification.entity_id == quote.id,
                    m.Notification.status == "unread",
                )
            )
        ).scalars().first()
        if existing:
            continue
        until_label = until.date().isoformat() if until else "unknown"
        title = "Quotation expired" if past else "Quotation expiring soon"
        message = (
            f"Quotation {quote.quotation_number} "
            + (f"expired on {until_label}." if past else f"expires on {until_label}.")
        )
        await create_notification(
            db,
            tenant_id=tenant_id,
            category="quotation_expiry",
            title=title,
            message=message,
            entity_type="sales_quotation",
            entity_id=quote.id,
        )
        created += 1
    await db.flush()
    return created


async def scan_recurring_expense_due(db: AsyncSession, tenant_id: str, within_days: int = 1) -> int:
    """Notify before active recurring schedules auto-generate (BR-9.5).

    Default window is T−1 day on ``next_run_at`` (includes already-due schedules not yet
    generated). Dedupes unread notifications per recurring template.
    """
    now = datetime.utcnow()
    horizon = now + timedelta(days=max(0, int(within_days)))
    rows = (
        await db.execute(
            select(m.RecurringExpense).where(
                m.RecurringExpense.tenant_id == tenant_id,
                m.RecurringExpense.is_active == True,  # noqa: E712
                m.RecurringExpense.next_run_at.is_not(None),
                m.RecurringExpense.next_run_at <= horizon,
            )
        )
    ).scalars().all()
    created = 0
    for row in rows:
        if row.end_date and row.end_date < now:
            continue
        existing = (
            await db.execute(
                select(m.Notification).where(
                    m.Notification.tenant_id == tenant_id,
                    m.Notification.category == "recurring_expense_due",
                    m.Notification.entity_id == row.id,
                    m.Notification.status == "unread",
                )
            )
        ).scalars().first()
        if existing:
            continue
        when = row.next_run_at
        when_label = f"{when:%d %b %Y}" if when else "an unknown date"
        past = bool(when and when <= now)
        title = "Recurring expense due" if past else "Recurring expense due soon"
        amount = money_json(row.amount or 0)
        message = (
            f"Recurring {row.category} ({amount:,.2f}) "
            + (
                f"is due to generate (scheduled {when_label})."
                if past
                else f"will auto-generate on {when_label}."
            )
        )
        if row.description:
            message = f"{message} {row.description[:80]}"
        await create_notification(
            db,
            tenant_id=tenant_id,
            category="recurring_expense_due",
            title=title,
            message=message,
            entity_type="recurring_expense",
            entity_id=row.id,
        )
        created += 1
    return created


async def scan_batch_expiry(db: AsyncSession, tenant_id: str, within_days: int = 30) -> int:
    """Notify for on-hand batches expiring within ``within_days`` (including already expired)."""
    from app.catalog import list_expiring_batches

    created = 0
    batches = await list_expiring_batches(db, tenant_id, within_days=within_days)
    now = datetime.utcnow()
    product_ids = {b.product_id for b in batches}
    products: dict[str, m.Product] = {}
    if product_ids:
        rows = (
            await db.execute(
                select(m.Product).where(
                    m.Product.tenant_id == tenant_id,
                    m.Product.id.in_(product_ids),
                )
            )
        ).scalars().all()
        products = {p.id: p for p in rows}
    for batch in batches:
        existing = (
            await db.execute(
                select(m.Notification).where(
                    m.Notification.tenant_id == tenant_id,
                    m.Notification.category == "batch_expiry",
                    m.Notification.entity_id == batch.id,
                    m.Notification.status == "unread",
                )
            )
        ).scalars().first()
        if existing:
            continue
        product = products.get(batch.product_id)
        sku = product.sku if product else batch.product_id[:8]
        name = product.name if product else "Product"
        expiry = batch.expiry_date
        until_label = expiry.date().isoformat() if expiry else "unknown"
        past = bool(expiry and expiry <= now)
        qty = money_json(batch.quantity or 0)
        await create_notification(
            db,
            tenant_id=tenant_id,
            category="batch_expiry",
            title="Batch expired" if past else "Batch expiring soon",
            message=(
                f"{name} ({sku}) lot {batch.batch_number} "
                f"({qty} on hand) "
                + (f"expired on {until_label}." if past else f"expires on {until_label}.")
            ),
            entity_type="product_batch",
            entity_id=batch.id,
            roles=list(LOW_STOCK_NOTIFY_ROLES),
        )
        created += 1
    return created
