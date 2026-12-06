"""Field marketing routes.

/field/...                      the marketer's own work. Every query is limited to the signed-in person.
/platform/field-marketing/...   the software owner and platform admins.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from zoneinfo import ZoneInfo

from app import field_accounts as accounts
from app import field_leads as leads
from app import field_perf as perf
from app import field_reports as reports
from app import field_visits as visits
from app import field_schemas as s
from app import models as m
from app import storage
from app.db import get_db
from app.field_access import is_house_workspace
from app.field_core import (
    audit,
    clean,
    get_settings,
    iso,
    local_day,
    marketer_rows,
    notify_user,
    require_marketer,
    serialize_settings,
    user_names,
    utcnow,
)
from app.rbac import FIELD_MARKETER_ROLE, FIELD_MARKETING_ADMIN_ROLES
from app.schemas import UuidIdValue
from app.security import current_claims, require_platform_permission


def env(data=None, message: str = "Operation completed successfully"):
    return {"success": True, "data": data, "message": message}


async def marketer(claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)) -> m.MktMarketer:
    """The signed-in field marketer's own profile. No one else gets in, whatever their permissions."""
    if claims.get("role") != FIELD_MARKETER_ROLE:
        raise HTTPException(status_code=403, detail="These screens are for field marketers")
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    if tenant is None or not is_house_workspace(tenant):
        raise HTTPException(status_code=403, detail="Field marketer accounts belong to Ribdigi House only")
    profile, _user = await require_marketer(db, claims["tenant_id"], claims["sub"], active=True)
    return profile


def _admin(action: str):
    base = require_platform_permission("field_marketing", action)

    async def dep(claims: dict = Depends(base), db: AsyncSession = Depends(get_db)) -> dict:
        if claims.get("role") not in FIELD_MARKETING_ADMIN_ROLES:
            raise HTTPException(status_code=403, detail="Only the software owner or a platform admin manages field marketing")
        tenant = await db.get(m.Tenant, claims["tenant_id"])
        if tenant is None or not is_house_workspace(tenant):
            raise HTTPException(status_code=403, detail="Field marketing is run from the Ribdigi House workspace")
        return claims

    return dep


READ, WRITE = _admin("read"), _admin("write")

me_router = APIRouter(prefix="/field", tags=["field-marketing"])
admin_router = APIRouter(prefix="/platform/field-marketing", tags=["field-marketing-admin"])

Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0, le=100000)]
Search = Annotated[str | None, Query(max_length=100)]


async def _today(db: AsyncSession, tenant_id: str) -> date:
    return local_day(await get_settings(db, tenant_id))


async def _range(db: AsyncSession, tenant_id: str, start: date | None, end: date | None) -> tuple[date, date]:
    today = await _today(db, tenant_id)
    end = end or today
    return start or end.replace(day=1), end


def _file(row: m.MktAttachment) -> Response:
    # Always a download: a stored file is never rendered inside the app's own origin.
    return storage.media_response(row.storage_key, tenant_id=row.tenant_id, as_attachment=True)


async def _detail(db: AsyncSession, row: m.MktProspect, *, marketer_id: str | None) -> dict:
    from sqlalchemy import select

    events = (
        await db.execute(select(m.MktEvent).where(m.MktEvent.prospect_id == row.id).order_by(m.MktEvent.at.desc()).limit(300))
    ).scalars().all()
    tasks = (await db.execute(select(m.MktTask).where(m.MktTask.prospect_id == row.id).order_by(m.MktTask.due_at.desc()).limit(100))).scalars().all()
    conversion = await leads.conversion_of(db, row)
    names = await user_names(
        db,
        row.tenant_id,
        [e.user_id for e in events] + [t.assigned_to for t in tasks] + ([conversion.converted_by, conversion.registered_by] if conversion else []),
    )
    conv = leads.serialize_conversion(conversion, names, row.business_name) if conversion else None
    if conv and marketer_id:
        # Which company it became and what it pays stay with the owner unless the sale is theirs.
        for key in ("customer_tenant_id", "customer_slug", "notes"):
            conv.pop(key, None)
        if conversion.converted_by != marketer_id:
            conv.pop("value", None)
    return {
        **await leads.serialize_one(db, row),
        "events": [
            {"id": e.id, "kind": e.kind, "body": e.body, "from": e.from_value, "to": e.to_value, "important": bool(e.important), "by": names.get(e.user_id), "at": iso(e.at)}
            for e in events
        ],
        "tasks": [leads.serialize_task(t, row, names) for t in tasks if not marketer_id or t.assigned_to == marketer_id],
        # A marketer sees their own visits here, never another person's movements.
        "visits": await visits.list_visits(db, row.tenant_id, prospect_id=row.id, user_id=marketer_id, limit=50),
        "attachments": await reports.list_attachments(db, row.tenant_id, "prospect", row.id),
        "conversion": conv,
    }


