"""How long suppliers take, and how complete, sound and punctual their deliveries are.

Everything here is worked out from records the system already keeps: when an order was sent, the
goods received against it, returns, and the prices ordered. Nothing is scored or ranked into a
single mark. A percentage is only shown once there are enough orders behind it.

Left out: drafts, cancelled orders, and market lists (shopping the company does itself).
``due_date`` is never used: it is the payment date, filled from the supplier's payment terms.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json
from app.purchasing import is_market_list
from app.rbac import apply_created_by_scope

ENOUGH = 3  # fewer orders than this and a percentage or typical time would mislead
SETTLED_DAYS = 30  # an order with no expected date is judged for completeness after this long
DEFAULT_PERIOD_DAYS = 365
SENT_STATUSES = ("sent", "partially_received", "received")
# Where the sending date came from, best first.
RELIABLE_SOURCES = ("recorded", "history", "email")


async def _zone(db: AsyncSession, tenant_id: str):
    tenant = await db.get(m.Tenant, tenant_id)
    try:
        return ZoneInfo((tenant.timezone if tenant else None) or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def _local(value: datetime, zone) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(zone).date()


async def _sent_times(db: AsyncSession, tenant_id: str, orders: list) -> dict[str, tuple[datetime, str]]:
    """When each order went to the supplier, and how sure that is."""
    unknown = [o.id for o in orders if o.sent_at is None]
    history: dict[str, datetime] = {}
    if unknown:
        rows = (
            await db.execute(
                select(m.AuditLog.entity_id, m.AuditLog.created_at).where(
                    m.AuditLog.tenant_id == tenant_id, m.AuditLog.entity == "purchase_order",
                    m.AuditLog.action.in_(("po_issue", "po_email")), m.AuditLog.entity_id.in_(unknown),
                )
            )
        ).all()
        for entity_id, at in rows:
            if entity_id not in history or at < history[entity_id]:
                history[entity_id] = at
    out = {}
    for o in orders:
        if o.sent_at is not None:
            out[o.id] = (o.sent_at, "recorded")
        elif o.id in history:
            out[o.id] = (history[o.id], "history")
        elif o.emailed_at is not None:
            out[o.id] = (o.emailed_at, "email")
        else:
            out[o.id] = (o.created_at, "order date")
    return out


async def _first_promises(db: AsyncSession, tenant_id: str, orders: list, sent: dict) -> dict[str, date]:
    """The expected date as first given after sending, so moving it later does not hide lateness."""
    out = {o.id: o.expected_date for o in orders if o.expected_date}
    ids = [o.id for o in orders]
    if not ids:
        return out
    rows = (
        await db.execute(
            select(m.PurchaseOrderAmendment)
            .where(m.PurchaseOrderAmendment.tenant_id == tenant_id,
                   m.PurchaseOrderAmendment.purchase_order_id.in_(ids))
            .order_by(m.PurchaseOrderAmendment.revision_no)
        )
    ).scalars().all()
    done: set[str] = set()
    for a in rows:
        oid = a.purchase_order_id
        if oid in done or a.created_at < sent[oid][0]:
            continue
        was = (((a.changes or {}).get("before") or {}).get("header") or {}).get("expected_date")
        if was:
            out[oid] = date.fromisoformat(was[:10])
            done.add(oid)
    return out


async def _orders(db: AsyncSession, tenant_id: str, *, supplier_id=None, warehouse_ids=None, claims=None) -> list:
    stmt = select(m.PurchaseOrder).where(
        m.PurchaseOrder.tenant_id == tenant_id, m.PurchaseOrder.status.in_(SENT_STATUSES)
    )
    if supplier_id:
        stmt = stmt.where(m.PurchaseOrder.supplier_id == supplier_id)
    if warehouse_ids is not None:
        stmt = stmt.where(m.PurchaseOrder.warehouse_id.in_(warehouse_ids or [""]))
    if claims is not None:
        stmt = apply_created_by_scope(stmt, m.PurchaseOrder, claims)
    rows = (await db.execute(stmt)).scalars().all()
    return [o for o in rows if not is_market_list({"notes": o.notes})]


async def _lines(db: AsyncSession, tenant_id: str, order_ids: list[str]):
    """Order lines, each order's goods receipts, and received/accepted/rejected per order line."""
    if not order_ids:
        return [], {}, {}
    items = (
        await db.execute(
            select(m.PurchaseOrderItem).where(
                m.PurchaseOrderItem.tenant_id == tenant_id, m.PurchaseOrderItem.purchase_order_id.in_(order_ids)
            )
        )
    ).scalars().all()
    receipts = (
        await db.execute(
            select(m.GoodsReceipt)
            .where(
                m.GoodsReceipt.tenant_id == tenant_id, m.GoodsReceipt.purchase_order_id.in_(order_ids),
                m.GoodsReceipt.status == "posted",
            )
            .order_by(m.GoodsReceipt.created_at)
        )
    ).scalars().all()
    lines: dict[str, list] = defaultdict(list)
    if receipts:
        rows = (
            await db.execute(
                select(m.GoodsReceiptItem).where(
                    m.GoodsReceiptItem.tenant_id == tenant_id,
                    m.GoodsReceiptItem.goods_receipt_id.in_([r.id for r in receipts]),
                )
            )
        ).scalars().all()
        for line in rows:
            lines[line.goods_receipt_id].append(line)
    by_order: dict[str, list] = defaultdict(list)
    got: dict[str, list] = {}  # order line -> [received, accepted, rejected, first arrival]
    for r in receipts:
        by_order[r.purchase_order_id].append((r.created_at, lines.get(r.id, [])))
        for line in lines.get(r.id, []):
            total = got.setdefault(line.po_item_id, [0.0, 0.0, 0.0, r.created_at])
            total[0] += money_json(line.received_qty)
            total[1] += money_json(line.accepted_qty)
            total[2] += money_json(line.rejected_qty or 0)
    return items, by_order, got


