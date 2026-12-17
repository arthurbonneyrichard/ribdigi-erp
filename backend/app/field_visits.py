"""Attendance, business visits, shared location and visit schedules.

Rules enforced here, not only on the screen:
- A position is stored when the marketer presses check in or check out, or, if they switched live
  sharing on, while they are checked in for work and inside working hours. Nothing off duty.
- A check-in is never refused for a weak or missing location. It is recorded and flagged, because a
  phone's position is evidence, not proof, in either direction.
- Every time an administrator opens someone's location trail it is written to the audit log.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import field_leads as leads
from app import models as m
from app.field_accounts import territory_ids_of, territory_names
from app.field_core import (
    NOTICE_VERSION,
    audit,
    clean,
    coords,
    day_bounds,
    distance_m,
    get_settings,
    iso,
    local,
    local_day,
    marketer_rows,
    notice_text,
    notify_admins,
    notify_user,
    require_marketer,
    to_utc,
    user_names,
    utcnow,
    within_hours,
)

OUTCOMES = {
    "interested": "Interested",
    "follow_up_required": "Follow-up required",
    "demo_requested": "Demonstration requested",
    "proposal_requested": "Proposal requested",
    "not_interested": "Not interested",
    "owner_absent": "Decision maker absent",
    "business_closed": "Business closed",
    "other": "Other",
}
MAX_PINGS = 50
MAX_PING_AGE = timedelta(hours=2)
WORST_PING_ACCURACY_M = 500
STALE_FIX = timedelta(minutes=5)
SET_PIN_ACCURACY_M = 50
IMPOSSIBLE_KMH = 150
REPORT_LOOKBACK_DAYS = 7


def _fix(location) -> dict:
    """The position sent with a button press, if any."""
    if location is None:
        return {"latitude": None, "longitude": None, "accuracy_m": None, "captured_at": None}
    return location.model_dump()


async def _last_fix(db: AsyncSession, tenant_id: str, user_id: str) -> tuple[float, float, datetime] | None:
    found: list[tuple[float, float, datetime]] = []
    for model, lat, lon, at in (
        (m.MktAttendance, m.MktAttendance.in_latitude, m.MktAttendance.in_longitude, m.MktAttendance.checked_in_at),
        (m.MktAttendance, m.MktAttendance.out_latitude, m.MktAttendance.out_longitude, m.MktAttendance.checked_out_at),
        (m.MktVisit, m.MktVisit.in_latitude, m.MktVisit.in_longitude, m.MktVisit.checked_in_at),
        (m.MktVisit, m.MktVisit.out_latitude, m.MktVisit.out_longitude, m.MktVisit.checked_out_at),
        (m.MktPing, m.MktPing.latitude, m.MktPing.longitude, m.MktPing.captured_at),
    ):
        row = (
            await db.execute(
                select(lat, lon, at).where(model.tenant_id == tenant_id, model.user_id == user_id, lat.is_not(None), at.is_not(None)).order_by(at.desc()).limit(1)
            )
        ).first()
        if row:
            found.append((float(row[0]), float(row[1]), row[2]))
    return max(found, key=lambda f: f[2]) if found else None


def location_flags(settings: m.MktSettings, fix: dict, now: datetime, *, previous=None, denied: bool = False) -> list[str]:
    flags: list[str] = []
    if not within_hours(settings, now):
        flags.append("outside_hours")
    if fix.get("latitude") is None:
        flags.append("no_location")
        if denied:
            flags.append("permission_denied")
        return flags
    accuracy = fix.get("accuracy_m")
    if accuracy is None or accuracy > settings.rough_accuracy_m:
        flags.append("rough_accuracy")
    elif accuracy < 1:
        # Real phones do not report a perfect fix; mock-location apps often do.
        flags.append("suspect_accuracy")
    captured = fix.get("captured_at")
    if captured is not None and abs(now - to_utc(settings, captured)) > STALE_FIX:
        flags.append("old_position")
    if previous:
        metres = distance_m(previous[0], previous[1], fix["latitude"], fix["longitude"])
        hours = max((now - previous[2]).total_seconds(), 30) / 3600
        if metres > 2000 and metres / 1000 / hours > IMPOSSIBLE_KMH:
            flags.append("impossible_travel")
    return flags


def _distance_to(prospect: m.MktProspect, fix: dict) -> int | None:
    if prospect.latitude is None or fix.get("latitude") is None:
        return None
    return round(distance_m(float(prospect.latitude), float(prospect.longitude), fix["latitude"], fix["longitude"]))


def _is_far(settings: m.MktSettings, metres: int | None, accuracy) -> bool:
    return metres is not None and metres - min(accuracy or 0, 100) > settings.far_distance_m


def _store(row, prefix: str, fix: dict) -> None:
    setattr(row, f"{prefix}_latitude", fix.get("latitude"))
    setattr(row, f"{prefix}_longitude", fix.get("longitude"))
    setattr(row, f"{prefix}_accuracy_m", fix.get("accuracy_m"))


def _note_position(profile: m.MktMarketer, fix: dict, at: datetime) -> None:
    if fix.get("latitude") is None:
        return
    profile.last_latitude, profile.last_longitude = fix["latitude"], fix["longitude"]
    profile.last_accuracy_m, profile.last_location_at = fix.get("accuracy_m"), at


async def open_attendance(db: AsyncSession, tenant_id: str, user_id: str) -> m.MktAttendance | None:
    return (
        await db.execute(
            select(m.MktAttendance).where(m.MktAttendance.tenant_id == tenant_id, m.MktAttendance.user_id == user_id, m.MktAttendance.checked_out_at.is_(None))
        )
    ).scalar_one_or_none()


async def open_visit(db: AsyncSession, tenant_id: str, user_id: str) -> m.MktVisit | None:
    return (
        await db.execute(
            select(m.MktVisit).where(m.MktVisit.tenant_id == tenant_id, m.MktVisit.user_id == user_id, m.MktVisit.checked_out_at.is_(None))
        )
    ).scalar_one_or_none()


def serialize_attendance(row: m.MktAttendance, names: dict | None = None) -> dict:
    end = row.checked_out_at or utcnow()
    return {
        "id": row.id,
        "user_id": row.user_id,
        "name": (names or {}).get(row.user_id),
        "work_date": row.work_date.isoformat(),
        "checked_in_at": iso(row.checked_in_at),
        "checked_out_at": iso(row.checked_out_at),
        "minutes": max(0, int((end - row.checked_in_at).total_seconds() // 60)),
        "in_location": coords(row.in_latitude, row.in_longitude, row.in_accuracy_m),
        "out_location": coords(row.out_latitude, row.out_longitude, row.out_accuracy_m),
        "closed_by": row.closed_by,
        "flags": row.flags or [],
    }


def serialize_visit(row: m.MktVisit, prospect: m.MktProspect | None, names: dict | None = None) -> dict:
    flags = row.flags or []
    return {
        "id": row.id,
        "prospect_id": row.prospect_id,
        "business_name": prospect.business_name if prospect else None,
        "business_location": coords(prospect.latitude, prospect.longitude) if prospect else None,
        "user_id": row.user_id,
        "name": (names or {}).get(row.user_id),
        "checked_in_at": iso(row.checked_in_at),
        "checked_out_at": iso(row.checked_out_at),
        "duration_minutes": row.duration_minutes,
        "in_location": coords(row.in_latitude, row.in_longitude, row.in_accuracy_m),
        "out_location": coords(row.out_latitude, row.out_longitude, row.out_accuracy_m),
        "distance_m": row.distance_m,
        "out_distance_m": row.out_distance_m,
        "outcome": row.outcome,
        "outcome_label": OUTCOMES.get(row.outcome or "", None),
        "notes": row.notes,
        "flags": flags,
        "needs_review": any(f in flags for f in ("no_location", "far_from_business", "impossible_travel", "suspect_accuracy")),
    }


async def list_visits(db: AsyncSession, tenant_id: str, *, user_id: str | None = None, prospect_id: str | None = None, start: date | None = None, end: date | None = None, flagged: bool = False, limit: int = 200) -> list[dict]:
    settings = await get_settings(db, tenant_id)
    stmt = select(m.MktVisit, m.MktProspect).join(m.MktProspect, m.MktProspect.id == m.MktVisit.prospect_id).where(m.MktVisit.tenant_id == tenant_id)
    if user_id:
        stmt = stmt.where(m.MktVisit.user_id == user_id)
    if prospect_id:
        stmt = stmt.where(m.MktVisit.prospect_id == prospect_id)
    if start:
        stmt = stmt.where(m.MktVisit.checked_in_at >= day_bounds(settings, start)[0])
    if end:
        stmt = stmt.where(m.MktVisit.checked_in_at < day_bounds(settings, end)[1])
    rows = (await db.execute(stmt.order_by(m.MktVisit.checked_in_at.desc()).limit(2000 if flagged else limit))).all()
    names = await user_names(db, tenant_id, [v.user_id for v, _ in rows])
    out = [serialize_visit(v, p, names) for v, p in rows]
    if flagged:
        out = [v for v in out if v["needs_review"]][:limit]
    return out


async def list_attendance(db: AsyncSession, tenant_id: str, *, user_id: str | None = None, start: date | None = None, end: date | None = None, limit: int = 300) -> list[dict]:
    stmt = select(m.MktAttendance).where(m.MktAttendance.tenant_id == tenant_id)
    if user_id:
        stmt = stmt.where(m.MktAttendance.user_id == user_id)
    if start:
        stmt = stmt.where(m.MktAttendance.work_date >= start)
    if end:
        stmt = stmt.where(m.MktAttendance.work_date <= end)
    rows = (await db.execute(stmt.order_by(m.MktAttendance.checked_in_at.desc()).limit(limit))).scalars().all()
    names = await user_names(db, tenant_id, [r.user_id for r in rows])
    return [serialize_attendance(r, names) for r in rows]


# --- consent and sharing ------------------------------------------------------------------


async def sharing_state(db: AsyncSession, profile: m.MktMarketer, settings: m.MktSettings) -> dict:
    now = utcnow()
    accepted = profile.notice_accepted_at is not None and profile.notice_version == NOTICE_VERSION
    duty = await open_attendance(db, profile.tenant_id, profile.user_id)
    hours = within_hours(settings, now)
    active = bool(settings.tracking_enabled and accepted and profile.sharing_enabled and duty and hours)
    reason = None
    if not settings.tracking_enabled:
        reason = "Live sharing is switched off for the whole team."
    elif not accepted:
        reason = "Read and accept the location notice first."
    elif not profile.sharing_enabled:
        reason = "You have not switched live sharing on."
    elif not duty:
        reason = "Sharing starts when you check in for work."
    elif not hours:
        reason = f"Outside working hours ({settings.work_start} to {settings.work_end}). Nothing is collected."
    return {
        "allowed": bool(settings.tracking_enabled),
        "notice": notice_text(settings),
        "notice_accepted": accepted,
        "consented": bool(profile.sharing_enabled),
        "on_duty": duty is not None,
        "within_hours": hours,
        "active": active,
        "reason": reason,
        "last_at": iso(profile.last_location_at),
        "work_start": settings.work_start,
        "work_end": settings.work_end,
        "work_days": settings.work_days,
    }


async def accept_notice(db: AsyncSession, profile: m.MktMarketer) -> None:
    profile.notice_version, profile.notice_accepted_at = NOTICE_VERSION, utcnow()
    await db.flush()
    await audit(db, profile.tenant_id, profile.user_id, "location_notice_accepted", "mkt_marketer", profile.user_id, {"version": NOTICE_VERSION})


async def set_sharing(db: AsyncSession, profile: m.MktMarketer, enabled: bool) -> None:
    if enabled and (profile.notice_accepted_at is None or profile.notice_version != NOTICE_VERSION):
        raise HTTPException(status_code=409, detail="Read and accept the location notice first")
    profile.sharing_enabled, profile.sharing_changed_at = enabled, utcnow()
    await db.flush()
    await audit(db, profile.tenant_id, profile.user_id, "location_sharing_on" if enabled else "location_sharing_off", "mkt_marketer", profile.user_id)


async def record_pings(db: AsyncSession, profile: m.MktMarketer, points) -> dict:
    settings = await get_settings(db, profile.tenant_id)
    state = await sharing_state(db, profile, settings)
    duty = await open_attendance(db, profile.tenant_id, profile.user_id)
    consent = state["allowed"] and state["notice_accepted"] and state["consented"] and duty is not None
    accepted, refused = 0, 0
    if consent:
        now = utcnow()
        times = {to_utc(settings, p.captured_at).replace(microsecond=0) for p in points}
        seen = set(
            (
                await db.execute(
                    select(m.MktPing.captured_at).where(m.MktPing.tenant_id == profile.tenant_id, m.MktPing.user_id == profile.user_id, m.MktPing.captured_at.in_(times))
                )
            ).scalars()
        )
        newest = profile.last_location_at
        for point in sorted(points, key=lambda p: to_utc(settings, p.captured_at)):
            at = to_utc(settings, point.captured_at).replace(microsecond=0)
            fine = (
                at >= duty.checked_in_at - timedelta(minutes=1)
                and now - MAX_PING_AGE <= at <= now + timedelta(minutes=2)
                and within_hours(settings, at)
                and (point.accuracy_m or 0) <= WORST_PING_ACCURACY_M
                and at not in seen
            )
            if not fine:
                refused += 1
                continue
            seen.add(at)
            db.add(m.MktPing(tenant_id=profile.tenant_id, user_id=profile.user_id, latitude=point.latitude, longitude=point.longitude, accuracy_m=point.accuracy_m, captured_at=at, received_at=now))
            if newest is None or at >= newest:
                _note_position(profile, {"latitude": point.latitude, "longitude": point.longitude, "accuracy_m": point.accuracy_m}, at)
                newest = at
            accepted += 1
        await db.flush()
    else:
        refused = len(points)
    return {"accepted": accepted, "refused": refused, "sharing": state["active"], "reason": state["reason"]}


# --- attendance ---------------------------------------------------------------------------


async def report_due(db: AsyncSession, settings: m.MktSettings, tenant_id: str, user_id: str) -> date | None:
    """The most recent earlier working day that still has no report."""
    today = local_day(settings)
    last = (
        await db.execute(
            select(func.max(m.MktAttendance.work_date)).where(
                m.MktAttendance.tenant_id == tenant_id,
                m.MktAttendance.user_id == user_id,
                m.MktAttendance.work_date < today,
                m.MktAttendance.work_date >= today - timedelta(days=REPORT_LOOKBACK_DAYS),
            )
        )
    ).scalar_one_or_none()
    if last is None:
        return None
    sent = (
        await db.execute(select(m.MktReport.id).where(m.MktReport.tenant_id == tenant_id, m.MktReport.user_id == user_id, m.MktReport.report_date == last))
    ).first()
    return None if sent else last


async def check_in(db: AsyncSession, profile: m.MktMarketer, payload) -> m.MktAttendance:
    tenant_id, user_id = profile.tenant_id, profile.user_id
    settings = await get_settings(db, tenant_id)
    if profile.notice_accepted_at is None or profile.notice_version != NOTICE_VERSION:
        raise HTTPException(status_code=409, detail={"code": "NOTICE_REQUIRED", "message": "Read and accept the location notice before checking in."})
    if await open_attendance(db, tenant_id, user_id):
        raise HTTPException(status_code=409, detail="You are already checked in")
    if settings.report_required_before_check_in:
        due = await report_due(db, settings, tenant_id, user_id)
        if due:
            raise HTTPException(status_code=409, detail={"code": "REPORT_DUE", "message": f"Send your daily report for {due:%d %b} before checking in.", "report_date": due.isoformat()})
    now = utcnow()
    fix = _fix(payload.location)
    previous = await _last_fix(db, tenant_id, user_id)
    row = m.MktAttendance(
        tenant_id=tenant_id,
        user_id=user_id,
        work_date=local_day(settings, now),
        checked_in_at=now,
        flags=location_flags(settings, fix, now, previous=previous, denied=payload.location_denied),
    )
    _store(row, "in", fix)
    db.add(row)
    _note_position(profile, fix, now)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="You are already checked in") from exc
    await audit(db, tenant_id, user_id, "attendance_check_in", "mkt_attendance", row.id, {"flags": row.flags})
    names = await user_names(db, tenant_id, [user_id])
    await notify_admins(db, tenant_id, "Marketer checked in", f"{names[user_id]} started work at {local(settings, now):%H:%M}." + (" Location not available." if "no_location" in row.flags else ""), entity_type="mkt_attendance", entity_id=row.id)
    return row


async def check_out(db: AsyncSession, profile: m.MktMarketer, payload) -> m.MktAttendance:
    tenant_id, user_id = profile.tenant_id, profile.user_id
    settings = await get_settings(db, tenant_id)
    row = await open_attendance(db, tenant_id, user_id)
    if row is None:
        raise HTTPException(status_code=409, detail="You are not checked in")
    if await open_visit(db, tenant_id, user_id):
        raise HTTPException(status_code=409, detail="Check out of the business you are visiting first")
    now = utcnow()
    fix = _fix(payload.location)
    flags = location_flags(settings, fix, now, denied=payload.location_denied)
    _store(row, "out", fix)
    row.checked_out_at, row.closed_by = now, "self"
    row.flags = list(dict.fromkeys([*(row.flags or []), *(f"out_{f}" for f in flags if f != "outside_hours")]))
    _note_position(profile, fix, now)
    await db.flush()
    await audit(db, tenant_id, user_id, "attendance_check_out", "mkt_attendance", row.id)
    names = await user_names(db, tenant_id, [user_id])
    await notify_admins(db, tenant_id, "Marketer checked out", f"{names[user_id]} finished work at {local(settings, now):%H:%M}.", entity_type="mkt_attendance", entity_id=row.id)
    return row


# --- visits -------------------------------------------------------------------------------


async def visit_check_in(db: AsyncSession, profile: m.MktMarketer, payload) -> tuple[m.MktVisit, m.MktProspect]:
    tenant_id, user_id = profile.tenant_id, profile.user_id
    settings = await get_settings(db, tenant_id)
    duty = await open_attendance(db, tenant_id, user_id)
    if duty is None:
        raise HTTPException(status_code=409, detail={"code": "NOT_ON_DUTY", "message": "Check in for work first."})
    if await open_visit(db, tenant_id, user_id):
        raise HTTPException(status_code=409, detail="Check out of your current visit first")
    prospect = await leads.get_prospect(db, tenant_id, payload.prospect_id, marketer_id=user_id)
    now = utcnow()
    fix = _fix(payload.location)
    flags = location_flags(settings, fix, now, previous=await _last_fix(db, tenant_id, user_id), denied=payload.location_denied)
    metres = _distance_to(prospect, fix)
    if _is_far(settings, metres, fix.get("accuracy_m")):
        flags.append("far_from_business")
    if prospect.latitude is None and fix.get("latitude") is not None and (fix.get("accuracy_m") or 999) <= SET_PIN_ACCURACY_M:
        prospect.latitude, prospect.longitude, prospect.accuracy_m = fix["latitude"], fix["longitude"], fix.get("accuracy_m")
        flags.append("pin_set_by_this_visit")
        metres = 0
    row = m.MktVisit(tenant_id=tenant_id, prospect_id=prospect.id, user_id=user_id, attendance_id=duty.id, checked_in_at=now, distance_m=metres, flags=flags)
    _store(row, "in", fix)
    db.add(row)
    _note_position(profile, fix, now)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Check out of your current visit first") from exc
    leads.add_event(db, prospect, user_id, "visit_started", at=now)
    prospect.last_interaction_at = prospect.updated_at = now
    await db.flush()
    await audit(db, tenant_id, user_id, "visit_check_in", "mkt_visit", row.id, {"prospect": prospect.reference, "flags": flags})
    return row, prospect


async def visit_check_out(db: AsyncSession, profile: m.MktMarketer, visit_id: str, payload) -> tuple[m.MktVisit, m.MktProspect]:
    tenant_id, user_id = profile.tenant_id, profile.user_id
    settings = await get_settings(db, tenant_id)
    row = await db.get(m.MktVisit, visit_id)
    if row is None or row.tenant_id != tenant_id or row.user_id != user_id:
        raise HTTPException(status_code=404, detail="Visit not found")
    if row.checked_out_at is not None:
        raise HTTPException(status_code=409, detail="You have already checked out of this visit")
    prospect = await db.get(m.MktProspect, row.prospect_id)
    still_mine = prospect.assigned_to == user_id
    if payload.outcome == "follow_up_required" and not payload.follow_up_at:
        raise HTTPException(status_code=422, detail="Choose when to follow up")
    now = utcnow()
    fix = _fix(payload.location)
    flags = list(row.flags or [])
    leaving = location_flags(settings, fix, now, denied=payload.location_denied)
    flags += [f"out_{f}" for f in leaving if f in {"no_location", "permission_denied", "rough_accuracy"}]
    metres = _distance_to(prospect, fix)
    if _is_far(settings, metres, fix.get("accuracy_m")):
        flags.append("left_from_far_away")
    minutes = max(0, int((now - row.checked_in_at).total_seconds() // 60))
    if minutes < settings.short_visit_minutes:
        flags.append("very_short")
    _store(row, "out", fix)
    row.checked_out_at, row.duration_minutes, row.out_distance_m = now, minutes, metres
    row.outcome, row.notes, row.flags = payload.outcome, clean(payload.notes, "Notes", 4000), list(dict.fromkeys(flags))
    _note_position(profile, fix, now)
    leads.add_event(db, prospect, user_id, "visit", body=f"{OUTCOMES[payload.outcome]}, {minutes} min." + (f" {row.notes}" if row.notes else ""))
    prospect.last_interaction_at = prospect.updated_at = now

    planned = (
        await db.execute(
            select(m.MktPlannedVisit).where(
                m.MktPlannedVisit.tenant_id == tenant_id,
                m.MktPlannedVisit.user_id == user_id,
                m.MktPlannedVisit.prospect_id == prospect.id,
                m.MktPlannedVisit.visit_date == local_day(settings, row.checked_in_at),
            )
        )
    ).scalar_one_or_none()
    if planned:
        planned.status, planned.visit_id = "done", row.id
    await db.flush()

    # What the outcome says about the lead. A converted customer's status is left alone.
    if still_mine and prospect.status != "converted":
        target = None
        if payload.outcome == "interested" and prospect.status in {"new", "contacted", "not_interested", "lost"}:
            target = "interested"
        elif payload.outcome == "follow_up_required" and prospect.status in {"new", "contacted", "interested"}:
            target = "follow_up"
        elif payload.outcome == "not_interested":
            target = "not_interested"
        elif payload.outcome in {"demo_requested", "proposal_requested"} and prospect.status in {"new", "contacted"}:
            target = "interested"
        elif payload.outcome == "other" and prospect.status == "new":
            target = "contacted"
        if target:
            await leads.change_status(db, prospect, target, note=row.notes, actor_id=user_id, marketer_id=user_id, quiet=True)
        if payload.follow_up_at and prospect.status not in {"lost", "not_interested"}:
            from app.field_schemas import TaskCreate

            kind = "demo" if payload.outcome == "demo_requested" else "follow_up"
            await leads.create_task(db, prospect, TaskCreate(prospect_id=prospect.id, kind=kind, due_at=payload.follow_up_at, notes=payload.follow_up_note), actor_id=user_id, marketer_id=user_id)
    await db.flush()
    await audit(db, tenant_id, user_id, "visit_check_out", "mkt_visit", row.id, {"outcome": payload.outcome, "minutes": minutes, "flags": row.flags})
    return row, prospect


# --- schedules and routes ------------------------------------------------------------------


async def list_plan(db: AsyncSession, tenant_id: str, *, user_id: str | None, day: date) -> list[dict]:
    stmt = (
        select(m.MktPlannedVisit, m.MktProspect)
        .join(m.MktProspect, m.MktProspect.id == m.MktPlannedVisit.prospect_id)
        .where(m.MktPlannedVisit.tenant_id == tenant_id, m.MktPlannedVisit.visit_date == day)
    )
    if user_id:
        stmt = stmt.where(m.MktPlannedVisit.user_id == user_id, m.MktProspect.assigned_to == user_id)
    rows = (await db.execute(stmt.order_by(m.MktPlannedVisit.user_id, m.MktPlannedVisit.position, m.MktPlannedVisit.created_at))).all()
    names = await user_names(db, tenant_id, [p.user_id for p, _ in rows])
    return [
        {
            "id": plan.id,
            "user_id": plan.user_id,
            "name": names.get(plan.user_id),
            "visit_date": plan.visit_date.isoformat(),
            "position": plan.position,
            "status": plan.status,
            "notes": plan.notes,
            "visit_id": plan.visit_id,
            "prospect_id": prospect.id,
            "business_name": prospect.business_name,
            "physical_address": prospect.physical_address,
            "location": prospect.location,
            "district": prospect.district,
            "phone": prospect.phone,
            "coordinates": coords(prospect.latitude, prospect.longitude),
        }
        for plan, prospect in rows
    ]


async def add_plan(db: AsyncSession, tenant_id: str, user_id: str, payload, *, actor_id: str, by_admin: bool) -> int:
    """Allocate businesses to a marketer for a day. A lead held by someone else is refused:
    it has to be reassigned first, which is recorded."""
    await require_marketer(db, tenant_id, user_id, active=True)
    settings = await get_settings(db, tenant_id)
    if payload.visit_date < local_day(settings):
        raise HTTPException(status_code=422, detail="Choose today or a later day")
    existing = {
        row.prospect_id: row
        for row in (
            await db.execute(
                select(m.MktPlannedVisit).where(m.MktPlannedVisit.tenant_id == tenant_id, m.MktPlannedVisit.user_id == user_id, m.MktPlannedVisit.visit_date == payload.visit_date)
            )
        ).scalars()
    }
    position = max((r.position for r in existing.values()), default=0)
    added = 0
    for prospect_id in dict.fromkeys(payload.prospect_ids):
        prospect = await leads.get_prospect(db, tenant_id, prospect_id, marketer_id=None if by_admin else user_id)
        if prospect.assigned_to is None:
            await leads.assign(db, tenant_id, [prospect.id], user_id, reason="Added to a visit schedule", actor_id=actor_id)
        elif prospect.assigned_to != user_id:
            raise HTTPException(status_code=409, detail=f"{prospect.business_name} is assigned to another marketer. Reassign the lead first.")
        if prospect.id in existing:
            continue
        position += 1
        db.add(m.MktPlannedVisit(tenant_id=tenant_id, user_id=user_id, prospect_id=prospect.id, visit_date=payload.visit_date, position=position, notes=clean(payload.notes, "Notes", 500), status="planned", created_by=actor_id, created_at=utcnow()))
        added += 1
    await db.flush()
    if added and by_admin:
        await notify_user(db, tenant_id, user_id, "Visits scheduled", f"{added} visit{'s' if added != 1 else ''} scheduled for {payload.visit_date:%d %b}.", entity_type="mkt_plan")
        await audit(db, tenant_id, actor_id, "visits_scheduled", "mkt_marketer", user_id, {"date": payload.visit_date.isoformat(), "count": added})
    return added


async def remove_plan(db: AsyncSession, tenant_id: str, plan_id: str, *, marketer_id: str | None, actor_id: str) -> None:
    row = await db.get(m.MktPlannedVisit, plan_id)
    if row is None or row.tenant_id != tenant_id or (marketer_id and row.user_id != marketer_id):
        raise HTTPException(status_code=404, detail="Scheduled visit not found")
    if row.status != "planned":
        raise HTTPException(status_code=409, detail="A visit that was made or missed stays on the record")
    if marketer_id and row.created_by != marketer_id:
        raise HTTPException(status_code=403, detail="Your manager scheduled this visit")
    await db.delete(row)
    await db.flush()
    await audit(db, tenant_id, actor_id, "scheduled_visit_removed", "mkt_marketer", row.user_id, {"date": row.visit_date.isoformat()})


async def optimise_plan(db: AsyncSession, tenant_id: str, user_id: str, day: date, start) -> list[dict]:
    """Order a day's visits nearest-first from where the marketer is. Straight-line distance, not roads."""
    rows = (
        await db.execute(
            select(m.MktPlannedVisit, m.MktProspect)
            .join(m.MktProspect, m.MktProspect.id == m.MktPlannedVisit.prospect_id)
            .where(m.MktPlannedVisit.tenant_id == tenant_id, m.MktPlannedVisit.user_id == user_id, m.MktPlannedVisit.visit_date == day, m.MktProspect.assigned_to == user_id)
            .order_by(m.MktPlannedVisit.position)
        )
    ).all()
    done = [plan for plan, _ in rows if plan.status != "planned"]
    located = [(plan, p) for plan, p in rows if plan.status == "planned" and p.latitude is not None]
    unplaced = [plan for plan, p in rows if plan.status == "planned" and p.latitude is None]
    here = (start.latitude, start.longitude) if start else None
    ordered = []
    while located:
        if here is None:
            pick = located[0]
        else:
            pick = min(located, key=lambda item: distance_m(here[0], here[1], float(item[1].latitude), float(item[1].longitude)))
        located.remove(pick)
        ordered.append(pick[0])
        here = (float(pick[1].latitude), float(pick[1].longitude))
    for position, plan in enumerate([*done, *ordered, *unplaced], start=1):
        plan.position = position
    await db.flush()
    return await list_plan(db, tenant_id, user_id=user_id, day=day)


