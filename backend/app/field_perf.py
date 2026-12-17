"""Targets, performance, the marketer's dashboard and the owner's overview.

Ranking weighs outcomes, not footsteps: a visit whose location cannot support it earns nothing,
and a conversion counts far more than a visit.
"""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import field_leads as leads
from app import field_visits as visits_svc
from app import models as m
from app.field_accounts import territory_ids_of, territory_names
from app.field_core import (
    DOUBT_FLAGS,
    INTERESTED,
    QUALIFIED,
    STATUSES,
    audit,
    day_bounds,
    get_settings,
    iso,
    local_day,
    marketer_rows,
    notify_user,
    require_marketer,
    user_names,
    utcnow,
)
from app.honesty import money_json

WEIGHTS = {"verified_visits": 1, "registrations": 2, "qualified_leads": 5, "demos_completed": 8, "conversions": 30}
METRICS = {
    "visits": "Business visits",
    "registrations": "Business registrations",
    "qualified_leads": "Qualified leads",
    "demos": "Demonstrations completed",
    "conversions": "Customer conversions",
    "revenue": "Revenue generated",
}
PERIODS = ("daily", "weekly", "monthly")
_COUNTS = (
    "visits",
    "verified_visits",
    "businesses_visited",
    "registrations",
    "qualified_leads",
    "demos_scheduled",
    "demos_completed",
    "demos_successful",
    "follow_ups_due",
    "follow_ups_done",
    "registered_now_converted",
    "conversions",
)


def _pct(part: float, whole: float) -> float | None:
    return money_json(round(part / whole * 100, 1)) if whole else None


def month_start(day: date) -> date:
    return day.replace(day=1)


def _months_back(day: date, n: int) -> date:
    """First day of the month `n` months before `day` (a negative `n` looks forward)."""
    year, month = divmod(day.year * 12 + day.month - 1 - n, 12)
    return date(year, month + 1, 1)


def period_range(period: str, today: date) -> tuple[date, date]:
    if period == "daily":
        return today, today
    if period == "weekly":
        start = today - timedelta(days=today.weekday())
        return start, start + timedelta(days=6)
    nxt = _months_back(today, -1)
    return month_start(today), nxt - timedelta(days=1)


