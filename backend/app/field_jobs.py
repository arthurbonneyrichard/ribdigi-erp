"""Scheduled field marketing work, run every 15 minutes by celery_beat.

Reminders go once each (task columns or mkt_notice_log). Forgotten check-outs are closed so that
nothing stays "on duty" overnight, and old positions are deleted.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.field_core import (
    audit,
    day_bounds,
    get_settings,
    local,
    local_day,
    marketer_rows,
    notify_admins,
    notify_user,
    user_names,
    utcnow,
    zone,
)
from app.field_visits import strip_locations

UPCOMING = timedelta(hours=2)
AUTO_CLOSE_AFTER_END = timedelta(hours=3)
MAX_DUTY = timedelta(hours=16)
LABELS = {"follow_up": "Follow-up", "demo": "Demonstration", "meeting": "Meeting"}


async def _once(db: AsyncSession, tenant_id: str, key: str) -> bool:
    """True the first time a key is seen."""
    seen = (await db.execute(select(m.MktNoticeLog.id).where(m.MktNoticeLog.tenant_id == tenant_id, m.MktNoticeLog.key == key))).first()
    if seen:
        return False
    db.add(m.MktNoticeLog(tenant_id=tenant_id, key=key, sent_at=utcnow()))
    await db.flush()
    return True


def _duty_end(settings: m.MktSettings, row: m.MktAttendance) -> datetime:
    end = datetime.combine(row.work_date, time(int(settings.work_end[:2]), int(settings.work_end[3:])), tzinfo=zone(settings))
    return end.astimezone(timezone.utc).replace(tzinfo=None)


async def _close_forgotten(db: AsyncSession, settings: m.MktSettings, now: datetime) -> int:
    tenant_id = settings.tenant_id
    rows = (await db.execute(select(m.MktAttendance).where(m.MktAttendance.tenant_id == tenant_id, m.MktAttendance.checked_out_at.is_(None)))).scalars().all()
    closed = 0
    for row in rows:
        limit = _duty_end(settings, row) + AUTO_CLOSE_AFTER_END
        if row.checked_in_at >= _duty_end(settings, row):
            limit = row.checked_in_at + AUTO_CLOSE_AFTER_END
        limit = min(limit, row.checked_in_at + MAX_DUTY)
        if now < limit:
            continue
        for visit in (await db.execute(select(m.MktVisit).where(m.MktVisit.tenant_id == tenant_id, m.MktVisit.user_id == row.user_id, m.MktVisit.checked_out_at.is_(None)))).scalars():
            visit.checked_out_at = limit
            visit.flags = [*(visit.flags or []), "never_checked_out"]
        row.checked_out_at, row.closed_by = limit, "system"
        row.flags = [*(row.flags or []), "never_checked_out"]
        await db.flush()
        await notify_user(db, tenant_id, row.user_id, "Checked out automatically", f"You did not check out on {row.work_date:%d %b}. Remember to check out when you finish.", entity_type="mkt_attendance", entity_id=row.id)
        await audit(db, tenant_id, None, "attendance_auto_closed", "mkt_attendance", row.id, {"marketer": row.user_id})
        closed += 1
    return closed


async def _task_reminders(db: AsyncSession, settings: m.MktSettings, now: datetime, active: set[str]) -> int:
    tenant_id = settings.tenant_id
    rows = (
        await db.execute(
            select(m.MktTask, m.MktProspect)
            .join(m.MktProspect, m.MktProspect.id == m.MktTask.prospect_id)
            .where(m.MktTask.tenant_id == tenant_id, m.MktTask.status == "open", m.MktTask.due_at <= now + UPCOMING)
        )
    ).all()
    sent = 0
    missed: list[str] = []
    for task, prospect in rows:
        if task.assigned_to not in active:
            continue
        label = LABELS.get(task.kind, "Follow-up")
        when = local(settings, task.due_at).strftime("%d %b %H:%M")
        if task.due_at > now and task.reminded_at is None:
            task.reminded_at = now
            await notify_user(db, tenant_id, task.assigned_to, f"{label} coming up", f"{prospect.business_name} at {when}.", entity_type="mkt_prospect", entity_id=prospect.id)
            sent += 1
        elif task.due_at < now - timedelta(hours=1) and task.overdue_notified_at is None:
            task.overdue_notified_at = now
            await notify_user(db, tenant_id, task.assigned_to, f"{label} overdue", f"{prospect.business_name} was due {when}.", entity_type="mkt_prospect", entity_id=prospect.id)
            if task.kind in {"demo", "meeting"}:
                missed.append(f"{label}: {prospect.business_name} ({when})")
            sent += 1
    if missed:
        await notify_admins(db, tenant_id, "Missed appointments", "; ".join(missed[:10]) + (f" and {len(missed) - 10} more" if len(missed) > 10 else ""))
    await db.flush()
    return sent


async def _missed_visits(db: AsyncSession, settings: m.MktSettings, today) -> int:
    tenant_id = settings.tenant_id
    rows = (await db.execute(select(m.MktPlannedVisit).where(m.MktPlannedVisit.tenant_id == tenant_id, m.MktPlannedVisit.status == "planned", m.MktPlannedVisit.visit_date < today))).scalars().all()
    if not rows:
        return 0
    per: dict[tuple, int] = {}
    for row in rows:
        row.status = "missed"
        per[(row.user_id, row.visit_date)] = per.get((row.user_id, row.visit_date), 0) + 1
    await db.flush()
    names = await user_names(db, tenant_id, [u for u, _ in per])
    lines = [f"{names[u]}: {n} on {d:%d %b}" for (u, d), n in sorted(per.items(), key=lambda kv: kv[0][1], reverse=True)]
    await notify_admins(db, tenant_id, "Scheduled visits missed", "; ".join(lines[:10]))
    return len(rows)


async def _report_reminders(db: AsyncSession, settings: m.MktSettings, now: datetime, today, active: set[str]) -> int:
    tenant_id = settings.tenant_id
    since = today - timedelta(days=7)
    worked = (
        await db.execute(select(m.MktAttendance.user_id, m.MktAttendance.work_date).where(m.MktAttendance.tenant_id == tenant_id, m.MktAttendance.work_date >= since).distinct())
    ).all()
    sent_reports = set((await db.execute(select(m.MktReport.user_id, m.MktReport.report_date).where(m.MktReport.tenant_id == tenant_id, m.MktReport.report_date >= since))).all())
    here = local(settings, now)
    after_work = here.strftime("%H:%M") >= settings.work_end
    late: list[tuple] = []
    sent = 0
    for user_id, day in worked:
        if user_id not in active or (user_id, day) in sent_reports:
            continue
        if day == today and after_work:
            if await _once(db, tenant_id, f"report-reminder:{user_id}:{day}"):
                await notify_user(db, tenant_id, user_id, "Send your daily report", f"Your report for {day:%d %b} has not been sent.", entity_type="mkt_report")
                sent += 1
        elif day < today and here.strftime("%H:%M") >= settings.work_start:
            if await _once(db, tenant_id, f"report-overdue:{user_id}:{day}"):
                await notify_user(db, tenant_id, user_id, "Daily report overdue", f"Your report for {day:%d %b} is overdue.", entity_type="mkt_report")
                late.append((user_id, day))
    if late:
        names = await user_names(db, tenant_id, [u for u, _ in late])
        await notify_admins(db, tenant_id, "Daily reports overdue", "; ".join(f"{names[u]} ({d:%d %b})" for u, d in late[:15]), entity_type="mkt_report")
    return sent + len(late)


async def scan_workspace(db: AsyncSession, tenant_id: str, *, now: datetime | None = None) -> dict:
    settings = await get_settings(db, tenant_id)
    now = now or utcnow()
    today = local_day(settings, now)
    active = {u.id for _p, u in await marketer_rows(db, tenant_id, active_only=True)}
    closed = await _close_forgotten(db, settings, now)
    reminders = await _task_reminders(db, settings, now, active)
    missed = await _missed_visits(db, settings, today)
    reports = await _report_reminders(db, settings, now, today, active)
    removed = await strip_locations(
        db,
        tenant_id,
        ping_cutoff=day_bounds(settings, today - timedelta(days=settings.ping_retention_days))[0],
        record_cutoff=day_bounds(settings, today - timedelta(days=settings.location_retention_days))[0],
    )
    return {"auto_closed": closed, "reminders": reminders, "missed_visits": missed, "report_notices": reports, **removed}


async def scan(db: AsyncSession) -> dict:
    """Every workspace that has a field team. Customer companies never have one."""
    tenants = list((await db.execute(select(m.MktMarketer.tenant_id).distinct())).scalars())
    totals: dict = {"workspaces": len(tenants)}
    for tenant_id in tenants:
        for key, value in (await scan_workspace(db, tenant_id)).items():
            totals[key] = totals.get(key, 0) + value
    return totals