def _completed_at(items: list, arrivals: list) -> datetime | None:
    """The receipt that brought in the last of what was ordered.

    Worked out from the receipts, not the order's status: a later return reopens the order
    but does not change when the goods first arrived.
    """
    short = {i.id: money_json(i.quantity) for i in items}
    for at, lines in arrivals:
        for line in lines:
            if line.po_item_id in short:
                short[line.po_item_id] -= money_json(line.received_qty)
        if short and all(left <= 1e-6 for left in short.values()):
            return at
    return None


def _typical(values: list[int]) -> dict:
    enough = len(values) >= ENOUGH
    return {
        "orders": len(values),
        "typical_days": money_json(median(values)) if enough else None,
        "shortest_days": min(values) if values else None,
        "longest_days": max(values) if values else None,
    }


def _share(parts: list[float]) -> float | None:
    return money_json(round(sum(parts) / len(parts) * 100, 1)) if parts else None


async def report(
    db: AsyncSession,
    claims: dict,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    supplier_id: str | None = None,
    warehouse_ids: list[str] | None = None,
    as_of: datetime | None = None,
) -> dict:
    tenant_id = claims["tenant_id"]
    zone = await _zone(db, tenant_id)
    today = _local(as_of or datetime.utcnow(), zone)
    start = from_date or today - timedelta(days=DEFAULT_PERIOD_DAYS)
    end = to_date or today

    every = await _orders(db, tenant_id, supplier_id=supplier_id, warehouse_ids=warehouse_ids, claims=claims)
    sent = await _sent_times(db, tenant_id, every)
    orders = [o for o in every if start <= _local(sent[o.id][0], zone) <= end]
    promises = await _first_promises(db, tenant_id, orders, sent)
    items, receipts, got = await _lines(db, tenant_id, [o.id for o in orders])
    items_by_order: dict[str, list] = defaultdict(list)
    for item in items:
        items_by_order[item.purchase_order_id].append(item)

    supplier_ids = {o.supplier_id for o in orders}
    names = {}
    if supplier_ids:
        names = dict(
            (await db.execute(
                select(m.Party.id, m.Party.name).where(m.Party.tenant_id == tenant_id, m.Party.id.in_(supplier_ids))
            )).all()
        )
    product_ids = {i.product_id for i in items}
    products = {}
    if product_ids:
        products = dict(
            (await db.execute(
                select(m.Product.id, m.Product.name).where(
                    m.Product.tenant_id == tenant_id, m.Product.id.in_(product_ids))
            )).all()
        )

    returns_by: dict[str, list] = defaultdict(list)
    if orders:
        rows = (
            await db.execute(
                select(m.PurchaseReturn).where(
                    m.PurchaseReturn.tenant_id == tenant_id, m.PurchaseReturn.status == "posted",
                    m.PurchaseReturn.purchase_order_id.in_([o.id for o in orders]),
                )
            )
        ).scalars().all()
        for r in rows:
            returns_by[r.supplier_id].append(r)

    grouped: dict[str, list] = defaultdict(list)
    for o in orders:
        grouped[o.supplier_id].append(o)

    suppliers = []
    for sid, mine in grouped.items():
        mine.sort(key=lambda o: sent[o.id][0])
        first_days, full_days, filled, rejected = [], [], [], []
        on_time = late = no_date = waiting = 0
        overdue, listed = [], []
        prices: dict[tuple, list] = defaultdict(list)
        for o in mine:
            sent_on = _local(sent[o.id][0], zone)
            arrived = receipts.get(o.id, [])
            first = max((_local(arrived[0][0], zone) - sent_on).days, 0) if arrived else None
            done_at = _completed_at(items_by_order[o.id], arrived)
            complete = done_at is not None
            last_on = _local(done_at, zone) if complete else None
            full = max((last_on - sent_on).days, 0) if complete else None
            if first is not None:
                first_days.append(first)
            if full is not None:
                full_days.append(full)
            promise = promises.get(o.id)
            if not promise:
                no_date += 1
            elif complete:
                if last_on <= promise:
                    on_time += 1
                else:
                    late += 1
            elif promise < today:
                late += 1
                overdue.append({"po_number": o.po_number, "expected_date": promise.isoformat(),
                                "days_late": (today - promise).days, "part_received": bool(arrived)})
            else:
                waiting += 1
            settled = complete or (promise is not None and promise < today) or (today - sent_on).days > SETTLED_DAYS
            for item in items_by_order[o.id]:
                ordered = money_json(item.quantity)
                received, accepted, refused = got.get(item.id, (0.0, 0.0, 0.0))[:3]
                if settled and ordered > 0:
                    filled.append(min(accepted / ordered, 1.0))
                if received > 0:
                    rejected.append(refused / received)
                prices[(item.product_id, item.unit_id)].append((sent_on, money_json(item.unit_price), o.po_number))
            listed.append({
                "po_number": o.po_number, "sent_on": sent_on.isoformat(), "sent_date_from": sent[o.id][1],
                "expected_date": promise.isoformat() if promise else None, "status": o.status,
                "days_to_first_delivery": first, "days_to_complete": full,
            })

        changes = []
        for (product_id, _unit), history in prices.items():
            if len(history) < 2:
                continue
            (_d0, before, _p0), (on, after, number) = history[-2], history[-1]
            if before > 0 and abs(after - before) > 0.005:
                changes.append({
                    "product": products.get(product_id) or "Product", "before": before, "after": after,
                    "change_pct": money_json(round((after - before) / before * 100, 1)),
                    "on": on.isoformat(), "po_number": number,
                })
        changes.sort(key=lambda c: abs(c["change_pct"]), reverse=True)

        judged = on_time + late
        returned = returns_by.get(sid, [])
        reasons: dict[str, int] = defaultdict(int)
        for r in returned:
            reasons[r.reason or "other"] += 1
        suppliers.append({
            "supplier_id": sid,
            "name": names.get(sid) or "Supplier",
            "orders_sent": len(mine),
            "first_delivery": _typical(first_days),
            "complete_delivery": _typical(full_days),
            "on_time": {
                "judged": judged, "on_time": on_time, "late": late, "not_due_yet": waiting,
                "no_expected_date": no_date,
                "percent": money_json(round(on_time / judged * 100, 1)) if judged >= ENOUGH else None,
            },
            "filled_percent": _share(filled) if len(filled) >= ENOUGH else None,
            "filled_lines": len(filled),
            "rejected_percent": _share(rejected) if len(rejected) >= ENOUGH else None,
            "received_lines": len(rejected),
            "returns": {
                "count": len(returned),
                "value": money_json(round(sum(money_json(r.total_amount) for r in returned), 2)),
                "by_reason": dict(reasons),
            },
            "overdue": sorted(overdue, key=lambda x: -x["days_late"])[:20],
            "price_changes": changes[:10],
            "recent_orders": list(reversed(listed))[:20],
            "estimated_dates": sum(1 for o in mine if sent[o.id][1] == "order date"),
        })
    suppliers.sort(key=lambda s: (-s["orders_sent"], s["name"].lower()))
    return {
        "from_date": start.isoformat(), "to_date": end.isoformat(), "enough_orders": ENOUGH,
        "suppliers": suppliers,
    }