async def measure(db: AsyncSession, tenant_id: str, start: date, end: date, *, user_ids: list[str], territory_id: str | None = None) -> dict[str, dict]:
    """Counts per marketer between two local days, optionally only for one territory's businesses."""
    settings = await get_settings(db, tenant_id)
    since, until = day_bounds(settings, start, end)
    out = {u: {**{k: 0 for k in _COUNTS}, "revenue": 0.0, "_seen": set()} for u in user_ids}
    if not user_ids:
        return out

    def scoped(stmt, link):
        if territory_id:
            stmt = stmt.join(m.MktProspect, m.MktProspect.id == link).where(m.MktProspect.territory_id == territory_id)
        return stmt

    rows = await db.execute(
        scoped(
            select(m.MktVisit.user_id, m.MktVisit.prospect_id, m.MktVisit.flags, m.MktVisit.checked_out_at).where(
                m.MktVisit.tenant_id == tenant_id, m.MktVisit.user_id.in_(user_ids), m.MktVisit.checked_in_at >= since, m.MktVisit.checked_in_at < until
            ),
            m.MktVisit.prospect_id,
        )
    )
    for user, prospect, flags, left in rows.all():
        if left is None:
            continue
        mine = out[user]
        mine["visits"] += 1
        mine["_seen"].add(prospect)
        if not DOUBT_FLAGS.intersection(flags or []) and "very_short" not in (flags or []):
            mine["verified_visits"] += 1

    stmt = select(m.MktProspect.registered_by, m.MktProspect.status).where(
        m.MktProspect.tenant_id == tenant_id, m.MktProspect.registered_by.in_(user_ids), m.MktProspect.created_at >= since, m.MktProspect.created_at < until
    )
    if territory_id:
        stmt = stmt.where(m.MktProspect.territory_id == territory_id)
    for user, status in (await db.execute(stmt)).all():
        out[user]["registrations"] += 1
        if status == "converted":
            out[user]["registered_now_converted"] += 1

    # A lead qualifies once: the first time it ever reached a qualified status.
    first: dict[str, tuple] = {}
    for prospect, user, at in (
        await db.execute(
            scoped(
                select(m.MktEvent.prospect_id, m.MktEvent.marketer_id, m.MktEvent.at).where(
                    m.MktEvent.tenant_id == tenant_id, m.MktEvent.kind == "status_change", m.MktEvent.to_value.in_(sorted(QUALIFIED - {"converted"})), m.MktEvent.at < until
                ),
                m.MktEvent.prospect_id,
            ).order_by(m.MktEvent.at)
        )
    ).all():
        first.setdefault(prospect, (user, at))
    for user, at in first.values():
        if user in out and at >= since:
            out[user]["qualified_leads"] += 1

    now = utcnow()
    tasks = await db.execute(
        scoped(
            select(m.MktTask, m.MktTask.prospect_id).where(m.MktTask.tenant_id == tenant_id, m.MktTask.assigned_to.in_(user_ids), m.MktTask.kind.in_(("demo", "follow_up"))),
            m.MktTask.prospect_id,
        )
    )
    demo_prospects: dict[str, set[str]] = {}
    for task, prospect in tasks.all():
        mine = out[task.assigned_to]
        if task.kind == "demo":
            if since <= task.created_at < until:
                mine["demos_scheduled"] += 1
            if task.status == "done" and task.completed_at and since <= task.completed_at < until:
                mine["demos_completed"] += 1
                demo_prospects.setdefault(task.assigned_to, set()).add(prospect)
        elif task.status != "cancelled" and since <= task.due_at < until and (task.due_at <= now or task.status == "done"):
            mine["follow_ups_due"] += 1
            if task.status == "done":
                mine["follow_ups_done"] += 1
    wanted = sorted(set().union(*demo_prospects.values())) if demo_prospects else []
    if wanted:
        advanced = set(
            (await db.execute(select(m.MktProspect.id).where(m.MktProspect.id.in_(wanted), m.MktProspect.status.in_(("proposal_sent", "negotiation", "converted"))))).scalars()
        )
        for user, seen in demo_prospects.items():
            out[user]["demos_successful"] = len(seen & advanced)

    stmt = select(m.MktConversion.converted_by, m.MktConversion.value).where(
        m.MktConversion.tenant_id == tenant_id, m.MktConversion.converted_by.in_(user_ids), m.MktConversion.converted_on >= start, m.MktConversion.converted_on <= end
    )
    for user, value in (await db.execute(scoped(stmt, m.MktConversion.prospect_id))).all():
        out[user]["conversions"] += 1
        out[user]["revenue"] += money_json(value)
    return out


def finish(raw: dict) -> dict:
    row = {k: v for k, v in raw.items() if k != "_seen"}
    row["businesses_visited"] = len(raw.get("_seen", ()))
    row["revenue"] = money_json(round(row["revenue"], 2))
    # Of the leads this person registered in the period, how many are paying customers now.
    row["conversion_rate"] = _pct(row["registered_now_converted"], row["registrations"])
    row["demo_success_rate"] = _pct(min(row["demos_successful"], row["demos_completed"]), row["demos_completed"])
    row["follow_up_rate"] = _pct(row["follow_ups_done"], row["follow_ups_due"])
    row["lead_quality_rate"] = _pct(min(row["qualified_leads"], row["registrations"]), row["registrations"])
    row["score"] = sum(row[key] * weight for key, weight in WEIGHTS.items())
    return row


def total(rows: list[dict]) -> dict:
    raw = {**{k: sum(r[k] for r in rows) for k in _COUNTS}, "revenue": sum(r["revenue"] for r in rows)}
    seen = raw["businesses_visited"]
    out = finish(raw)
    out["businesses_visited"] = seen
    return out


