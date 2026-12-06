"""Daily activity reports and the files marketers attach to their work.

The totals on a report are counted by the server from what was recorded that day; the marketer
writes the narrative. Every send and every decision is kept in the report's history.
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app import storage
from app.field_core import (
    QUALIFIED,
    audit,
    clean,
    day_bounds,
    get_settings,
    iso,
    local_day,
    notify_admins,
    notify_user,
    user_names,
    utcnow,
)

NARRATIVE = (
    ("challenges", "Challenges encountered"),
    ("feedback", "Customer feedback"),
    ("observations", "Important observations"),
    ("next_day_plan", "Plans for the next working day"),
)
LOOKBACK_DAYS = 7
ATTACHMENT_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "application/pdf"})
MAX_FILE_BYTES = 6_000_000
MAX_FILES_PER_OWNER = 10
KINDS = frozenset({"photo", "business_card", "document", "note"})


async def day_totals(db: AsyncSession, tenant_id: str, user_id: str, day: date) -> dict:
    settings = await get_settings(db, tenant_id)
    start, end = day_bounds(settings, day)
    visits = (
        await db.execute(select(m.MktVisit).where(m.MktVisit.tenant_id == tenant_id, m.MktVisit.user_id == user_id, m.MktVisit.checked_in_at >= start, m.MktVisit.checked_in_at < end))
    ).scalars().all()
    registered = (
        await db.execute(select(func.count()).select_from(m.MktProspect).where(m.MktProspect.tenant_id == tenant_id, m.MktProspect.registered_by == user_id, m.MktProspect.created_at >= start, m.MktProspect.created_at < end))
    ).scalar_one()
    interested = (
        await db.execute(
            select(func.count(func.distinct(m.MktEvent.prospect_id))).where(
                m.MktEvent.tenant_id == tenant_id,
                m.MktEvent.marketer_id == user_id,
                m.MktEvent.kind == "status_change",
                m.MktEvent.to_value.in_(sorted(QUALIFIED - {"converted"})),
                m.MktEvent.at >= start,
                m.MktEvent.at < end,
            )
        )
    ).scalar_one()
    done = dict(
        (
            await db.execute(
                select(m.MktTask.kind, func.count())
                .where(m.MktTask.tenant_id == tenant_id, m.MktTask.completed_by == user_id, m.MktTask.status == "done", m.MktTask.completed_at >= start, m.MktTask.completed_at < end)
                .group_by(m.MktTask.kind)
            )
        ).all()
    )
    converted = (
        await db.execute(select(func.count()).select_from(m.MktConversion).where(m.MktConversion.tenant_id == tenant_id, m.MktConversion.converted_by == user_id, m.MktConversion.converted_on == day))
    ).scalar_one()
    return {
        "businesses_visited": len({v.prospect_id for v in visits}),
        "visits": len(visits),
        "visits_needing_review": sum(1 for v in visits if any(f in (v.flags or []) for f in ("no_location", "far_from_business", "impossible_travel", "suspect_accuracy"))),
        "new_businesses": int(registered),
        "interested_prospects": int(interested),
        "demos_conducted": int(done.get("demo", 0)),
        "follow_ups_completed": int(done.get("follow_up", 0)),
        "meetings_held": int(done.get("meeting", 0)),
        "customers_converted": int(converted),
    }


def serialize_report(row: m.MktReport, names: dict) -> dict:
    return {
        "id": row.id,
        "user_id": row.user_id,
        "name": names.get(row.user_id),
        "report_date": row.report_date.isoformat(),
        "totals": row.totals or {},
        **{key: getattr(row, key) for key, _ in NARRATIVE},
        "status": row.status,
        "version": row.version,
        "late": bool(row.late),
        "submitted_at": iso(row.submitted_at),
        "reviewed_at": iso(row.reviewed_at),
        "reviewed_by_name": names.get(row.reviewed_by) if row.reviewed_by else None,
        "review_note": row.review_note,
    }


def _snapshot(row: m.MktReport) -> dict:
    return {"version": row.version, "totals": row.totals, **{key: getattr(row, key) for key, _ in NARRATIVE}}


def _history(db: AsyncSession, row: m.MktReport, user_id: str, action: str, note: str | None = None) -> None:
    db.add(m.MktReportEvent(tenant_id=row.tenant_id, report_id=row.id, user_id=user_id, action=action, note=note, snapshot=_snapshot(row), at=utcnow()))


async def get_report(db: AsyncSession, tenant_id: str, report_id: str, *, marketer_id: str | None) -> m.MktReport:
    row = await db.get(m.MktReport, report_id)
    if row is None or row.tenant_id != tenant_id or (marketer_id and row.user_id != marketer_id):
        raise HTTPException(status_code=404, detail="Report not found")
    return row


async def report_detail(db: AsyncSession, row: m.MktReport) -> dict:
    events = (await db.execute(select(m.MktReportEvent).where(m.MktReportEvent.report_id == row.id).order_by(m.MktReportEvent.at))).scalars().all()
    names = await user_names(db, row.tenant_id, [row.user_id, row.reviewed_by, *(e.user_id for e in events)])
    return {
        **serialize_report(row, names),
        "history": [{"action": e.action, "by": names.get(e.user_id), "at": iso(e.at), "note": e.note, "snapshot": e.snapshot} for e in events],
        "attachments": await list_attachments(db, row.tenant_id, "report", row.id),
    }


async def list_reports(db: AsyncSession, tenant_id: str, *, user_id: str | None = None, status: str | None = None, start: date | None = None, end: date | None = None, limit: int = 200) -> list[dict]:
    stmt = select(m.MktReport).where(m.MktReport.tenant_id == tenant_id)
    if user_id:
        stmt = stmt.where(m.MktReport.user_id == user_id)
    if status:
        stmt = stmt.where(m.MktReport.status == status)
    if start:
        stmt = stmt.where(m.MktReport.report_date >= start)
    if end:
        stmt = stmt.where(m.MktReport.report_date <= end)
    rows = (await db.execute(stmt.order_by(m.MktReport.report_date.desc(), m.MktReport.submitted_at.desc()).limit(limit))).scalars().all()
    names = await user_names(db, tenant_id, [x for r in rows for x in (r.user_id, r.reviewed_by)])
    return [serialize_report(r, names) for r in rows]


async def submit(db: AsyncSession, tenant_id: str, user_id: str, payload) -> m.MktReport:
    settings = await get_settings(db, tenant_id)
    today = local_day(settings)
    day = payload.report_date or today
    if day > today:
        raise HTTPException(status_code=422, detail="A report cannot be for a future day")
    existing = (
        await db.execute(select(m.MktReport).where(m.MktReport.tenant_id == tenant_id, m.MktReport.user_id == user_id, m.MktReport.report_date == day))
    ).scalar_one_or_none()
    if existing is None and day < today - timedelta(days=LOOKBACK_DAYS):
        raise HTTPException(status_code=422, detail=f"Reports can be sent up to {LOOKBACK_DAYS} days late")
    if existing is not None and existing.status != "changes_requested":
        raise HTTPException(status_code=409, detail="A report for that day has already been sent")
    text = {key: clean(getattr(payload, key), label, 4000, required=True) for key, label in NARRATIVE}
    totals = await day_totals(db, tenant_id, user_id, day)
    now = utcnow()
    if existing is None:
        row = m.MktReport(tenant_id=tenant_id, user_id=user_id, report_date=day, totals=totals, status="submitted", version=1, late=day < today, submitted_at=now, **text)
        db.add(row)
    else:
        row = existing
        for key, value in text.items():
            setattr(row, key, value)
        row.totals, row.status, row.version, row.submitted_at = totals, "submitted", row.version + 1, now
        row.reviewed_at = row.reviewed_by = None
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A report for that day has already been sent") from exc
    _history(db, row, user_id, "submitted" if row.version == 1 else "resubmitted")
    await db.flush()
    await audit(db, tenant_id, user_id, "report_submitted", "mkt_report", row.id, {"date": day.isoformat(), "version": row.version})
    names = await user_names(db, tenant_id, [user_id])
    await notify_admins(db, tenant_id, "Daily report sent", f"{names[user_id]} sent the report for {day:%d %b}" + (" (late)." if row.late else "."), entity_type="mkt_report", entity_id=row.id)
    return row


async def review(db: AsyncSession, row: m.MktReport, decision: str, note: str | None, *, actor_id: str) -> None:
    if row.status != "submitted":
        raise HTTPException(status_code=409, detail="Only a report waiting for review can be decided")
    note = clean(note, "Note", 2000, required=decision != "approve")
    row.status = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}[decision]
    row.reviewed_at, row.reviewed_by, row.review_note = utcnow(), actor_id, note
    _history(db, row, actor_id, row.status, note)
    await db.flush()
    await audit(db, row.tenant_id, actor_id, f"report_{row.status}", "mkt_report", row.id, {"date": row.report_date.isoformat(), "marketer": row.user_id})
    title = {"approved": "Report approved", "rejected": "Report rejected", "changes_requested": "Report needs corrections"}[row.status]
    await notify_user(db, row.tenant_id, row.user_id, title, f"Your report for {row.report_date:%d %b}." + (f" {note}" if note else ""), entity_type="mkt_report", entity_id=row.id)


# --- attachments --------------------------------------------------------------------------


async def _owner(db: AsyncSession, tenant_id: str, owner_type: str, owner_id: str, marketer_id: str | None):
    """The record a file hangs on, checked against who is asking."""
    model = {"report": m.MktReport, "prospect": m.MktProspect, "visit": m.MktVisit}.get(owner_type)
    row = await db.get(model, owner_id) if model else None
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Record not found")
    if marketer_id:
        holder = row.assigned_to if owner_type == "prospect" else row.user_id
        if holder != marketer_id:
            raise HTTPException(status_code=404, detail="Record not found")
    return row


def serialize_attachment(row: m.MktAttachment) -> dict:
    return {
        "id": row.id,
        "owner_type": row.owner_type,
        "owner_id": row.owner_id,
        "kind": row.kind,
        "filename": row.filename,
        "content_type": row.content_type,
        "size": row.size,
        "caption": row.caption,
        "uploaded_by": row.user_id,
        "created_at": iso(row.created_at),
    }


async def list_attachments(db: AsyncSession, tenant_id: str, owner_type: str, owner_id: str) -> list[dict]:
    rows = (
        await db.execute(select(m.MktAttachment).where(m.MktAttachment.tenant_id == tenant_id, m.MktAttachment.owner_type == owner_type, m.MktAttachment.owner_id == owner_id).order_by(m.MktAttachment.created_at))
    ).scalars().all()
    return [serialize_attachment(r) for r in rows]


async def add_attachment(db: AsyncSession, tenant_id: str, *, owner_type: str, owner_id: str, kind: str, caption: str | None, authorised: bool, upload: UploadFile, user_id: str, marketer_id: str | None) -> m.MktAttachment:
    if kind not in KINDS:
        raise HTTPException(status_code=422, detail="Choose what the file is")
    owner = await _owner(db, tenant_id, owner_type, owner_id, marketer_id)
    if owner_type == "report" and owner.status == "approved":
        raise HTTPException(status_code=409, detail="An approved report cannot be changed")
    if kind in {"photo", "business_card"} and not authorised:
        raise HTTPException(status_code=422, detail="Confirm the business allowed this picture to be taken")
    count = (
        await db.execute(select(func.count()).select_from(m.MktAttachment).where(m.MktAttachment.tenant_id == tenant_id, m.MktAttachment.owner_type == owner_type, m.MktAttachment.owner_id == owner_id))
    ).scalar_one()
    if count >= MAX_FILES_PER_OWNER:
        raise HTTPException(status_code=409, detail=f"No more than {MAX_FILES_PER_OWNER} files on one record")
    stored = await storage.save_upload(tenant_id=tenant_id, category="field_marketing", upload=upload, allowed_types=ATTACHMENT_TYPES, max_bytes=MAX_FILE_BYTES)
    row = m.MktAttachment(tenant_id=tenant_id, user_id=user_id, owner_type=owner_type, owner_id=owner_id, kind=kind, storage_key=stored.key, filename=stored.original_filename[:200], content_type=stored.content_type, size=stored.size, caption=clean(caption, "Caption", 300), created_at=utcnow())
    db.add(row)
    await db.flush()
    await audit(db, tenant_id, user_id, "attachment_added", f"mkt_{owner_type}", owner_id, {"kind": kind, "file": row.filename})
    return row


async def get_attachment(db: AsyncSession, tenant_id: str, attachment_id: str, *, marketer_id: str | None) -> m.MktAttachment:
    row = await db.get(m.MktAttachment, attachment_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="File not found")
    await _owner(db, tenant_id, row.owner_type, row.owner_id, marketer_id)
    return row


async def delete_attachment(db: AsyncSession, row: m.MktAttachment, *, user_id: str, marketer_id: str | None) -> None:
    if marketer_id and row.user_id != marketer_id:
        raise HTTPException(status_code=403, detail="Only the person who added a file can remove it")
    if row.owner_type == "report":
        report = await db.get(m.MktReport, row.owner_id)
        if report and report.status == "approved":
            raise HTTPException(status_code=409, detail="An approved report cannot be changed")
    key = row.storage_key
    await db.delete(row)
    await db.flush()
    await audit(db, row.tenant_id, user_id, "attachment_removed", f"mkt_{row.owner_type}", row.owner_id, {"file": row.filename})
    storage.delete_key(key, tenant_id=row.tenant_id)
