"""Read-only checks that a company's books and stock still agree, and tracing a record to its entries.

Nothing here repairs anything. A finding is something for an accountant to look at.

Covered: the shared ledger, and the shared documents that post into it (sales and purchase invoices,
payments, returns, expenses, POS sales). Desks with their own tables (restaurant, bakery, hotel,
gym, FMCG, HRM) are covered by the ledger checks but not yet by the "document without an entry" check.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import idempotency
from app import models as m
from app.honesty import money_json

CENT = Decimal("0.01")
SHOW = 25
ERROR = "error"
WARNING = "warning"
POSTED = "posted"

# source type -> (model, number field)
SOURCES: dict[str, tuple[type, str]] = {
    "sales_invoice": (m.SalesInvoice, "invoice_number"),
    "customer_payment": (m.CustomerPayment, "payment_number"),
    "sales_return": (m.SalesReturn, "return_number"),
    "purchase_invoice": (m.PurchaseInvoice, "invoice_number"),
    "supplier_payment": (m.SupplierPayment, "payment_number"),
    "purchase_return": (m.PurchaseReturn, "return_number"),
    "grn": (m.GoodsReceipt, "grn_number"),
    "expense": (m.Expense, "reference"),
    "pos_sale": (m.Transaction, "reference"),
    "cash_transfer": (m.CashTransfer, "reference"),
}

# These post exactly one live entry per document.
SINGLE_POSTING = (
    "sales_invoice", "customer_payment", "sales_return", "purchase_invoice",
    "supplier_payment", "purchase_return", "grn", "expense", "pos_sale",
)

# Journal source types that belong to the same document, for tracing.
RELATED_TYPES: dict[str, tuple[str, ...]] = {
    "sales_return": ("sales_return", "sales_return_refund"),
    "purchase_invoice": ("purchase_invoice", "purchase_invoice_cancel"),
}


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _finding(code: str, severity: str, title: str, items: list[dict], advice: str) -> dict:
    return {
        "code": code, "severity": severity, "title": title, "advice": advice,
        "count": len(items), "items": items[:SHOW],
    }


async def _unbalanced_entries(db: AsyncSession, tenant_id: str) -> list[dict]:
    lines = (
        select(
            m.JournalEntryLine.journal_entry_id.label("entry_id"),
            func.sum(m.JournalEntryLine.debit).label("debit"),
            func.sum(m.JournalEntryLine.credit).label("credit"),
        )
        .where(m.JournalEntryLine.tenant_id == tenant_id)
        .group_by(m.JournalEntryLine.journal_entry_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(m.JournalEntry, lines.c.debit, lines.c.credit)
            .outerjoin(lines, lines.c.entry_id == m.JournalEntry.id)
            .where(m.JournalEntry.tenant_id == tenant_id, m.JournalEntry.status == POSTED)
        )
    ).all()
    out = []
    for entry, debit, credit in rows:
        d, c = _dec(debit), _dec(credit)
        problem = None
        if debit is None:
            problem = "has no lines"
        elif abs(d - c) > CENT:
            problem = f"debits {d} do not equal credits {c}"
        elif abs(_dec(entry.total_debit) - d) > CENT or abs(_dec(entry.total_credit) - c) > CENT:
            problem = "header totals do not match its lines"
        if problem:
            out.append({"id": entry.id, "label": entry.entry_number, "detail": problem,
                        "source_type": entry.source_type, "source_id": entry.source_id})
    return out


async def _account_drift(db: AsyncSession, tenant_id: str) -> list[dict]:
    sums = {
        row.account_id: (_dec(row.debit), _dec(row.credit))
        for row in (
            await db.execute(
                select(
                    m.JournalEntryLine.account_id,
                    func.sum(m.JournalEntryLine.debit).label("debit"),
                    func.sum(m.JournalEntryLine.credit).label("credit"),
                )
                .join(m.JournalEntry, m.JournalEntry.id == m.JournalEntryLine.journal_entry_id)
                .where(m.JournalEntry.tenant_id == tenant_id, m.JournalEntry.status == POSTED)
                .group_by(m.JournalEntryLine.account_id)
            )
        ).all()
    }
    accounts = (
        await db.execute(select(m.Account).where(m.Account.tenant_id == tenant_id).order_by(m.Account.code))
    ).scalars().all()
    out = []
    for acct in accounts:
        debit, credit = sums.get(acct.id, (Decimal(0), Decimal(0)))
        movement = debit - credit if acct.account_type in ("asset", "expense") else credit - debit
        expected = _dec(acct.opening_balance) + movement
        if abs(_dec(acct.balance) - expected) > CENT:
            out.append({"id": acct.id, "label": f"{acct.code} {acct.name}",
                        "detail": f"stored balance {_dec(acct.balance)}, entries give {expected}"})
    return out


async def _duplicate_postings(db: AsyncSession, tenant_id: str) -> list[dict]:
    rows = (
        await db.execute(
            select(m.JournalEntry.source_type, m.JournalEntry.source_id, func.count().label("n"))
            .where(
                m.JournalEntry.tenant_id == tenant_id,
                m.JournalEntry.status == POSTED,
                m.JournalEntry.source_id.is_not(None),
                m.JournalEntry.source_type.in_(SINGLE_POSTING),
            )
            .group_by(m.JournalEntry.source_type, m.JournalEntry.source_id)
            .having(func.count() > 1)
        )
    ).all()
    return [
        {"id": r.source_id, "label": r.source_type, "detail": f"{r.n} live entries for one document",
         "source_type": r.source_type, "source_id": r.source_id}
        for r in rows
    ]


async def _without_entry(db: AsyncSession, tenant_id: str, source_type: str, *where) -> list:
    model = SOURCES[source_type][0]
    booked = exists().where(
        m.JournalEntry.tenant_id == tenant_id,
        m.JournalEntry.status == POSTED,
        m.JournalEntry.source_type == source_type,
        m.JournalEntry.source_id == model.id,
    )
    return list(
        (await db.execute(select(model).where(model.tenant_id == tenant_id, ~booked, *where))).scalars().all()
    )


async def _booked_elsewhere(db: AsyncSession, tenant_id: str, invoices: list) -> set[str]:
    """Invoices whose money was booked by another document: a POS on-account sale or a hotel bill."""
    if not invoices:
        return set()
    ids = [i.id for i in invoices]
    found: set[str] = set(
        (
            await db.execute(
                select(m.HotelFolio.sales_invoice_id).where(
                    m.HotelFolio.tenant_id == tenant_id, m.HotelFolio.sales_invoice_id.in_(ids)
                )
            )
        ).scalars().all()
    )
    refs = [i.notes[4:] for i in invoices if (i.notes or "").startswith("POS ")]
    if refs:
        sales = (
            await db.execute(
                select(m.Transaction).where(
                    m.Transaction.tenant_id == tenant_id,
                    m.Transaction.tx_type == "pos_sale",
                    m.Transaction.reference.in_(refs),
                )
            )
        ).scalars().all()
        found.update((s.payload or {}).get("sales_invoice_id") for s in sales)
    return found


async def _missing_postings(db: AsyncSession, tenant_id: str) -> list[dict]:
    wanted: list[tuple[str, list]] = [
        ("sales_invoice", [m.SalesInvoice.status.in_(("posted", "sent", "partial", "paid", "overdue")),
                           m.SalesInvoice.total_amount > 0]),
        ("customer_payment", [m.CustomerPayment.amount > 0]),
        ("sales_return", [m.SalesReturn.status == POSTED, m.SalesReturn.total_amount > 0]),
        # A bill raised from goods received is booked on the receipt, not again on the bill.
        ("purchase_invoice", [m.PurchaseInvoice.status.in_(("unpaid", "partial", "paid", "overdue")),
                              m.PurchaseInvoice.goods_receipt_id.is_(None),
                              m.PurchaseInvoice.total_amount > 0]),
        ("supplier_payment", [m.SupplierPayment.amount > 0]),
        ("purchase_return", [m.PurchaseReturn.status == POSTED, m.PurchaseReturn.total_amount > 0]),
        ("expense", [m.Expense.status == "approved", m.Expense.amount > 0]),
        ("pos_sale", [m.Transaction.tx_type == "pos_sale", m.Transaction.status == "completed",
                      m.Transaction.total > 0]),
    ]
    out: list[dict] = []
    for source_type, where in wanted:
        rows = await _without_entry(db, tenant_id, source_type, *where)
        if source_type == "sales_invoice":
            elsewhere = await _booked_elsewhere(db, tenant_id, rows)
            rows = [r for r in rows if r.id not in elsewhere]
        number = SOURCES[source_type][1]
        out.extend(
            {"id": r.id, "label": getattr(r, number, None) or r.id[:8],
             "detail": f"{source_type.replace('_', ' ')} has no live ledger entry",
             "source_type": source_type, "source_id": r.id}
            for r in rows
        )
    return out


async def _orphan_entries(db: AsyncSession, tenant_id: str) -> list[dict]:
    out: list[dict] = []
    for source_type in SINGLE_POSTING:
        model = SOURCES[source_type][0]
        present = exists().where(model.tenant_id == tenant_id, model.id == m.JournalEntry.source_id)
        rows = (
            await db.execute(
                select(m.JournalEntry).where(
                    m.JournalEntry.tenant_id == tenant_id,
                    m.JournalEntry.status == POSTED,
                    m.JournalEntry.source_type == source_type,
                    m.JournalEntry.source_id.is_not(None),
                    ~present,
                )
            )
        ).scalars().all()
        out.extend(
            {"id": e.id, "label": e.entry_number,
             "detail": f"points at a {source_type.replace('_', ' ')} that no longer exists",
             "source_type": source_type, "source_id": e.source_id}
            for e in rows
        )
    return out


async def _negative_stock(db: AsyncSession, tenant_id: str) -> list[dict]:
    products = (
        await db.execute(select(m.Product).where(m.Product.tenant_id == tenant_id, m.Product.stock_qty < 0))
    ).scalars().all()
    out = [{"id": p.id, "label": p.name, "detail": f"company stock is {money_json(p.stock_qty):g}"} for p in products]
    bins = (
        await db.execute(
            select(m.WarehouseStock, m.Product.name)
            .join(m.Product, m.Product.id == m.WarehouseStock.product_id)
            .where(m.WarehouseStock.tenant_id == tenant_id, m.WarehouseStock.quantity < 0)
        )
    ).all()
    out.extend(
        {"id": row.id, "label": name, "detail": f"a warehouse holds {money_json(row.quantity):g}"}
        for row, name in bins
    )
    lots = (
        await db.execute(
            select(m.ProductBatch).where(m.ProductBatch.tenant_id == tenant_id, m.ProductBatch.quantity < 0)
        )
    ).scalars().all()
    out.extend(
        {"id": b.id, "label": b.batch_number, "detail": f"lot quantity is {money_json(b.quantity):g}"}
        for b in lots
    )
    return out


async def _unconfirmed_requests(db: AsyncSession, tenant_id: str) -> list[dict]:
    stale = datetime.utcnow() - timedelta(minutes=10)
    rows = (
        await db.execute(
            select(m.IdempotencyRecord)
            .where(
                m.IdempotencyRecord.tenant_id == tenant_id,
                (m.IdempotencyRecord.status == idempotency.UNCONFIRMED)
                | ((m.IdempotencyRecord.status == idempotency.PENDING) & (m.IdempotencyRecord.created_at < stale)),
                m.IdempotencyRecord.created_at > datetime.utcnow() - timedelta(days=idempotency.KEEP_DAYS),
            )
            .order_by(m.IdempotencyRecord.created_at.desc())
        )
    ).scalars().all()
    return [
        {"id": r.id, "label": r.route,
         "detail": f"attempt on {r.created_at:%Y-%m-%d %H:%M} UTC did not report a result; check it saved once"}
        for r in rows
    ]


async def run_checks(db: AsyncSession, tenant_id: str, *, include_audit_chain: bool = True) -> dict:
    findings: list[dict] = []

    async def add(code, severity, title, check, advice):
        items = await check(db, tenant_id)
        if items:
            findings.append(_finding(code, severity, title, items, advice))

    await add("unbalanced_entries", ERROR, "Ledger entries that do not balance", _unbalanced_entries,
              "Do not edit totals by hand. Ask your accountant to reverse and re-enter the entry.")
    await add("account_drift", ERROR, "Account balances that differ from their entries", _account_drift,
              "A balance changed without an entry. Keep a backup and contact support.")
    await add("duplicate_postings", ERROR, "Documents booked more than once", _duplicate_postings,
              "Check the document, then unpost or reverse the extra entry.")
    await add("missing_postings", ERROR, "Documents with no ledger entry", _missing_postings,
              "Open the document and confirm it should be in the books.")
    await add("orphan_entries", WARNING, "Entries whose document is gone", _orphan_entries,
              "Confirm why the document was removed.")
    await add("negative_stock", WARNING, "Stock below zero", _negative_stock,
              "Count the item and post a stock adjustment with its reason.")
    await add("unconfirmed_requests", WARNING, "Saves that did not confirm", _unconfirmed_requests,
              "Look for the payment or movement before entering it again.")

    chain = None
    if include_audit_chain:
        chain = await audit_svc.verify_chain(db, tenant_id)
        if not chain["valid"]:
            findings.append(_finding(
                "audit_chain", ERROR, "Audit history does not verify",
                [{"id": chain["broken_at"], "label": chain.get("action") or "audit entry",
                  "detail": "this entry or the one before it was changed or removed"}],
                "Treat as serious: keep the database as it is and investigate.",
            ))

    errors = sum(1 for f in findings if f["severity"] == ERROR)
    return {
        "checked_at": datetime.utcnow(),
        "ok": not findings,
        "errors": errors,
        "warnings": len(findings) - errors,
        "audit_entries_checked": chain["checked"] if chain else 0,
        "findings": findings,
    }


async def trace(db: AsyncSession, tenant_id: str, source_type: str, source_id: str) -> dict:
    """From a document to its ledger entries, stock movements and history."""
    if source_type not in SOURCES:
        raise HTTPException(status_code=422, detail=f"source_type must be one of {sorted(SOURCES)}")
    model, number = SOURCES[source_type]
    doc = (
        await db.execute(select(model).where(model.id == source_id, model.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    types = RELATED_TYPES.get(source_type, (source_type,))
    entries = (
        await db.execute(
            select(m.JournalEntry)
            .where(
                m.JournalEntry.tenant_id == tenant_id,
                m.JournalEntry.source_id == source_id,
                m.JournalEntry.source_type.in_(types),
            )
            .order_by(m.JournalEntry.created_at)
        )
    ).scalars().all()
    lines_by_entry: dict[str, list[dict]] = {}
    if entries:
        rows = (
            await db.execute(
                select(m.JournalEntryLine, m.Account.code, m.Account.name)
                .join(m.Account, m.Account.id == m.JournalEntryLine.account_id)
                .where(
                    m.JournalEntryLine.tenant_id == tenant_id,
                    m.JournalEntryLine.journal_entry_id.in_([e.id for e in entries]),
                )
            )
        ).all()
        for line, code, name in rows:
            lines_by_entry.setdefault(line.journal_entry_id, []).append(
                {"account_code": code, "account_name": name,
                 "debit": money_json(line.debit), "credit": money_json(line.credit)}
            )

    movements = (
        await db.execute(
            select(m.StockMovement, m.Product.name)
            .join(m.Product, m.Product.id == m.StockMovement.product_id)
            .where(m.StockMovement.tenant_id == tenant_id, m.StockMovement.reference_id == source_id)
            .order_by(m.StockMovement.created_at)
        )
    ).all()
    history = (
        await db.execute(
            select(m.AuditLog)
            .where(m.AuditLog.tenant_id == tenant_id, m.AuditLog.entity_id == source_id)
            .order_by(m.AuditLog.created_at)
            .limit(100)
        )
    ).scalars().all()

    return {
        "source_type": source_type,
        "source_id": source_id,
        "number": getattr(doc, number, None),
        "status": getattr(doc, "status", None),
        "entries": [
            {"id": e.id, "entry_number": e.entry_number, "entry_date": e.entry_date, "status": e.status,
             "source_type": e.source_type, "description": e.description,
             "total": money_json(e.total_debit), "lines": lines_by_entry.get(e.id, [])}
            for e in entries
        ],
        "stock_movements": [
            {"product": name, "movement_type": mv.movement_type, "quantity": money_json(mv.quantity),
             "at": mv.created_at}
            for mv, name in movements
        ],
        "history": [
            {"action": h.action, "user_id": h.user_id, "at": h.created_at} for h in history
        ],
    }


async def nightly(db: AsyncSession, tenant_id: str) -> dict:
    """Run the checks, tell the company about errors (once per distinct set), tidy old retry keys."""
    from app import notifications as notifications_svc

    report = await run_checks(db, tenant_id)
    purged = await idempotency.purge_old(db, tenant_id)
    notified = False
    errors = [f for f in report["findings"] if f["severity"] == ERROR]
    if errors:
        summary = "; ".join(f"{f['title']}: {f['count']}" for f in errors)
        title = "Books health check found problems"
        message = f"{summary}. Open Accounting, Books health, for the list."
        recent = (
            await db.execute(
                select(m.Notification.id).where(
                    m.Notification.tenant_id == tenant_id,
                    m.Notification.title == title,
                    m.Notification.message == message,
                    m.Notification.created_at > datetime.utcnow() - timedelta(days=7),
                ).limit(1)
            )
        ).first()
        if recent is None:
            # Only the people responsible for the books are told, not every member of staff.
            readers = (
                await db.execute(
                    select(m.User.id).where(
                        m.User.tenant_id == tenant_id, m.User.is_active.is_(True),
                        m.User.role.in_(("company_admin", "super_admin", "accountant")),
                    )
                )
            ).scalars().all()
            for user_id in readers:
                await notifications_svc.create_notification(
                    db, tenant_id=tenant_id, user_id=user_id, category="system", title=title, message=message,
                )
                notified = True
    return {"errors": report["errors"], "warnings": report["warnings"], "notified": notified, "purged": purged}