async def performance(db: AsyncSession, tenant_id: str, *, start: date, end: date, user_id: str | None = None, territory_id: str | None = None) -> dict:
    if end < start:
        raise HTTPException(status_code=422, detail="The end date is before the start date")
    if (end - start).days > 731:
        raise HTTPException(status_code=422, detail="Choose two years or less")
    people = [(p, u) for p, u in await marketer_rows(db, tenant_id) if not user_id or u.id == user_id]
    memberships = await territory_ids_of(db, tenant_id)
    names = await territory_names(db, tenant_id)
    counted = await measure(db, tenant_id, start, end, user_ids=[u.id for _p, u in people], territory_id=territory_id)
    rows = []
    for profile, user in people:
        row = finish(counted[user.id])
        busy = any(row[k] for k in _COUNTS)
        in_territory = not territory_id or territory_id in memberships.get(user.id, [])
        if not busy and (not user.is_active or not in_territory):
            continue
        rows.append({"user_id": user.id, "name": user.full_name, "code": profile.code, "is_active": bool(user.is_active), "territories": [names[i] for i in memberships.get(user.id, []) if i in names], **row})
    rows.sort(key=lambda r: (-r["score"], -r["conversions"], r["name"]))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    return {"from": start.isoformat(), "to": end.isoformat(), "rows": rows, "team": total(rows), "weights": WEIGHTS}


async def by_territory(db: AsyncSession, tenant_id: str, start: date, end: date) -> list[dict]:
    people = await marketer_rows(db, tenant_id)
    ids = [u.id for _p, u in people]
    out = []
    for territory_id, name in sorted((await territory_names(db, tenant_id)).items(), key=lambda kv: kv[1]):
        counted = await measure(db, tenant_id, start, end, user_ids=ids, territory_id=territory_id)
        out.append({"territory_id": territory_id, "name": name, **total([finish(v) for v in counted.values()])})
    return out


async def trend(db: AsyncSession, tenant_id: str, *, user_id: str | None = None, months: int = 6) -> list[dict]:
    settings = await get_settings(db, tenant_id)
    today = local_day(settings)
    ids = [user_id] if user_id else [u.id for _p, u in await marketer_rows(db, tenant_id)]
    out = []
    for back in range(months - 1, -1, -1):
        start = _months_back(today, back)
        end = _months_back(today, back - 1) - timedelta(days=1)
        counted = await measure(db, tenant_id, start, end, user_ids=ids)
        row = total([finish(v) for v in counted.values()])
        out.append({"month": start.strftime("%Y-%m"), "label": start.strftime("%b %Y"), **{k: row[k] for k in ("verified_visits", "visits", "registrations", "qualified_leads", "demos_completed", "conversions", "revenue")}})
    return out


# --- targets ------------------------------------------------------------------------------


def _target_value(counts: dict, metric: str) -> float:
    return counts[{"demos": "demos_completed"}.get(metric, metric)]


async def target_progress(db: AsyncSession, tenant_id: str, *, user_id: str | None = None) -> list[dict]:
    settings = await get_settings(db, tenant_id)
    today = local_day(settings)
    stmt = select(m.MktTarget).where(m.MktTarget.tenant_id == tenant_id)
    if user_id:
        stmt = stmt.where(m.MktTarget.user_id == user_id)
    targets = (await db.execute(stmt)).scalars().all()
    names = await user_names(db, tenant_id, [t.user_id for t in targets])
    out = []
    for period in PERIODS:
        wanted = [t for t in targets if t.period == period]
        if not wanted:
            continue
        start, end = period_range(period, today)
        counted = await measure(db, tenant_id, start, end, user_ids=sorted({t.user_id for t in wanted}))
        for t in wanted:
            actual = _target_value(finish(counted[t.user_id]), t.metric)
            value = money_json(t.value)
            out.append({"id": t.id, "user_id": t.user_id, "name": names.get(t.user_id), "metric": t.metric, "metric_label": METRICS[t.metric], "period": period, "target": value, "actual": money_json(actual), "achievement_pct": _pct(actual, value), "from": start.isoformat(), "to": end.isoformat()})
    out.sort(key=lambda r: (r["name"] or "", PERIODS.index(r["period"]), r["metric"]))
    return out


