"""Cost / profit centres and account budgets.

A centre is only a tag on journal lines; it never changes balances. Reports read posted journal
lines, so they always agree with the books. A budget row with no centre covers the whole company.
Budgets exist for income and expense accounts only.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.honesty import money_json, require_honest_narrative

CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,29}$")
PNL_TYPES = ("income", "expense")


def serialize(row: m.CostCentre) -> dict:
    return {"id": row.id, "code": row.code, "name": row.name, "kind": row.kind, "is_active": bool(row.is_active)}


async def get(db: AsyncSession, tenant_id: str, centre_id: str) -> m.CostCentre:
    row = (
        await db.execute(select(m.CostCentre).where(m.CostCentre.id == centre_id, m.CostCentre.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Cost centre not found")
    return row


async def require_active(db: AsyncSession, tenant_id: str, centre_id: str) -> m.CostCentre:
    row = await get(db, tenant_id, centre_id)
    if not row.is_active:
        raise HTTPException(status_code=409, detail="This cost centre is switched off")
    return row


async def create(db: AsyncSession, tenant_id: str, *, code: str, name: str, kind: str) -> m.CostCentre:
    code = (code or "").strip().upper()
    if not CODE_RE.match(code):
        raise HTTPException(status_code=422, detail="Code must be letters, digits, - or _ (up to 30)")
    if (
        await db.execute(select(m.CostCentre.id).where(m.CostCentre.tenant_id == tenant_id, m.CostCentre.code == code))
    ).first():
        raise HTTPException(status_code=409, detail="That code is already used")
    row = m.CostCentre(
        tenant_id=tenant_id, code=code, kind=kind,
        name=require_honest_narrative(name, label="cost centre name", max_length=150),
    )
    db.add(row)
    await db.flush()
    return row


async def update(db: AsyncSession, tenant_id: str, centre_id: str, changes: dict) -> m.CostCentre:
    row = await get(db, tenant_id, centre_id)
    if changes.get("name") is not None:
        row.name = require_honest_narrative(changes["name"], label="cost centre name", max_length=150)
    if changes.get("kind") is not None:
        row.kind = changes["kind"]
    if changes.get("is_active") is not None:
        row.is_active = changes["is_active"]
    await db.flush()
    return row


def _signed(account_type: str, debit, credit) -> float:
    d, c = float(debit or 0), float(credit or 0)
    return d - c if account_type == "expense" else c - d


async def _period_lines(db, tenant_id, start: datetime, end: datetime, *, centre_id: str | None, account_id=None):
    q = (
        select(
            m.JournalEntryLine.account_id,
            m.JournalEntryLine.cost_centre_id,
            func.coalesce(func.sum(m.JournalEntryLine.debit), 0),
            func.coalesce(func.sum(m.JournalEntryLine.credit), 0),
        )
        .join(m.JournalEntry, m.JournalEntry.id == m.JournalEntryLine.journal_entry_id)
        .where(
            m.JournalEntryLine.tenant_id == tenant_id,
            m.JournalEntry.status == "posted",
            m.JournalEntry.entry_date >= start,
            m.JournalEntry.entry_date < end,
        )
        .group_by(m.JournalEntryLine.account_id, m.JournalEntryLine.cost_centre_id)
    )
    if centre_id:
        q = q.where(m.JournalEntryLine.cost_centre_id == centre_id)
    if account_id:
        q = q.where(m.JournalEntryLine.account_id == account_id)
    return (await db.execute(q)).all()


async def summary(db: AsyncSession, tenant_id: str, centre_id: str, *, start: date, end: date) -> dict:
    """Income, expense and result of one centre over [start, end] (inclusive), by account."""
    centre = await get(db, tenant_id, centre_id)
    rows = await _period_lines(
        db, tenant_id, datetime.combine(start, datetime.min.time()),
        datetime.combine(end, datetime.min.time()).replace(hour=23, minute=59, second=59, microsecond=999999),
        centre_id=centre.id,
    )
    accounts = {
        a.id: a
        for a in (await db.execute(select(m.Account).where(m.Account.tenant_id == tenant_id))).scalars()
    }
    lines, income, expense, purchases = [], 0.0, 0.0, 0.0
    for account_id, _cc, debit, credit in rows:
        acc = accounts.get(account_id)
        if acc is not None and acc.code == "1200":
            # Stock bought for this centre: not an expense yet (it is inventory), so shown on its own.
            purchases += float(debit or 0) - float(credit or 0)
            continue
        if acc is None or acc.account_type not in PNL_TYPES:
            continue  # only income and expense accounts belong in a centre's result
        amount = _signed(acc.account_type, debit, credit)
        if acc.account_type == "income":
            income += amount
        else:
            expense += amount
        lines.append({"account_id": acc.id, "code": acc.code, "name": acc.name, "type": acc.account_type,
                      "amount": money_json(round(amount, 2))})
    lines.sort(key=lambda x: (x["type"], x["code"]))
    return {
        "cost_centre": serialize(centre),
        "from": start.isoformat(),
        "to": end.isoformat(),
        "income": money_json(round(income, 2)),
        "expense": money_json(round(expense, 2)),
        "result": money_json(round(income - expense, 2)),
        "purchases": money_json(round(purchases, 2)),
        "lines": lines,
    }


def _clean_monthly(values: list) -> list[float]:
    if len(values) != 12:
        raise HTTPException(status_code=422, detail="Give 12 monthly amounts, January first")
    out = []
    for v in values:
        try:
            x = float(v)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="Monthly amounts must be numbers")
        if x != x or x in (float("inf"), float("-inf")) or x < 0 or x > 1e12:
            raise HTTPException(status_code=422, detail="Monthly amounts must be between 0 and 1,000,000,000,000")
        out.append(round(x, 2))
    return out


async def save_budget(
    db: AsyncSession, tenant_id: str, *, year: int, account_id: str, cost_centre_id: str | None,
    monthly: list, user_id: str | None,
) -> m.AccountBudget:
    acc = (
        await db.execute(select(m.Account).where(m.Account.id == account_id, m.Account.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if acc is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if acc.account_type not in PNL_TYPES:
        raise HTTPException(status_code=422, detail="Budgets are for income and expense accounts")
    if cost_centre_id:
        await require_active(db, tenant_id, cost_centre_id)
    values = _clean_monthly(monthly)
    q = select(m.AccountBudget).where(
        m.AccountBudget.tenant_id == tenant_id, m.AccountBudget.year == year, m.AccountBudget.account_id == account_id
    )
    q = q.where(m.AccountBudget.cost_centre_id == cost_centre_id) if cost_centre_id else q.where(m.AccountBudget.cost_centre_id.is_(None))
    row = (await db.execute(q)).scalar_one_or_none()
    if row is None:
        row = m.AccountBudget(tenant_id=tenant_id, year=year, account_id=account_id, cost_centre_id=cost_centre_id)
        db.add(row)
    row.monthly = values
    row.created_by = user_id
    row.updated_at = datetime.utcnow()
    await db.flush()
    return row


async def delete_budget(db: AsyncSession, tenant_id: str, budget_id: str) -> None:
    row = (
        await db.execute(select(m.AccountBudget).where(m.AccountBudget.id == budget_id, m.AccountBudget.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Budget not found")
    await db.delete(row)
    await db.flush()


async def list_budgets(db: AsyncSession, tenant_id: str, year: int) -> list[dict]:
    rows = (
        await db.execute(
            select(m.AccountBudget, m.Account)
            .join(m.Account, m.Account.id == m.AccountBudget.account_id)
            .where(m.AccountBudget.tenant_id == tenant_id, m.AccountBudget.year == year)
            .order_by(m.Account.code)
        )
    ).all()
    return [
        {"id": b.id, "year": b.year, "account_id": a.id, "account_code": a.code, "account_name": a.name,
         "cost_centre_id": b.cost_centre_id, "monthly": [money_json(x) for x in (b.monthly or [])],
         "annual": money_json(round(sum(float(x) for x in (b.monthly or [])), 2))}
        for b, a in rows
    ]


async def budget_vs_actual(
    db: AsyncSession, tenant_id: str, *, year: int, through_month: int, cost_centre_id: str | None = None
) -> dict:
    """Year-to-date budget against posted actuals. Variance is positive when the result is better
    than budget: under budget for an expense, over budget for income. This is actual bookkeeping,
    not a forecast."""
    start = datetime(year, 1, 1)
    end = datetime(year + 1, 1, 1) if through_month == 12 else datetime(year, through_month + 1, 1)
    q = (
        select(m.AccountBudget, m.Account)
        .join(m.Account, m.Account.id == m.AccountBudget.account_id)
        .where(m.AccountBudget.tenant_id == tenant_id, m.AccountBudget.year == year)
        .order_by(m.Account.account_type, m.Account.code)
    )
    if cost_centre_id:
        await get(db, tenant_id, cost_centre_id)
        q = q.where(m.AccountBudget.cost_centre_id == cost_centre_id)
    items, totals = [], {t: {"budget": 0.0, "actual": 0.0} for t in PNL_TYPES}
    for budget, acc in (await db.execute(q)).all():
        rows = await _period_lines(
            db, tenant_id, start, end, centre_id=budget.cost_centre_id, account_id=acc.id
        )
        actual = round(sum(_signed(acc.account_type, d, c) for _a, _cc, d, c in rows), 2)
        planned = round(sum(float(x) for x in (budget.monthly or [])[:through_month]), 2)
        variance = round(planned - actual if acc.account_type == "expense" else actual - planned, 2)
        totals[acc.account_type]["budget"] += planned
        totals[acc.account_type]["actual"] += actual
        items.append(
            {
                "budget_id": budget.id,
                "account_id": acc.id,
                "account_code": acc.code,
                "account_name": acc.name,
                "type": acc.account_type,
                "cost_centre_id": budget.cost_centre_id,
                "budget_ytd": money_json(planned),
                "actual_ytd": money_json(actual),
                "variance": money_json(variance),
                "variance_pct": money_json(round(variance / planned * 100, 1)) if planned else None,
                "annual_budget": money_json(round(sum(float(x) for x in (budget.monthly or [])), 2)),
            }
        )
    return {
        "year": year,
        "through_month": through_month,
        "cost_centre_id": cost_centre_id,
        "items": items,
        "totals": {t: {k: money_json(round(v, 2)) for k, v in vals.items()} for t, vals in totals.items()},
    }