async def product_lead_days(db: AsyncSession, tenant_id: str, *, as_of: datetime | None = None) -> dict[str, int]:
    """Typical days to arrive, per product, from the supplier it is usually ordered from.

    Only where that supplier has at least ``ENOUGH`` measured deliveries of the product, with a
    sending date that was actually recorded. Products without that keep the system default.
    """
    zone = await _zone(db, tenant_id)
    since = (as_of or datetime.utcnow()) - timedelta(days=DEFAULT_PERIOD_DAYS)
    orders = await _orders(db, tenant_id)
    sent = await _sent_times(db, tenant_id, orders)
    orders = [o for o in orders if sent[o.id][0] >= since]
    items, receipts, got = await _lines(db, tenant_id, [o.id for o in orders])
    by_id = {o.id: o for o in orders}
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    days: dict[tuple[str, str], list[int]] = defaultdict(list)
    for item in items:
        order = by_id[item.purchase_order_id]
        counts[item.product_id][order.supplier_id] += 1
        arrived = got.get(item.id)
        if arrived and arrived[0] > 0 and sent[order.id][1] in RELIABLE_SOURCES:
            lead = (_local(arrived[3], zone) - _local(sent[order.id][0], zone)).days
            days[(item.product_id, order.supplier_id)].append(max(lead, 0))
    out = {}
    for product_id, suppliers in counts.items():
        usual = max(sorted(suppliers), key=lambda s: suppliers[s])
        measured = days.get((product_id, usual), [])
        if len(measured) >= ENOUGH:
            out[product_id] = max(int(round(median(measured))), 1)
    return out