async def set_targets(db: AsyncSession, tenant_id: str, payload, *, actor_id: str) -> int:
    changed = 0
    for user_id in dict.fromkeys(payload.user_ids):
        await require_marketer(db, tenant_id, user_id)
        row = (
            await db.execute(select(m.MktTarget).where(m.MktTarget.tenant_id == tenant_id, m.MktTarget.user_id == user_id, m.MktTarget.metric == payload.metric, m.MktTarget.period == payload.period))
        ).scalar_one_or_none()
        if row is None:
            row = m.MktTarget(tenant_id=tenant_id, user_id=user_id, metric=payload.metric, period=payload.period, value=payload.value, set_by=actor_id, updated_at=utcnow())
            db.add(row)
        elif money_json(row.value) == money_json(payload.value):
            continue
        row.value, row.set_by, row.updated_at = payload.value, actor_id, utcnow()
        await db.flush()
        changed += 1
        await audit(db, tenant_id, actor_id, "target_set", "mkt_marketer", user_id, {"metric": payload.metric, "period": payload.period, "value": money_json(payload.value)})
        await notify_user(db, tenant_id, user_id, f"New {payload.period} target", f"{METRICS[payload.metric]}: {money_json(payload.value):g} per {payload.period.replace('ly', '').replace('dai', 'day')}.", entity_type="mkt_target", entity_id=row.id)
    return changed