# --- the owner's view ----------------------------------------------------------------------


async def live(db: AsyncSession, tenant_id: str) -> dict:
    settings = await get_settings(db, tenant_id)
    now = utcnow()
    today = local_day(settings)
    start, end = day_bounds(settings, today)
    territories = await territory_ids_of(db, tenant_id)
    names = await territory_names(db, tenant_id)
    open_duty = {r.user_id: r for r in (await db.execute(select(m.MktAttendance).where(m.MktAttendance.tenant_id == tenant_id, m.MktAttendance.checked_out_at.is_(None)))).scalars()}
    worked_today = set((await db.execute(select(m.MktAttendance.user_id).where(m.MktAttendance.tenant_id == tenant_id, m.MktAttendance.work_date == today))).scalars())
    at_business = dict(
        (await db.execute(select(m.MktVisit.user_id, m.MktProspect.business_name).join(m.MktProspect, m.MktProspect.id == m.MktVisit.prospect_id).where(m.MktVisit.tenant_id == tenant_id, m.MktVisit.checked_out_at.is_(None)))).all()
    )
    completed = dict(
        (await db.execute(select(m.MktVisit.user_id, func.count()).where(m.MktVisit.tenant_id == tenant_id, m.MktVisit.checked_in_at >= start, m.MktVisit.checked_in_at < end, m.MktVisit.checked_out_at.is_not(None)).group_by(m.MktVisit.user_id))).all()
    )
    remaining = dict(
        (await db.execute(select(m.MktPlannedVisit.user_id, func.count()).where(m.MktPlannedVisit.tenant_id == tenant_id, m.MktPlannedVisit.visit_date == today, m.MktPlannedVisit.status == "planned").group_by(m.MktPlannedVisit.user_id))).all()
    )
    people = []
    for profile, user in await marketer_rows(db, tenant_id, active_only=True):
        duty = open_duty.get(user.id)
        # A position is shown only for someone on duty who chose to share, and only from this duty.
        shared = bool(
            settings.tracking_enabled
            and duty
            and profile.sharing_enabled
            and profile.last_location_at
            and profile.last_location_at >= duty.checked_in_at - timedelta(minutes=1)
        )
        age = int((now - profile.last_location_at).total_seconds() // 60) if shared else None
        people.append(
            {
                "user_id": user.id,
                "name": user.full_name,
                "code": profile.code,
                "has_photo": bool(profile.photo_key),
                "territories": [names[i] for i in territories.get(user.id, []) if i in names],
                "attendance": "on_duty" if duty else ("checked_out" if user.id in worked_today else "not_in"),
                "checked_in_at": iso(duty.checked_in_at) if duty else None,
                "at_business": at_business.get(user.id),
                "sharing": shared,
                "location": coords(profile.last_latitude, profile.last_longitude, profile.last_accuracy_m) if shared else None,
                "location_at": iso(profile.last_location_at) if shared else None,
                "location_age_minutes": age,
                "stale": age is not None and age > 10,
                "visits_completed": int(completed.get(user.id, 0)),
                "visits_remaining": int(remaining.get(user.id, 0)),
            }
        )
    return {"as_of": iso(now), "tracking_enabled": bool(settings.tracking_enabled), "within_hours": within_hours(settings, now), "people": people}


async def trail(db: AsyncSession, tenant_id: str, user_id: str, day: date, *, viewer_id: str) -> dict:
    _profile, user = await require_marketer(db, tenant_id, user_id)
    settings = await get_settings(db, tenant_id)
    start, end = day_bounds(settings, day)
    pings = (
        await db.execute(select(m.MktPing).where(m.MktPing.tenant_id == tenant_id, m.MktPing.user_id == user_id, m.MktPing.captured_at >= start, m.MktPing.captured_at < end).order_by(m.MktPing.captured_at).limit(3000))
    ).scalars().all()
    visits = await list_visits(db, tenant_id, user_id=user_id, start=day, end=day)
    attendance = await list_attendance(db, tenant_id, user_id=user_id, start=day, end=day)
    if viewer_id != user_id:
        await audit(db, tenant_id, viewer_id, "location_trail_viewed", "mkt_marketer", user_id, {"date": day.isoformat()})
    return {
        "user_id": user_id,
        "name": user.full_name,
        "date": day.isoformat(),
        "points": [{**coords(p.latitude, p.longitude, p.accuracy_m), "at": iso(p.captured_at)} for p in pings],
        "visits": list(reversed(visits)),
        "attendance": list(reversed(attendance)),
    }


async def erase_locations(db: AsyncSession, tenant_id: str, user_id: str, *, before: date, reason: str, actor_id: str) -> dict:
    """Delete stored positions older than a date. The attendance and visit records themselves stay."""
    await require_marketer(db, tenant_id, user_id)
    reason = clean(reason, "Reason", 500, required=True)
    settings = await get_settings(db, tenant_id)
    cutoff = day_bounds(settings, before)[0]
    counts = await strip_locations(db, tenant_id, ping_cutoff=cutoff, record_cutoff=cutoff, user_id=user_id)
    await audit(db, tenant_id, actor_id, "location_history_erased", "mkt_marketer", user_id, {"before": before.isoformat(), "reason": reason, **counts})
    return counts


async def strip_locations(db: AsyncSession, tenant_id: str, *, ping_cutoff: datetime, record_cutoff: datetime, user_id: str | None = None) -> dict:
    from sqlalchemy import delete, or_, update

    def mine(model):
        return [model.tenant_id == tenant_id, *([model.user_id == user_id] if user_id else [])]

    pings = (await db.execute(delete(m.MktPing).where(*mine(m.MktPing), m.MktPing.captured_at < ping_cutoff))).rowcount or 0
    cleared = 0
    for model in (m.MktAttendance, m.MktVisit):
        result = await db.execute(
            update(model)
            .where(*mine(model), model.checked_in_at < record_cutoff, or_(model.in_latitude.is_not(None), model.out_latitude.is_not(None)))
            .values(in_latitude=None, in_longitude=None, in_accuracy_m=None, out_latitude=None, out_longitude=None, out_accuracy_m=None)
        )
        cleared += result.rowcount or 0
    await db.execute(
        update(m.MktMarketer)
        .where(*mine(m.MktMarketer), m.MktMarketer.last_location_at < ping_cutoff)
        .values(last_latitude=None, last_longitude=None, last_accuracy_m=None, last_location_at=None)
    )
    await db.flush()
    return {"positions_deleted": int(pings), "records_cleared": int(cleared)}