# =========================================================================================
# The marketer
# =========================================================================================


@me_router.get("/me")
async def my_profile(profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    settings = await get_settings(db, profile.tenant_id)
    user = await db.get(m.User, profile.user_id)
    return env(
        {
            "profile": await accounts.serialize_marketer(db, profile, user),
            "sharing": await visits.sharing_state(db, profile, settings),
            "settings": {k: serialize_settings(settings)[k] for k in ("timezone", "work_start", "work_end", "work_days", "ping_retention_days", "location_retention_days")},
        }
    )


@me_router.post("/notice")
async def accept_notice(profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    await visits.accept_notice(db, profile)
    state = await visits.sharing_state(db, profile, await get_settings(db, profile.tenant_id))
    await db.commit()
    return env(state, "Notice accepted")


@me_router.post("/sharing")
async def my_sharing(payload: s.SharingBody, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    await visits.set_sharing(db, profile, payload.enabled)
    state = await visits.sharing_state(db, profile, await get_settings(db, profile.tenant_id))
    await db.commit()
    return env(state, "Live sharing switched on" if payload.enabled else "Live sharing switched off")


@me_router.post("/pings")
async def my_pings(payload: s.Pings, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    result = await visits.record_pings(db, profile, payload.points)
    await db.commit()
    return env(result)


@me_router.get("/dashboard")
async def my_dashboard(profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    data = await perf.dashboard(db, profile.tenant_id, profile.user_id)
    await db.commit()
    return env(data)


@me_router.get("/attendance")
async def my_attendance(profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db), limit: Limit = 60):
    return env(await visits.list_attendance(db, profile.tenant_id, user_id=profile.user_id, limit=limit))


@me_router.post("/attendance/check-in")
async def my_check_in(payload: s.DutyPress, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await visits.check_in(db, profile, payload)
    data = visits.serialize_attendance(row)
    await db.commit()
    return env(data, "Checked in")


@me_router.post("/attendance/check-out")
async def my_check_out(payload: s.DutyPress, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await visits.check_out(db, profile, payload)
    data = visits.serialize_attendance(row)
    data["report_needed"] = (
        await reports.list_reports(db, profile.tenant_id, user_id=profile.user_id, start=row.work_date, end=row.work_date)
    ) == []
    await db.commit()
    return env(data, "Checked out")


@me_router.get("/prospects")
async def my_prospects(
    profile: m.MktMarketer = Depends(marketer),
    db: AsyncSession = Depends(get_db),
    status: s.StatusValue | None = None,
    priority: s.PriorityValue | None = None,
    q: Search = None,
    limit: Limit = 50,
    offset: Offset = 0,
):
    return env(await leads.list_prospects(db, profile.tenant_id, marketer_id=profile.user_id, status=status, priority=priority, q=q, limit=limit, offset=offset))


@me_router.post("/prospects")
async def my_register(payload: s.ProspectCreate, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await leads.register(db, profile.tenant_id, payload, actor_id=profile.user_id, marketer_id=profile.user_id)
    data = await leads.serialize_one(db, row)
    await db.commit()
    return env(data, "Business registered")


async def _mine(db: AsyncSession, profile: m.MktMarketer, prospect_id: str) -> m.MktProspect:
    return await leads.get_prospect(db, profile.tenant_id, prospect_id, marketer_id=profile.user_id)


@me_router.get("/prospects/{prospect_id}")
async def my_prospect(prospect_id: UuidIdValue, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    return env(await _detail(db, await _mine(db, profile, prospect_id), marketer_id=profile.user_id))


@me_router.patch("/prospects/{prospect_id}")
async def my_prospect_update(prospect_id: UuidIdValue, payload: s.ProspectUpdate, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await leads.update(db, await _mine(db, profile, prospect_id), payload, actor_id=profile.user_id, marketer_id=profile.user_id)
    data = await leads.serialize_one(db, row)
    await db.commit()
    return env(data, "Saved")


@me_router.post("/prospects/{prospect_id}/status")
async def my_status(prospect_id: UuidIdValue, payload: s.StatusBody, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await _mine(db, profile, prospect_id)
    await leads.change_status(db, row, payload.status, note=payload.note, actor_id=profile.user_id, marketer_id=profile.user_id)
    data = await leads.serialize_one(db, row)
    await db.commit()
    return env(data, "Status updated")


@me_router.post("/prospects/{prospect_id}/interactions")
async def my_interaction(prospect_id: UuidIdValue, payload: s.InteractionBody, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    await leads.record_interaction(db, await _mine(db, profile, prospect_id), payload, actor_id=profile.user_id, marketer_id=profile.user_id)
    await db.commit()
    return env(None, "Recorded")


@me_router.post("/prospects/{prospect_id}/won")
async def my_won(prospect_id: UuidIdValue, payload: s.WonBody, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    await leads.claim_won(db, await _mine(db, profile, prospect_id), payload.note, marketer_id=profile.user_id)
    await db.commit()
    return env(None, "Sent to the software owner to confirm")


@me_router.get("/tasks")
async def my_tasks(
    profile: m.MktMarketer = Depends(marketer),
    db: AsyncSession = Depends(get_db),
    status: Annotated[str | None, Query(pattern="^(open|done|cancelled)$")] = "open",
    kind: s.TaskKindValue | None = None,
):
    return env(await leads.list_tasks(db, profile.tenant_id, marketer_id=profile.user_id, status=status, kind=kind))


@me_router.post("/tasks")
async def my_task_create(payload: s.TaskCreate, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await _mine(db, profile, payload.prospect_id)
    task = await leads.create_task(db, row, payload, actor_id=profile.user_id, marketer_id=profile.user_id)
    data = leads.serialize_task(task, row, await user_names(db, profile.tenant_id, [task.assigned_to]))
    await db.commit()
    return env(data, "Scheduled")


@me_router.post("/tasks/{task_id}/done")
async def my_task_done(task_id: UuidIdValue, payload: s.TaskClose, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    task, row = await leads.get_task(db, profile.tenant_id, task_id, marketer_id=profile.user_id)
    await leads.close_task(db, task, row, done=True, note=payload.note, actor_id=profile.user_id)
    await db.commit()
    return env(None, "Marked done")


@me_router.post("/tasks/{task_id}/cancel")
async def my_task_cancel(task_id: UuidIdValue, payload: s.TaskClose, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    task, row = await leads.get_task(db, profile.tenant_id, task_id, marketer_id=profile.user_id)
    await leads.close_task(db, task, row, done=False, note=payload.note, actor_id=profile.user_id)
    await db.commit()
    return env(None, "Cancelled")


@me_router.post("/tasks/{task_id}/reschedule")
async def my_task_move(task_id: UuidIdValue, payload: s.TaskMove, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    task, row = await leads.get_task(db, profile.tenant_id, task_id, marketer_id=profile.user_id)
    await leads.reschedule_task(db, task, row, payload.due_at, actor_id=profile.user_id)
    await db.commit()
    return env(None, "Rescheduled")


@me_router.get("/visits")
async def my_visits(
    profile: m.MktMarketer = Depends(marketer),
    db: AsyncSession = Depends(get_db),
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    limit: Limit = 100,
):
    return env(await visits.list_visits(db, profile.tenant_id, user_id=profile.user_id, start=start, end=end, limit=limit))


@me_router.post("/visits/check-in")
async def my_visit_in(payload: s.VisitStart, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row, prospect = await visits.visit_check_in(db, profile, payload)
    data = visits.serialize_visit(row, prospect)
    await db.commit()
    return env(data, "Visit started")


@me_router.post("/visits/{visit_id}/check-out")
async def my_visit_out(visit_id: UuidIdValue, payload: s.VisitEnd, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row, prospect = await visits.visit_check_out(db, profile, visit_id, payload)
    data = visits.serialize_visit(row, prospect)
    await db.commit()
    return env(data, "Visit completed")


@me_router.get("/plan")
async def my_plan(profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db), day: date | None = None):
    return env(await visits.list_plan(db, profile.tenant_id, user_id=profile.user_id, day=day or await _today(db, profile.tenant_id)))


@me_router.post("/plan")
async def my_plan_add(payload: s.PlanBody, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    added = await visits.add_plan(db, profile.tenant_id, profile.user_id, payload, actor_id=profile.user_id, by_admin=False)
    await db.commit()
    return env({"added": added}, "Added to your schedule")


@me_router.delete("/plan/{plan_id}")
async def my_plan_remove(plan_id: UuidIdValue, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    await visits.remove_plan(db, profile.tenant_id, plan_id, marketer_id=profile.user_id, actor_id=profile.user_id)
    await db.commit()
    return env(None, "Removed")


@me_router.post("/plan/optimise")
async def my_plan_optimise(payload: s.OptimiseBody, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    data = await visits.optimise_plan(db, profile.tenant_id, profile.user_id, payload.visit_date, payload.start)
    await db.commit()
    return env(data, "Ordered nearest first")


@me_router.get("/reports")
async def my_reports(profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db), limit: Limit = 60):
    return env(await reports.list_reports(db, profile.tenant_id, user_id=profile.user_id, limit=limit))


@me_router.get("/reports/preview")
async def my_report_preview(profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db), day: date | None = None):
    day = day or await _today(db, profile.tenant_id)
    return env({"date": day.isoformat(), "totals": await reports.day_totals(db, profile.tenant_id, profile.user_id, day)})


@me_router.post("/reports")
async def my_report_submit(payload: s.ReportBody, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await reports.submit(db, profile.tenant_id, profile.user_id, payload)
    data = await reports.report_detail(db, row)
    await db.commit()
    return env(data, "Report sent")


@me_router.get("/reports/{report_id}")
async def my_report(report_id: UuidIdValue, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    return env(await reports.report_detail(db, await reports.get_report(db, profile.tenant_id, report_id, marketer_id=profile.user_id)))


@me_router.get("/performance")
async def my_performance(
    profile: m.MktMarketer = Depends(marketer),
    db: AsyncSession = Depends(get_db),
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
):
    start, end = await _range(db, profile.tenant_id, start, end)
    data = await perf.performance(db, profile.tenant_id, start=start, end=end, user_id=profile.user_id)
    mine = data["rows"][0] if data["rows"] else data["team"]
    mine.pop("rank", None)
    return env(
        {
            "from": data["from"],
            "to": data["to"],
            "figures": mine,
            "weights": data["weights"],
            "trend": await perf.trend(db, profile.tenant_id, user_id=profile.user_id),
            "targets": await perf.target_progress(db, profile.tenant_id, user_id=profile.user_id),
            "conversions": [
                {k: v for k, v in c.items() if k not in ("customer_tenant_id", "customer_slug", "notes", "paid_to_date")}
                for c in await leads.list_conversions(db, profile.tenant_id, converted_by=profile.user_id)
            ],
        }
    )


@me_router.post("/attachments")
async def my_attach(
    owner_type: Annotated[str, Form(pattern="^(report|prospect|visit)$")],
    owner_id: Annotated[UuidIdValue, Form()],
    kind: Annotated[str, Form(max_length=20)],
    file: Annotated[UploadFile, File()],
    caption: Annotated[str | None, Form(max_length=300)] = None,
    authorised: Annotated[bool, Form()] = False,
    profile: m.MktMarketer = Depends(marketer),
    db: AsyncSession = Depends(get_db),
):
    row = await reports.add_attachment(db, profile.tenant_id, owner_type=owner_type, owner_id=owner_id, kind=kind, caption=caption, authorised=authorised, upload=file, user_id=profile.user_id, marketer_id=profile.user_id)
    data = reports.serialize_attachment(row)
    await db.commit()
    return env(data, "File added")


@me_router.get("/attachments/{attachment_id}")
async def my_attachment(attachment_id: UuidIdValue, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    return _file(await reports.get_attachment(db, profile.tenant_id, attachment_id, marketer_id=profile.user_id))


@me_router.delete("/attachments/{attachment_id}")
async def my_attachment_remove(attachment_id: UuidIdValue, profile: m.MktMarketer = Depends(marketer), db: AsyncSession = Depends(get_db)):
    row = await reports.get_attachment(db, profile.tenant_id, attachment_id, marketer_id=profile.user_id)
    await reports.delete_attachment(db, row, user_id=profile.user_id, marketer_id=profile.user_id)
    await db.commit()
    return env(None, "Removed")


# =========================================================================================
# The software owner
# =========================================================================================


@admin_router.get("/overview")
async def overview(claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    data = await perf.overview(db, claims["tenant_id"])
    await db.commit()
    return env(data)


@admin_router.get("/live")
async def live(claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    data = await visits.live(db, claims["tenant_id"])
    await db.commit()
    return env(data)


@admin_router.get("/marketers")
async def marketers(claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    return env(await accounts.list_marketers(db, claims["tenant_id"]))


@admin_router.post("/marketers")
async def marketer_create(payload: s.MarketerCreate, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    profile, user = await accounts.create_marketer(db, claims["tenant_id"], payload, actor_id=claims["sub"])
    data = await accounts.serialize_marketer(db, profile, user)
    await db.commit()
    data["welcome_email"] = await _welcome(db, claims["tenant_id"], user)
    return env(data, "Field marketer created")


async def _welcome(db: AsyncSession, tenant_id: str, user: m.User) -> dict:
    """Send the sign-in name by email. The password is never emailed: the owner hands it over."""
    from app import emailer

    tenant = await db.get(m.Tenant, tenant_id)
    body = (
        f"Hello {user.full_name},\n\nA field marketer account has been created for you at Ribdigi House.\n"
        f"Sign in on the User tab with your username: {user.username}\n"
        "Your manager will give you your password. You can change it with 'Forgot password'."
    )
    try:
        result = await emailer.send_notification_email(to=user.email, title="Your Ribdigi field marketer account", message=body, category="staff_account", tenant=tenant)
        return {"sent": bool(result.sent), "mode": result.mode}
    except Exception:  # noqa: BLE001 - the account exists whether or not mail works
        return {"sent": False, "mode": "error"}


@admin_router.get("/marketers/{user_id}")
async def marketer_detail(user_id: UuidIdValue, claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    tenant_id = claims["tenant_id"]
    profile, user = await require_marketer(db, tenant_id, user_id)
    today = await _today(db, tenant_id)
    figures = await perf.performance(db, tenant_id, start=today.replace(day=1), end=today, user_id=user_id)
    data = {
        "profile": await accounts.serialize_marketer(db, profile, user),
        "month": figures["rows"][0] if figures["rows"] else figures["team"],
        "trend": await perf.trend(db, tenant_id, user_id=user_id),
        "targets": await perf.target_progress(db, tenant_id, user_id=user_id),
        "pipeline": await perf.pipeline(db, tenant_id, user_id=user_id),
        "attendance": await visits.list_attendance(db, tenant_id, user_id=user_id, limit=30),
        "visits": await visits.list_visits(db, tenant_id, user_id=user_id, limit=30),
        "reports": await reports.list_reports(db, tenant_id, user_id=user_id, limit=30),
        "conversions": await leads.list_conversions(db, tenant_id, converted_by=user_id),
    }
    await db.commit()
    return env(data)


@admin_router.patch("/marketers/{user_id}")
async def marketer_update(user_id: UuidIdValue, payload: s.MarketerUpdate, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    profile, user = await accounts.update_marketer(db, claims["tenant_id"], user_id, payload, actor_id=claims["sub"])
    data = await accounts.serialize_marketer(db, profile, user)
    await db.commit()
    return env(data, "Saved")


@admin_router.post("/marketers/{user_id}/active")
async def marketer_active(user_id: UuidIdValue, payload: s.ActiveBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    profile, user = await accounts.set_active(db, claims["tenant_id"], user_id, payload.is_active, actor_id=claims["sub"])
    data = await accounts.serialize_marketer(db, profile, user)
    await db.commit()
    return env(data, "Account activated" if payload.is_active else "Account deactivated")


@admin_router.post("/marketers/{user_id}/password")
async def marketer_password(user_id: UuidIdValue, payload: s.PasswordBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    await accounts.reset_password(db, claims["tenant_id"], user_id, payload.password, actor_id=claims["sub"])
    await db.commit()
    return env(None, "Password reset. The marketer has been signed out everywhere.")


@admin_router.post("/marketers/{user_id}/photo")
async def marketer_photo(user_id: UuidIdValue, file: Annotated[UploadFile, File()], claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    profile, _user = await require_marketer(db, claims["tenant_id"], user_id)
    stored = await storage.save_upload(tenant_id=claims["tenant_id"], category="field_photos", upload=file, allowed_types=frozenset({"image/png", "image/jpeg", "image/webp"}), max_bytes=4_000_000)
    old, profile.photo_key = profile.photo_key, stored.key
    await audit(db, claims["tenant_id"], claims["sub"], "marketer_photo_changed", "mkt_marketer", user_id)
    await db.commit()
    if old:
        storage.delete_key(old, tenant_id=claims["tenant_id"])
    return env(None, "Photo saved")


@admin_router.get("/marketers/{user_id}/photo")
async def marketer_photo_get(user_id: UuidIdValue, claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    profile, _user = await require_marketer(db, claims["tenant_id"], user_id)
    if not profile.photo_key:
        raise HTTPException(status_code=404, detail="No photo")
    return storage.media_response(profile.photo_key, tenant_id=claims["tenant_id"])


@admin_router.get("/marketers/{user_id}/trail")
async def marketer_trail(user_id: UuidIdValue, claims=Depends(READ), db: AsyncSession = Depends(get_db), day: date | None = None):
    data = await visits.trail(db, claims["tenant_id"], user_id, day or await _today(db, claims["tenant_id"]), viewer_id=claims["sub"])
    await db.commit()
    return env(data)


@admin_router.post("/marketers/{user_id}/erase-locations")
async def marketer_erase(user_id: UuidIdValue, payload: s.EraseBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    counts = await visits.erase_locations(db, claims["tenant_id"], user_id, before=payload.before, reason=payload.reason, actor_id=claims["sub"])
    await db.commit()
    return env(counts, "Location history deleted")


@admin_router.get("/territories")
async def territories(claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    return env(await accounts.list_territories(db, claims["tenant_id"]))


@admin_router.post("/territories")
async def territory_create(payload: s.TerritoryBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    territory_id = await accounts.save_territory(db, claims["tenant_id"], payload, territory_id=None, actor_id=claims["sub"])
    await db.commit()
    return env({"id": territory_id}, "Territory saved")


@admin_router.put("/territories/{territory_id}")
async def territory_update(territory_id: UuidIdValue, payload: s.TerritoryBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    await accounts.save_territory(db, claims["tenant_id"], payload, territory_id=territory_id, actor_id=claims["sub"])
    await db.commit()
    return env({"id": territory_id}, "Territory saved")


@admin_router.get("/prospects")
async def prospects(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    status: s.StatusValue | None = None,
    priority: s.PriorityValue | None = None,
    q: Search = None,
    territory_id: UuidIdValue | None = None,
    assigned_to: UuidIdValue | None = None,
    unassigned: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
):
    return env(await leads.list_prospects(db, claims["tenant_id"], marketer_id=None, status=status, priority=priority, q=q, territory_id=territory_id, assigned_to=assigned_to, unassigned=unassigned, limit=limit, offset=offset))


@admin_router.post("/prospects")
async def prospect_create(payload: s.AdminProspectCreate, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.register(db, claims["tenant_id"], payload, actor_id=claims["sub"], marketer_id=None)
    data = await leads.serialize_one(db, row)
    await db.commit()
    return env(data, "Lead created")


@admin_router.post("/prospects/assign")
async def prospect_assign(payload: s.AssignBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    moved = await leads.assign(db, claims["tenant_id"], payload.prospect_ids, payload.to_user_id, reason=payload.reason, actor_id=claims["sub"])
    await db.commit()
    return env({"moved": moved}, f"{moved} lead{'s' if moved != 1 else ''} reassigned")


@admin_router.get("/prospects/{prospect_id}")
async def prospect_detail(prospect_id: UuidIdValue, claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    return env(await _detail(db, await leads.get_prospect(db, claims["tenant_id"], prospect_id), marketer_id=None))


@admin_router.patch("/prospects/{prospect_id}")
async def prospect_update(prospect_id: UuidIdValue, payload: s.AdminProspectUpdate, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.update(db, await leads.get_prospect(db, claims["tenant_id"], prospect_id), payload, actor_id=claims["sub"], marketer_id=None)
    data = await leads.serialize_one(db, row)
    await db.commit()
    return env(data, "Saved")


@admin_router.post("/prospects/{prospect_id}/status")
async def prospect_status(prospect_id: UuidIdValue, payload: s.StatusBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.get_prospect(db, claims["tenant_id"], prospect_id)
    await leads.change_status(db, row, payload.status, note=payload.note, actor_id=claims["sub"], marketer_id=None)
    data = await leads.serialize_one(db, row)
    await db.commit()
    return env(data, "Status updated")


@admin_router.post("/prospects/{prospect_id}/interactions")
async def prospect_interaction(prospect_id: UuidIdValue, payload: s.InteractionBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.get_prospect(db, claims["tenant_id"], prospect_id)
    await leads.record_interaction(db, row, payload, actor_id=claims["sub"], marketer_id=None)
    await db.commit()
    return env(None, "Recorded")


@admin_router.post("/prospects/{prospect_id}/convert")
async def prospect_convert(prospect_id: UuidIdValue, payload: s.ConvertBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.get_prospect(db, claims["tenant_id"], prospect_id)
    await leads.convert(db, row, payload, actor_id=claims["sub"])
    data = await _detail(db, row, marketer_id=None)
    await db.commit()
    return env(data, "Conversion recorded")


@admin_router.post("/prospects/{prospect_id}/convert/link")
async def prospect_link(prospect_id: UuidIdValue, payload: s.LinkBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.get_prospect(db, claims["tenant_id"], prospect_id)
    await leads.link_conversion(db, row, payload.customer_ref, actor_id=claims["sub"])
    data = await _detail(db, row, marketer_id=None)
    await db.commit()
    return env(data, "Company linked")


@admin_router.post("/prospects/{prospect_id}/convert/remove")
async def prospect_unconvert(prospect_id: UuidIdValue, payload: s.ReasonBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.get_prospect(db, claims["tenant_id"], prospect_id)
    await leads.void_conversion(db, row, payload.reason, actor_id=claims["sub"])
    data = await _detail(db, row, marketer_id=None)
    await db.commit()
    return env(data, "Conversion removed")


@admin_router.get("/companies")
async def companies(claims=Depends(WRITE), db: AsyncSession = Depends(get_db), q: Search = None):
    return env(await leads.company_options(db, claims["tenant_id"], q))


@admin_router.get("/conversions")
async def conversions(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    user_id: UuidIdValue | None = None,
):
    return env(await leads.list_conversions(db, claims["tenant_id"], start=start, end=end, converted_by=user_id))


@admin_router.get("/tasks")
async def tasks(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    status: Annotated[str | None, Query(pattern="^(open|done|cancelled)$")] = "open",
    kind: s.TaskKindValue | None = None,
):
    return env(await leads.list_tasks(db, claims["tenant_id"], marketer_id=None, status=status, kind=kind, limit=300))


@admin_router.post("/tasks")
async def task_create(payload: s.TaskCreate, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await leads.get_prospect(db, claims["tenant_id"], payload.prospect_id)
    await leads.create_task(db, row, payload, actor_id=claims["sub"], marketer_id=None)
    await db.commit()
    return env(None, "Scheduled")


@admin_router.get("/attendance")
async def attendance(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    user_id: UuidIdValue | None = None,
):
    return env(await visits.list_attendance(db, claims["tenant_id"], user_id=user_id, start=start, end=end))


@admin_router.get("/visits")
async def all_visits(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    user_id: UuidIdValue | None = None,
    flagged: bool = False,
    limit: Limit = 200,
):
    return env(await visits.list_visits(db, claims["tenant_id"], user_id=user_id, start=start, end=end, flagged=flagged, limit=limit))


@admin_router.get("/plan")
async def plan(claims=Depends(READ), db: AsyncSession = Depends(get_db), day: date | None = None, user_id: UuidIdValue | None = None):
    return env(await visits.list_plan(db, claims["tenant_id"], user_id=user_id, day=day or await _today(db, claims["tenant_id"])))


@admin_router.post("/plan")
async def plan_add(payload: s.AdminPlanBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    added = await visits.add_plan(db, claims["tenant_id"], payload.user_id, payload, actor_id=claims["sub"], by_admin=True)
    await db.commit()
    return env({"added": added}, f"{added} visit{'s' if added != 1 else ''} scheduled")


@admin_router.delete("/plan/{plan_id}")
async def plan_remove(plan_id: UuidIdValue, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    await visits.remove_plan(db, claims["tenant_id"], plan_id, marketer_id=None, actor_id=claims["sub"])
    await db.commit()
    return env(None, "Removed")


@admin_router.get("/reports")
async def all_reports(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    status: s.ReportStatusValue | None = None,
    user_id: UuidIdValue | None = None,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
):
    return env(await reports.list_reports(db, claims["tenant_id"], status=status, user_id=user_id, start=start, end=end))


@admin_router.get("/reports/{report_id}")
async def report(report_id: UuidIdValue, claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    return env(await reports.report_detail(db, await reports.get_report(db, claims["tenant_id"], report_id, marketer_id=None)))


@admin_router.post("/reports/{report_id}/review")
async def report_review(report_id: UuidIdValue, payload: s.ReviewBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    row = await reports.get_report(db, claims["tenant_id"], report_id, marketer_id=None)
    await reports.review(db, row, payload.decision, payload.note, actor_id=claims["sub"])
    data = await reports.report_detail(db, row)
    await db.commit()
    return env(data, "Decision recorded")


@admin_router.get("/attachments/{attachment_id}")
async def attachment(attachment_id: UuidIdValue, claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    return _file(await reports.get_attachment(db, claims["tenant_id"], attachment_id, marketer_id=None))


@admin_router.get("/targets")
async def targets(claims=Depends(READ), db: AsyncSession = Depends(get_db), user_id: UuidIdValue | None = None):
    data = await perf.target_progress(db, claims["tenant_id"], user_id=user_id)
    await db.commit()
    return env(data)


@admin_router.post("/targets")
async def targets_set(payload: s.TargetBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    changed = await perf.set_targets(db, claims["tenant_id"], payload, actor_id=claims["sub"])
    await db.commit()
    return env({"changed": changed}, "Targets saved")


@admin_router.delete("/targets/{target_id}")
async def target_remove(target_id: UuidIdValue, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    await perf.delete_target(db, claims["tenant_id"], target_id, actor_id=claims["sub"])
    await db.commit()
    return env(None, "Target removed")


@admin_router.get("/performance")
async def performance(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    user_id: UuidIdValue | None = None,
    territory_id: UuidIdValue | None = None,
):
    tenant_id = claims["tenant_id"]
    start, end = await _range(db, tenant_id, start, end)
    data = await perf.performance(db, tenant_id, start=start, end=end, user_id=user_id, territory_id=territory_id)
    data["territories"] = await perf.by_territory(db, tenant_id, start, end)
    data["trend"] = await perf.trend(db, tenant_id, user_id=user_id)
    await db.commit()
    return env(data)


@admin_router.get("/performance/export")
async def performance_export(
    claims=Depends(READ),
    db: AsyncSession = Depends(get_db),
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    user_id: UuidIdValue | None = None,
    territory_id: UuidIdValue | None = None,
):
    tenant_id = claims["tenant_id"]
    start, end = await _range(db, tenant_id, start, end)
    data = await perf.performance(db, tenant_id, start=start, end=end, user_id=user_id, territory_id=territory_id)
    await audit(db, tenant_id, claims["sub"], "performance_exported", "mkt_report", None, {"from": data["from"], "to": data["to"]})
    await db.commit()
    return Response(
        content=perf.to_csv(data).encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="field-performance-{data["from"]}-to-{data["to"]}.csv"'},
    )


@admin_router.get("/settings")
async def settings_get(claims=Depends(READ), db: AsyncSession = Depends(get_db)):
    data = serialize_settings(await get_settings(db, claims["tenant_id"]))
    await db.commit()
    return env(data)


@admin_router.put("/settings")
async def settings_put(payload: s.SettingsBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    try:
        ZoneInfo(payload.timezone)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="Unknown timezone") from exc
    if payload.work_end <= payload.work_start:
        raise HTTPException(status_code=422, detail="Working hours must end after they start, on the same day")
    row = await get_settings(db, claims["tenant_id"])
    before = serialize_settings(row)
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    row.updated_by, row.updated_at = claims["sub"], utcnow()
    after = serialize_settings(row)
    await audit(db, claims["tenant_id"], claims["sub"], "settings_changed", "mkt_settings", row.id, {k: [before[k], after[k]] for k in after if before[k] != after[k]})
    await db.commit()
    return env(after, "Settings saved")


@admin_router.post("/announcements")
async def announce(payload: s.AnnounceBody, claims=Depends(WRITE), db: AsyncSession = Depends(get_db)):
    tenant_id = claims["tenant_id"]
    active = [u.id for _p, u in await marketer_rows(db, tenant_id, active_only=True)]
    chosen = [u for u in active if payload.user_ids is None or u in payload.user_ids]
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose at least one active marketer")
    title = clean(payload.title, "Title", 120, required=True)
    message = clean(payload.message, "Message", 900, required=True)
    for user_id in chosen:
        await notify_user(db, tenant_id, user_id, title, message, entity_type="mkt_announcement")
    await audit(db, tenant_id, claims["sub"], "announcement_sent", "mkt_announcement", None, {"title": title, "recipients": len(chosen)})
    await db.commit()
    return env({"sent": len(chosen)}, f"Sent to {len(chosen)} marketer{'s' if len(chosen) != 1 else ''}")