async def delete_target(db: AsyncSession, tenant_id: str, target_id: str, *, actor_id: str) -> None:
    row = await db.get(m.MktTarget, target_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Target not found")
    await db.delete(row)
    await db.flush()
    await audit(db, tenant_id, actor_id, "target_removed", "mkt_marketer", row.user_id, {"metric": row.metric, "period": row.period})


# --- dashboards ----------------------------------------------------------------------------


async def pipeline(db: AsyncSession, tenant_id: str, *, user_id: str | None = None) -> dict[str, int]:
    stmt = select(m.MktProspect.status, func.count()).where(m.MktProspect.tenant_id == tenant_id)
    if user_id:
        stmt = stmt.where(m.MktProspect.assigned_to == user_id)
    found = dict((await db.execute(stmt.group_by(m.MktProspect.status))).all())
    return {s: int(found.get(s, 0)) for s in STATUSES}


async def dashboard(db: AsyncSession, tenant_id: str, user_id: str) -> dict:
    settings = await get_settings(db, tenant_id)
    today = local_day(settings)
    _start, end_of_day = day_bounds(settings, today)
    month = finish((await measure(db, tenant_id, month_start(today), today, user_ids=[user_id]))[user_id])
    plan = await visits_svc.list_plan(db, tenant_id, user_id=user_id, day=today)
    done_today = await visits_svc.list_visits(db, tenant_id, user_id=user_id, start=today, end=today)
    open_tasks = await leads.list_tasks(db, tenant_id, marketer_id=user_id, status="open", kind=None, limit=500)
    due_today = [t for t in open_tasks if t["due_at"] < iso(end_of_day)]
    stages = await pipeline(db, tenant_id, user_id=user_id)
    visited = (await db.execute(select(func.count(func.distinct(m.MktVisit.prospect_id))).where(m.MktVisit.tenant_id == tenant_id, m.MktVisit.user_id == user_id))).scalar_one()
    demos_done = (await db.execute(select(func.count()).select_from(m.MktTask).where(m.MktTask.tenant_id == tenant_id, m.MktTask.completed_by == user_id, m.MktTask.kind == "demo", m.MktTask.status == "done"))).scalar_one()
    converted = (await db.execute(select(func.count()).select_from(m.MktConversion).where(m.MktConversion.tenant_id == tenant_id, m.MktConversion.converted_by == user_id))).scalar_one()
    targets = await target_progress(db, tenant_id, user_id=user_id)
    monthly = [t["achievement_pct"] for t in targets if t["period"] == "monthly" and t["achievement_pct"] is not None]
    report = (await db.execute(select(m.MktReport.status).where(m.MktReport.tenant_id == tenant_id, m.MktReport.user_id == user_id, m.MktReport.report_date == today))).scalar_one_or_none()
    due = await visits_svc.report_due(db, settings, tenant_id, user_id)
    current = await visits_svc.open_visit(db, tenant_id, user_id)
    duty = await visits_svc.open_attendance(db, tenant_id, user_id)
    house = await db.get(m.Tenant, tenant_id)
    return {
        "date": today.isoformat(),
        "currency": (house.currency if house else None) or "GHS",
        "stats": {
            "scheduled_today": len(plan),
            "completed_today": sum(1 for v in done_today if v["checked_out_at"]),
            "pending_today": sum(1 for p in plan if p["status"] == "planned"),
            "businesses_visited": int(visited),
            "new_leads_month": month["registrations"],
            "interested": sum(stages[s] for s in INTERESTED),
            "demos_scheduled": sum(1 for t in open_tasks if t["kind"] == "demo"),
            "demos_completed": int(demos_done),
            "converted": int(converted),
            "follow_ups_due": sum(1 for t in due_today if t["kind"] == "follow_up"),
            "overdue": sum(1 for t in open_tasks if t["overdue"]),
            "month_conversions": month["conversions"],
            "month_revenue": month["revenue"],
            "month_target_pct": money_json(round(sum(min(p, 100) for p in monthly) / len(monthly), 1)) if monthly else None,
        },
        "plan": plan,
        "visits_today": done_today,
        "tasks_due": due_today[:50],
        "upcoming": [t for t in open_tasks if t["due_at"] >= iso(end_of_day)][:10],
        "pipeline": stages,
        "targets": targets,
        "attendance": visits_svc.serialize_attendance(duty) if duty else None,
        "open_visit": visits_svc.serialize_visit(current, await db.get(m.MktProspect, current.prospect_id)) if current else None,
        "report_today": report,
        "report_due_for": due.isoformat() if due else None,
    }


async def overview(db: AsyncSession, tenant_id: str) -> dict:
    settings = await get_settings(db, tenant_id)
    today = local_day(settings)
    start, end = day_bounds(settings, today)

    async def count(model, *where):
        return int((await db.execute(select(func.count()).select_from(model).where(model.tenant_id == tenant_id, *where))).scalar_one())

    people = await marketer_rows(db, tenant_id)
    month = await performance(db, tenant_id, start=month_start(today), end=today)
    stages = await pipeline(db, tenant_id)
    house = await db.get(m.Tenant, tenant_id)
    return {
        "date": today.isoformat(),
        "currency": (house.currency if house else None) or "GHS",
        "active_marketers": sum(1 for _p, u in people if u.is_active),
        "on_duty": await count(m.MktAttendance, m.MktAttendance.checked_out_at.is_(None)),
        "at_a_business": await count(m.MktVisit, m.MktVisit.checked_out_at.is_(None)),
        "visits_today": await count(m.MktVisit, m.MktVisit.checked_in_at >= start, m.MktVisit.checked_in_at < end),
        "leads_today": await count(m.MktProspect, m.MktProspect.created_at >= start, m.MktProspect.created_at < end),
        "interested": sum(stages[s] for s in INTERESTED),
        "demos_scheduled": await count(m.MktTask, m.MktTask.kind == "demo", m.MktTask.status == "open"),
        "conversions_total": await count(m.MktConversion),
        "conversions_month": month["team"]["conversions"],
        "reports_waiting": await count(m.MktReport, m.MktReport.status == "submitted"),
        "unassigned_leads": await count(m.MktProspect, m.MktProspect.assigned_to.is_(None)),
        "follow_ups_overdue": await count(m.MktTask, m.MktTask.status == "open", m.MktTask.due_at < utcnow()),
        "month": month["team"],
        "leaders": month["rows"][:5],
        "pipeline": stages,
    }


CSV_COLUMNS = (
    ("rank", "Rank"),
    ("code", "Code"),
    ("name", "Marketer"),
    ("visits", "Visits"),
    ("verified_visits", "Verified visits"),
    ("businesses_visited", "Businesses visited"),
    ("registrations", "New leads"),
    ("qualified_leads", "Qualified leads"),
    ("demos_scheduled", "Demos scheduled"),
    ("demos_completed", "Demos completed"),
    ("demo_success_rate", "Demo success %"),
    ("follow_up_rate", "Follow-up completion %"),
    ("conversions", "Conversions"),
    ("conversion_rate", "Conversion rate %"),
    ("revenue", "Subscription value"),
    ("score", "Score"),
)


def to_csv(report: dict) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([label for _key, label in CSV_COLUMNS])
    for row in report["rows"]:
        values = []
        for key, _label in CSV_COLUMNS:
            value = row.get(key)
            text = "" if value is None else str(value)
            # A spreadsheet must not run a name as a formula.
            if isinstance(value, str) and text[:1] in ("=", "+", "-", "@", "\t", "\r"):
                text = "'" + text
            values.append(text)
        writer.writerow(values)
    return out.getvalue()


__all__ = ["METRICS", "PERIODS", "WEIGHTS", "dashboard", "overview", "performance", "by_territory", "trend", "target_progress", "set_targets", "delete_target", "pipeline", "to_csv"]
