"""Prospects, their timeline, follow-ups, assignment and conversion into paying customers.

A marketer works only the leads assigned to them. Anyone else's lead answers "not found", and a
duplicate registration says only that the business is already registered.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import desk_routing
from app import models as m
from app.field_accounts import territory_ids_of, territory_names
from app.field_core import (
    CLOSED,
    IMPORTANT_STATUSES,
    MARKETER_STATUSES,
    QUALIFIED,
    audit,
    clean,
    coords,
    get_settings,
    iso,
    local,
    local_day,
    lock,
    name_key,
    normalize_phone,
    notify_admins,
    notify_user,
    place_key,
    require_marketer,
    to_utc,
    user_names,
    utcnow,
)
from app.honesty import money_json

TEXT_FIELDS = (
    ("category", 80),
    ("location", 200),
    ("digital_address", 40),
    ("physical_address", 400),
    ("region", 80),
    ("district", 120),
    ("contact_name", 150),
    ("contact_position", 120),
    ("website", 255),
    ("social_links", 500),
    ("interested_in", 500),
    ("current_software", 200),
    ("challenges", 4000),
    ("requirements", 4000),
)
PLAIN_FIELDS = ("industry", "business_size", "erp_interest", "branch_count", "potential", "potential_value", "source", "priority")
TASK_LABELS = {"follow_up": "Follow-up", "demo": "Demonstration", "meeting": "Meeting"}


def status_label(value: str) -> str:
    return value.replace("_", " ").capitalize()


def serialize_prospect(row: m.MktProspect, names: dict, territories: dict) -> dict:
    out = {
        key: getattr(row, key)
        for key in (
            "id",
            "reference",
            "business_name",
            *(f for f, _ in TEXT_FIELDS),
            "industry",
            "business_size",
            "phone",
            "whatsapp",
            "alt_phone",
            "email",
            "erp_interest",
            "branch_count",
            "potential",
            "source",
            "priority",
            "status",
            "registered_by",
            "assigned_to",
            "territory_id",
        )
    }
    out.update(
        potential_value=money_json(row.potential_value) if row.potential_value is not None else None,
        coordinates=coords(row.latitude, row.longitude, row.accuracy_m),
        registered_by_name=names.get(row.registered_by),
        assigned_to_name=names.get(row.assigned_to) if row.assigned_to else None,
        territory=territories.get(row.territory_id) if row.territory_id else None,
        status_label=status_label(row.status),
        created_at=iso(row.created_at),
        status_changed_at=iso(row.status_changed_at),
        last_interaction_at=iso(row.last_interaction_at),
        next_follow_up_at=iso(row.next_follow_up_at),
    )
    return out


async def _serialize_many(db: AsyncSession, tenant_id: str, rows: list[m.MktProspect]) -> list[dict]:
    names = await user_names(db, tenant_id, [r.assigned_to for r in rows] + [r.registered_by for r in rows])
    territories = await territory_names(db, tenant_id)
    return [serialize_prospect(r, names, territories) for r in rows]


async def serialize_one(db: AsyncSession, row: m.MktProspect) -> dict:
    return (await _serialize_many(db, row.tenant_id, [row]))[0]


async def get_prospect(db: AsyncSession, tenant_id: str, prospect_id: str, *, marketer_id: str | None = None) -> m.MktProspect:
    row = await db.get(m.MktProspect, prospect_id)
    if row is None or row.tenant_id != tenant_id or (marketer_id and row.assigned_to != marketer_id):
        raise HTTPException(status_code=404, detail="Lead not found")
    return row


# --- duplicates -------------------------------------------------------------------------


async def find_duplicates(
    db: AsyncSession,
    tenant_id: str,
    *,
    phones: set[str],
    email: str | None,
    business_name: str | None,
    district: str | None,
    exclude_id: str | None = None,
) -> tuple[list[m.MktProspect], list[m.MktProspect]]:
    """(certain matches by phone or email, likely matches by business name in the same district)."""
    base = select(m.MktProspect).where(m.MktProspect.tenant_id == tenant_id)
    if exclude_id:
        base = base.where(m.MktProspect.id != exclude_id)
    certain: dict[str, m.MktProspect] = {}
    clauses = []
    if phones:
        wanted = sorted(phones)
        clauses += [m.MktProspect.phone.in_(wanted), m.MktProspect.whatsapp.in_(wanted), m.MktProspect.alt_phone.in_(wanted)]
    if email:
        clauses.append(m.MktProspect.email_key == email)
    if clauses:
        for row in (await db.execute(base.where(or_(*clauses)).limit(10))).scalars():
            certain[row.id] = row
    likely: list[m.MktProspect] = []
    key = name_key(business_name or "")
    if key:
        here = place_key(district)
        for row in (await db.execute(base.where(m.MktProspect.name_key == key).limit(20))).scalars():
            there = place_key(row.district)
            if row.id not in certain and (not here or not there or here == there):
                likely.append(row)
    return list(certain.values()), likely


async def _duplicate_error(db: AsyncSession, code: str, rows: list[m.MktProspect], marketer_id: str | None) -> HTTPException:
    mine = [r for r in rows if marketer_id and r.assigned_to == marketer_id]
    visible = rows if marketer_id is None else mine
    if code == "DUPLICATE_PROSPECT":
        message = "A business with this phone number or email is already registered."
    else:
        message = "A business with this name is already registered in this district. Confirm only if it is a different business."
    if marketer_id and not mine:
        message += " Ask your manager if it should be assigned to you."
    matches = []
    if visible:
        names = await user_names(db, rows[0].tenant_id, [r.assigned_to for r in visible])
        matches = [
            {
                "id": r.id,
                "reference": r.reference,
                "business_name": r.business_name,
                "district": r.district,
                "assigned_to_name": names.get(r.assigned_to) if r.assigned_to else None,
            }
            for r in visible
        ]
    return HTTPException(status_code=409, detail={"code": code, "message": message, "matches": matches})


def _contact_values(data: dict, current: m.MktProspect | None = None) -> dict:
    out = {}
    for field, label in (("phone", "Primary phone"), ("whatsapp", "WhatsApp number"), ("alt_phone", "Alternative number")):
        if field in data:
            out[field] = normalize_phone(data[field], label)
        elif current is not None:
            out[field] = getattr(current, field)
        else:
            out[field] = None
    if "email" in data:
        out["email"] = str(data["email"]).strip().lower() if data["email"] else None
    else:
        out["email"] = current.email if current is not None else None
    return out


async def _next_reference(db: AsyncSession, tenant_id: str) -> str:
    prefix = f"LD-{utcnow().year}-"
    last = (
        await db.execute(
            select(func.max(m.MktProspect.reference)).where(
                m.MktProspect.tenant_id == tenant_id, m.MktProspect.reference.like(f"{prefix}%")
            )
        )
    ).scalar_one_or_none()
    return f"{prefix}{(int(last[len(prefix):]) if last else 0) + 1:05d}"


async def _pick_territory(db: AsyncSession, tenant_id: str, marketer_id: str | None, region: str | None, district: str | None) -> str | None:
    if not marketer_id:
        return None
    mine = (await territory_ids_of(db, tenant_id)).get(marketer_id, [])
    if not mine:
        return None
    rows = (await db.execute(select(m.MktTerritory).where(m.MktTerritory.id.in_(mine), m.MktTerritory.is_active.is_(True)).order_by(m.MktTerritory.name))).scalars().all()
    for row in rows:
        if place_key(district) and place_key(district) in {place_key(v) for v in row.districts or []}:
            return row.id
    for row in rows:
        if place_key(region) and place_key(region) in {place_key(v) for v in row.regions or []}:
            return row.id
    return rows[0].id if len(rows) == 1 else None


async def _require_territory(db: AsyncSession, tenant_id: str, territory_id: str | None) -> None:
    if territory_id:
        row = await db.get(m.MktTerritory, territory_id)
        if row is None or row.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Territory not found")


def add_event(db: AsyncSession, row: m.MktProspect, user_id: str, kind: str, *, body: str | None = None, from_value: str | None = None, to_value: str | None = None, important: bool = False, at: datetime | None = None) -> None:
    db.add(
        m.MktEvent(
            tenant_id=row.tenant_id,
            prospect_id=row.id,
            user_id=user_id,
            marketer_id=row.assigned_to,
            kind=kind,
            body=body,
            from_value=from_value,
            to_value=to_value,
            important=important,
            at=at or utcnow(),
        )
    )


async def register(db: AsyncSession, tenant_id: str, payload, *, actor_id: str, marketer_id: str | None) -> m.MktProspect:
    """`marketer_id` is set when a marketer registers; otherwise the software owner does."""
    data = payload.model_dump()
    business = clean(data["business_name"], "Business name", 180, required=True)
    contact = _contact_values(data)
    await lock(db, f"mkt-prospects:{tenant_id}")
    phones = {v for k, v in contact.items() if k != "email" and v}
    certain, likely = await find_duplicates(db, tenant_id, phones=phones, email=contact["email"], business_name=business, district=data.get("district"))
    if certain:
        raise await _duplicate_error(db, "DUPLICATE_PROSPECT", certain, marketer_id)
    if likely and not data.get("confirm_not_duplicate"):
        raise await _duplicate_error(db, "POSSIBLE_DUPLICATE", likely, marketer_id)

    assigned = marketer_id or data.get("assigned_to")
    if data.get("assigned_to") and not marketer_id:
        await require_marketer(db, tenant_id, assigned, active=True)
    territory_id = None if marketer_id else data.get("territory_id")
    await _require_territory(db, tenant_id, territory_id)
    settings = await get_settings(db, tenant_id)
    now = utcnow()
    status = data.get("status") or "new"
    where = data.get("coordinates") or {}
    row = m.MktProspect(
        tenant_id=tenant_id,
        reference=await _next_reference(db, tenant_id),
        business_name=business,
        name_key=name_key(business),
        **{field: clean(data.get(field), field.replace("_", " "), size) for field, size in TEXT_FIELDS},
        **{field: data.get(field) for field in PLAIN_FIELDS},
        **contact,
        phone_key=contact["phone"],
        email_key=contact["email"],
        latitude=where.get("latitude"),
        longitude=where.get("longitude"),
        accuracy_m=where.get("accuracy_m"),
        status=status,
        status_changed_at=now,
        registered_by=actor_id,
        assigned_to=assigned,
        territory_id=territory_id or await _pick_territory(db, tenant_id, assigned, data.get("region"), data.get("district")),
        last_interaction_at=now if marketer_id else None,
        created_at=now,
        updated_at=now,
    )
    row.priority = row.priority or "medium"
    db.add(row)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "DUPLICATE_PROSPECT", "message": "A business with this phone number or email is already registered.", "matches": []},
        ) from exc
    add_event(db, row, actor_id, "registered", body=clean(data.get("note"), "Note", 4000), at=now)
    if status != "new":
        add_event(db, row, actor_id, "status_change", from_value="new", to_value=status, at=now)
    if data.get("next_follow_up_at"):
        db.add(
            m.MktTask(
                tenant_id=tenant_id,
                prospect_id=row.id,
                assigned_to=assigned or actor_id,
                kind="follow_up",
                due_at=to_utc(settings, data["next_follow_up_at"]),
                status="open",
                created_by=actor_id,
                created_at=now,
            )
        )
    await db.flush()
    await refresh_next_follow_up(db, row)
    await audit(db, tenant_id, actor_id, "prospect_registered", "mkt_prospect", row.id, {"reference": row.reference, "assigned_to": assigned})
    if marketer_id:
        names = await user_names(db, tenant_id, [marketer_id])
        await notify_admins(db, tenant_id, "New lead registered", f"{names[marketer_id]} registered {business} ({row.reference}).", entity_type="mkt_prospect", entity_id=row.id)
    elif assigned:
        await notify_user(db, tenant_id, assigned, "New lead assigned", f"{business} ({row.reference}) has been assigned to you.", entity_type="mkt_prospect", entity_id=row.id)
    return row


async def update(db: AsyncSession, row: m.MktProspect, payload, *, actor_id: str, marketer_id: str | None) -> m.MktProspect:
    sent = payload.model_dump(exclude_unset=True)
    await lock(db, f"mkt-prospects:{row.tenant_id}")
    contact = _contact_values(sent, row)
    business = clean(sent["business_name"], "Business name", 180, required=True) if sent.get("business_name") else row.business_name
    changed_phones = {contact[k] for k in ("phone", "whatsapp", "alt_phone") if contact[k] and contact[k] != getattr(row, k)}
    changed_email = contact["email"] if contact["email"] != row.email else None
    if changed_phones or changed_email:
        certain, _ = await find_duplicates(db, row.tenant_id, phones=changed_phones, email=changed_email, business_name=None, district=None, exclude_id=row.id)
        if certain:
            raise await _duplicate_error(db, "DUPLICATE_PROSPECT", certain, marketer_id)
    row.business_name = business
    row.name_key = name_key(business)
    for key, value in contact.items():
        setattr(row, key, value)
    row.phone_key = contact["phone"]
    row.email_key = contact["email"]
    for field, size in TEXT_FIELDS:
        if field in sent:
            setattr(row, field, clean(sent[field], field.replace("_", " "), size))
    for field in PLAIN_FIELDS:
        if field in sent and not (field == "priority" and not sent[field]):
            setattr(row, field, sent[field])
    if "coordinates" in sent:
        # A saved pin is what visits are measured against, so only the owner may move it.
        if marketer_id and row.latitude is not None:
            raise HTTPException(status_code=403, detail="Only an administrator can move a saved business location")
        where = sent["coordinates"] or {}
        row.latitude, row.longitude, row.accuracy_m = where.get("latitude"), where.get("longitude"), where.get("accuracy_m")
    if "territory_id" in sent and not marketer_id:
        await _require_territory(db, row.tenant_id, sent["territory_id"])
        row.territory_id = sent["territory_id"]
    row.updated_at = row.last_interaction_at = utcnow()
    add_event(db, row, actor_id, "updated", body="Details changed: " + ", ".join(sorted(sent)).replace("_", " "))
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A business with this phone number or email is already registered.") from exc
    await audit(db, row.tenant_id, actor_id, "prospect_updated", "mkt_prospect", row.id, {"fields": sorted(sent)})
    return row


async def change_status(db: AsyncSession, row: m.MktProspect, status: str, *, note: str | None, actor_id: str, marketer_id: str | None, quiet: bool = False) -> None:
    if status not in MARKETER_STATUSES:
        raise HTTPException(status_code=403, detail="A lead is marked converted when the software owner records the paying customer")
    if row.status == "converted":
        raise HTTPException(status_code=409, detail="This lead is a converted customer. The conversion must be removed first.")
    note = clean(note, "Note", 4000)
    if status in {"lost", "not_interested"} and not note and not quiet:
        raise HTTPException(status_code=422, detail="Say why the lead is closed")
    now = utcnow()
    if status == row.status:
        if note:
            add_event(db, row, actor_id, "note", body=note)
            row.last_interaction_at = now
        await db.flush()
        return
    before, row.status = row.status, status
    row.status_changed_at = row.updated_at = row.last_interaction_at = now
    add_event(db, row, actor_id, "status_change", body=note, from_value=before, to_value=status)
    if status in CLOSED:
        for task in await _open_tasks(db, row):
            task.status, task.completed_at, task.completed_by = "cancelled", now, actor_id
            task.outcome = f"Lead marked {status_label(status).lower()}"
    await db.flush()
    await refresh_next_follow_up(db, row)
    await audit(db, row.tenant_id, actor_id, "prospect_status_changed", "mkt_prospect", row.id, {"from": before, "to": status})
    if marketer_id and status in IMPORTANT_STATUSES:
        names = await user_names(db, row.tenant_id, [marketer_id])
        await notify_admins(db, row.tenant_id, f"Lead: {status_label(status)}", f"{names[marketer_id]} moved {row.business_name} to {status_label(status)}.", entity_type="mkt_prospect", entity_id=row.id)


async def record_interaction(db: AsyncSession, row: m.MktProspect, payload, *, actor_id: str, marketer_id: str | None) -> None:
    body = clean(payload.body, "Notes", 4000, required=True)
    add_event(db, row, actor_id, payload.kind, body=body, important=payload.important)
    row.last_interaction_at = row.updated_at = utcnow()
    await db.flush()
    if payload.important:
        names = await user_names(db, row.tenant_id, [actor_id])
        if marketer_id:
            await notify_admins(db, row.tenant_id, f"Important: {row.business_name}", f"{names[actor_id]}: {body}", entity_type="mkt_prospect", entity_id=row.id)
        elif row.assigned_to:
            await notify_user(db, row.tenant_id, row.assigned_to, f"Important: {row.business_name}", body, entity_type="mkt_prospect", entity_id=row.id)


async def claim_won(db: AsyncSession, row: m.MktProspect, note: str, *, marketer_id: str) -> None:
    """The marketer says the customer bought. Nothing converts until the owner records the payment."""
    note = clean(note, "Details of the sale", 4000, required=True)
    if row.status == "converted":
        raise HTTPException(status_code=409, detail="This lead is already converted")
    if row.status != "negotiation":
        await change_status(db, row, "negotiation", note=None, actor_id=marketer_id, marketer_id=None)
    add_event(db, row, marketer_id, "won_reported", body=note, important=True)
    row.last_interaction_at = utcnow()
    await db.flush()
    names = await user_names(db, row.tenant_id, [marketer_id])
    await notify_admins(db, row.tenant_id, "Sale reported: please confirm", f"{names[marketer_id]} reports {row.business_name} has bought. {note}", entity_type="mkt_prospect", entity_id=row.id)


# --- follow-ups, demonstrations, meetings -----------------------------------------------


async def _open_tasks(db: AsyncSession, row: m.MktProspect) -> list[m.MktTask]:
    return list(
        (
            await db.execute(select(m.MktTask).where(m.MktTask.prospect_id == row.id, m.MktTask.status == "open"))
        ).scalars()
    )


async def refresh_next_follow_up(db: AsyncSession, row: m.MktProspect) -> None:
    row.next_follow_up_at = (
        await db.execute(select(func.min(m.MktTask.due_at)).where(m.MktTask.prospect_id == row.id, m.MktTask.status == "open"))
    ).scalar_one_or_none()
    await db.flush()


def serialize_task(task: m.MktTask, prospect: m.MktProspect | None, names: dict) -> dict:
    return {
        "id": task.id,
        "kind": task.kind,
        "kind_label": TASK_LABELS.get(task.kind, task.kind),
        "due_at": iso(task.due_at),
        "overdue": task.status == "open" and task.due_at < utcnow(),
        "notes": task.notes,
        "status": task.status,
        "outcome": task.outcome,
        "completed_at": iso(task.completed_at),
        "assigned_to": task.assigned_to,
        "assigned_to_name": names.get(task.assigned_to),
        "prospect_id": task.prospect_id,
        "business_name": prospect.business_name if prospect else None,
        "phone": prospect.phone if prospect else None,
    }


async def list_tasks(db: AsyncSession, tenant_id: str, *, marketer_id: str | None, status: str | None, kind: str | None, limit: int = 200) -> list[dict]:
    stmt = (
        select(m.MktTask, m.MktProspect)
        .join(m.MktProspect, m.MktProspect.id == m.MktTask.prospect_id)
        .where(m.MktTask.tenant_id == tenant_id)
    )
    if marketer_id:
        stmt = stmt.where(m.MktTask.assigned_to == marketer_id, m.MktProspect.assigned_to == marketer_id)
    if status:
        stmt = stmt.where(m.MktTask.status == status)
    if kind:
        stmt = stmt.where(m.MktTask.kind == kind)
    order = m.MktTask.due_at.asc() if status == "open" else m.MktTask.due_at.desc()
    rows = (await db.execute(stmt.order_by(order).limit(limit))).all()
    names = await user_names(db, tenant_id, [t.assigned_to for t, _ in rows])
    return [serialize_task(t, p, names) for t, p in rows]


async def create_task(db: AsyncSession, row: m.MktProspect, payload, *, actor_id: str, marketer_id: str | None) -> m.MktTask:
    if row.status in {"lost", "not_interested"}:
        raise HTTPException(status_code=409, detail="Reopen the lead before planning more work on it")
    assignee = row.assigned_to or marketer_id
    if not assignee:
        raise HTTPException(status_code=409, detail="Assign the lead to a marketer first")
    settings = await get_settings(db, row.tenant_id)
    due = to_utc(settings, payload.due_at)
    now = utcnow()
    if due < now - timedelta(days=1):
        raise HTTPException(status_code=422, detail="Choose a time that has not passed")
    task = m.MktTask(
        tenant_id=row.tenant_id,
        prospect_id=row.id,
        assigned_to=assignee,
        kind=payload.kind,
        due_at=due,
        notes=clean(payload.notes, "Notes", 2000),
        status="open",
        created_by=actor_id,
        created_at=now,
    )
    db.add(task)
    when = local(settings, due).strftime("%d %b %H:%M")
    add_event(db, row, actor_id, f"{payload.kind}_scheduled", body=f"{TASK_LABELS[payload.kind]} on {when}" + (f". {task.notes}" if task.notes else ""))
    row.last_interaction_at = now
    await db.flush()
    if payload.kind == "demo" and row.status in {"new", "contacted", "interested", "follow_up"}:
        await change_status(db, row, "demo_scheduled", note=None, actor_id=actor_id, marketer_id=marketer_id)
    await refresh_next_follow_up(db, row)
    if not marketer_id:
        await notify_user(db, row.tenant_id, assignee, f"{TASK_LABELS[payload.kind]} scheduled", f"{row.business_name}: {when}.", entity_type="mkt_prospect", entity_id=row.id)
    return task


async def get_task(db: AsyncSession, tenant_id: str, task_id: str, *, marketer_id: str | None) -> tuple[m.MktTask, m.MktProspect]:
    task = await db.get(m.MktTask, task_id)
    if task is None or task.tenant_id != tenant_id or (marketer_id and task.assigned_to != marketer_id):
        raise HTTPException(status_code=404, detail="Follow-up not found")
    return task, await get_prospect(db, tenant_id, task.prospect_id, marketer_id=marketer_id)


async def close_task(db: AsyncSession, task: m.MktTask, row: m.MktProspect, *, done: bool, note: str, actor_id: str) -> None:
    if task.status != "open":
        raise HTTPException(status_code=409, detail="That follow-up is already closed")
    note = clean(note, "Outcome" if done else "Reason", 4000, required=True)
    now = utcnow()
    task.status = "done" if done else "cancelled"
    task.outcome, task.completed_at, task.completed_by = note, now, actor_id
    add_event(db, row, actor_id, f"{task.kind}_{'done' if done else 'cancelled'}", body=note)
    if done:
        row.last_interaction_at = now
    await db.flush()
    await refresh_next_follow_up(db, row)


async def reschedule_task(db: AsyncSession, task: m.MktTask, row: m.MktProspect, due_at: datetime, *, actor_id: str) -> None:
    if task.status != "open":
        raise HTTPException(status_code=409, detail="That follow-up is already closed")
    settings = await get_settings(db, row.tenant_id)
    due = to_utc(settings, due_at)
    if due < utcnow() - timedelta(days=1):
        raise HTTPException(status_code=422, detail="Choose a time that has not passed")
    task.due_at, task.reminded_at, task.overdue_notified_at = due, None, None
    add_event(db, row, actor_id, f"{task.kind}_rescheduled", body=f"Moved to {local(settings, due):%d %b %H:%M}")
    await db.flush()
    await refresh_next_follow_up(db, row)


# --- lists ------------------------------------------------------------------------------


async def list_prospects(
    db: AsyncSession,
    tenant_id: str,
    *,
    marketer_id: str | None,
    status: str | None = None,
    q: str | None = None,
    territory_id: str | None = None,
    assigned_to: str | None = None,
    unassigned: bool = False,
    priority: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    scope = [m.MktProspect.tenant_id == tenant_id]
    if marketer_id:
        scope.append(m.MktProspect.assigned_to == marketer_id)
    elif unassigned:
        scope.append(m.MktProspect.assigned_to.is_(None))
    elif assigned_to:
        scope.append(m.MktProspect.assigned_to == assigned_to)
    if territory_id:
        scope.append(m.MktProspect.territory_id == territory_id)
    if priority:
        scope.append(m.MktProspect.priority == priority)
    needle = (q or "").strip().lower()
    if needle:
        like = "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        columns = (m.MktProspect.business_name, m.MktProspect.contact_name, m.MktProspect.phone, m.MktProspect.reference, m.MktProspect.district, m.MktProspect.location)
        scope.append(or_(*(func.lower(c).like(like, escape="\\") for c in columns)))
    counts = dict((await db.execute(select(m.MktProspect.status, func.count()).where(*scope).group_by(m.MktProspect.status))).all())
    if status:
        scope.append(m.MktProspect.status == status)
    total = (await db.execute(select(func.count()).select_from(m.MktProspect).where(*scope))).scalar_one()
    rows = (
        await db.execute(select(m.MktProspect).where(*scope).order_by(m.MktProspect.updated_at.desc()).limit(limit).offset(offset))
    ).scalars().all()
    return {"items": await _serialize_many(db, tenant_id, list(rows)), "total": int(total), "by_status": {k: int(v) for k, v in counts.items()}}


# --- assignment -------------------------------------------------------------------------


async def assign(db: AsyncSession, tenant_id: str, prospect_ids: list[str], to_user: str | None, *, reason: str, actor_id: str) -> int:
    reason = clean(reason, "Reason", 500, required=True)
    if to_user:
        await require_marketer(db, tenant_id, to_user, active=True)
    rows = [await get_prospect(db, tenant_id, pid) for pid in dict.fromkeys(prospect_ids)]
    moved: list[m.MktProspect] = []
    lost: dict[str, list[str]] = {}
    for row in rows:
        before = row.assigned_to
        if before == to_user:
            continue
        names = await user_names(db, tenant_id, [before, to_user])
        row.assigned_to = to_user
        row.updated_at = utcnow()
        add_event(db, row, actor_id, "assignment", body=reason, from_value=(names.get(before) or "Unassigned")[:60], to_value=(names.get(to_user) or "Unassigned")[:60])
        if to_user:
            for task in await _open_tasks(db, row):
                task.assigned_to, task.reminded_at, task.overdue_notified_at = to_user, None, None
        # The previous marketer's plan for this business no longer applies.
        await db.execute(delete(m.MktPlannedVisit).where(m.MktPlannedVisit.prospect_id == row.id, m.MktPlannedVisit.status == "planned"))
        await audit(db, tenant_id, actor_id, "prospect_assigned", "mkt_prospect", row.id, {"from": before, "to": to_user, "reason": reason})
        moved.append(row)
        if before:
            lost.setdefault(before, []).append(row.business_name)
    await db.flush()
    if moved and to_user:
        listing = ", ".join(r.business_name for r in moved[:5]) + (f" and {len(moved) - 5} more" if len(moved) > 5 else "")
        await notify_user(db, tenant_id, to_user, "New lead assigned" if len(moved) == 1 else f"{len(moved)} new leads assigned", listing, entity_type="mkt_prospect", entity_id=moved[0].id)
    for user_id, businesses in lost.items():
        await notify_user(db, tenant_id, user_id, "Lead moved", f"No longer assigned to you: {', '.join(businesses[:5])}." + (f" ({len(businesses)} in all)" if len(businesses) > 5 else ""))
    return len(moved)


# --- conversion -------------------------------------------------------------------------


async def _find_company(db: AsyncSession, ref: str) -> m.Tenant:
    from app.field_access import is_house_workspace

    await desk_routing.route_to_company(ref)
    try:
        found = (await db.execute(select(m.Tenant).where(or_(m.Tenant.id == ref, m.Tenant.slug == ref)))).scalar_one_or_none()
    finally:
        # Everything else in this request belongs to the main database.
        if desk_routing.separate_databases():
            desk_routing.set_desk(None)
    if found is None or is_house_workspace(found):
        raise HTTPException(status_code=404, detail="Registered company not found")
    return found


async def _company(db: AsyncSession, ref: str) -> tuple[str, str, str]:
    """(id, company code, name) of a registered customer company, wherever its database is."""
    if not desk_routing.separate_databases():
        found = await _find_company(db, ref)
        return found.id, found.slug, found.company_name
    rows = await desk_routing.rows_on_every_desk(
        db, select(m.Tenant.id, m.Tenant.slug, m.Tenant.company_name).where(or_(m.Tenant.id == ref, m.Tenant.slug == ref))
    )
    from app.tenants import PROTECTED_TENANT_SLUGS

    rows = [r for r in rows if r[1] not in PROTECTED_TENANT_SLUGS]
    if not rows:
        raise HTTPException(status_code=404, detail="Registered company not found")
    return rows[0][0], rows[0][1], rows[0][2]


def serialize_conversion(row: m.MktConversion, names: dict, business: str | None = None) -> dict:
    return {
        "id": row.id,
        "prospect_id": row.prospect_id,
        "business_name": business,
        "registered_by": row.registered_by,
        "registered_by_name": names.get(row.registered_by),
        "converted_by": row.converted_by,
        "converted_by_name": names.get(row.converted_by),
        "converted_on": row.converted_on.isoformat(),
        "industry": row.industry,
        "package_code": row.package_code,
        "billing_interval": row.billing_interval,
        "value": money_json(row.value),
        "currency": row.currency,
        "customer_tenant_id": row.customer_tenant_id,
        "customer_slug": row.customer_slug,
        "customer_name": row.customer_name,
        "notes": row.notes,
        "recorded_at": iso(row.recorded_at),
    }


async def conversion_of(db: AsyncSession, row: m.MktProspect) -> m.MktConversion | None:
    return (await db.execute(select(m.MktConversion).where(m.MktConversion.prospect_id == row.id))).scalar_one_or_none()


async def _link_company(db: AsyncSession, tenant_id: str, conversion: m.MktConversion, ref: str) -> None:
    company_id, slug, name = await _company(db, ref.strip().lower())
    clash = (
        await db.execute(
            select(m.MktConversion.id).where(
                m.MktConversion.tenant_id == tenant_id,
                m.MktConversion.customer_tenant_id == company_id,
                m.MktConversion.id != conversion.id,
            )
        )
    ).first()
    if clash:
        raise HTTPException(status_code=409, detail="That company is already credited to another lead")
    conversion.customer_tenant_id, conversion.customer_slug, conversion.customer_name = company_id, slug, name


async def convert(db: AsyncSession, row: m.MktProspect, payload, *, actor_id: str) -> m.MktConversion:
    if await conversion_of(db, row):
        raise HTTPException(status_code=409, detail="This lead is already recorded as converted")
    credited = payload.converted_by or row.assigned_to or row.registered_by
    await require_marketer(db, row.tenant_id, credited)
    settings = await get_settings(db, row.tenant_id)
    today = local_day(settings)
    on = payload.converted_on or today
    if on > today:
        raise HTTPException(status_code=422, detail="The conversion date cannot be in the future")
    house = await db.get(m.Tenant, row.tenant_id)
    conversion = m.MktConversion(
        tenant_id=row.tenant_id,
        prospect_id=row.id,
        registered_by=row.registered_by,
        converted_by=credited,
        converted_on=on,
        industry=payload.industry,
        package_code=payload.package_code,
        billing_interval=payload.billing_interval,
        value=payload.value,
        currency=(house.currency if house else None) or "GHS",
        notes=clean(payload.notes, "Notes", 2000),
        recorded_by=actor_id,
        recorded_at=utcnow(),
    )
    db.add(conversion)
    if payload.customer_ref:
        await _link_company(db, row.tenant_id, conversion, payload.customer_ref)
    before, row.status = row.status, "converted"
    row.status_changed_at = row.updated_at = row.last_interaction_at = utcnow()
    names = await user_names(db, row.tenant_id, [credited])
    add_event(db, row, actor_id, "status_change", from_value=before, to_value="converted")
    add_event(db, row, actor_id, "conversion", body=f"Converted by {names[credited]} on {on.isoformat()}: {payload.package_code} package.", important=True)
    for task in await _open_tasks(db, row):
        if task.kind == "follow_up":
            task.status, task.completed_at, task.completed_by, task.outcome = "cancelled", utcnow(), actor_id, "Lead converted"
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="This lead or company is already recorded as converted") from exc
    await refresh_next_follow_up(db, row)
    await audit(db, row.tenant_id, actor_id, "prospect_converted", "mkt_prospect", row.id, {"converted_by": credited, "registered_by": row.registered_by, "package": payload.package_code, "value": money_json(payload.value), "company": conversion.customer_slug})
    for user_id in dict.fromkeys([credited, row.registered_by]):
        if user_id != actor_id:
            title = "Customer converted" if user_id == credited else "A lead you registered converted"
            try:
                await require_marketer(db, row.tenant_id, user_id)
            except HTTPException:
                continue
            await notify_user(db, row.tenant_id, user_id, title, f"{row.business_name} is now a paying customer.", entity_type="mkt_prospect", entity_id=row.id)
    await notify_admins(db, row.tenant_id, "Customer conversion", f"{row.business_name} converted, credited to {names[credited]}.", entity_type="mkt_prospect", entity_id=row.id)
    return conversion


async def link_conversion(db: AsyncSession, row: m.MktProspect, customer_ref: str, *, actor_id: str) -> m.MktConversion:
    conversion = await conversion_of(db, row)
    if conversion is None:
        raise HTTPException(status_code=404, detail="This lead has no recorded conversion")
    await _link_company(db, row.tenant_id, conversion, customer_ref)
    add_event(db, row, actor_id, "conversion", body=f"Linked to company {conversion.customer_name}.")
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="That company is already credited to another lead") from exc
    await audit(db, row.tenant_id, actor_id, "conversion_linked", "mkt_prospect", row.id, {"company": conversion.customer_slug})
    return conversion


async def void_conversion(db: AsyncSession, row: m.MktProspect, reason: str, *, actor_id: str) -> None:
    conversion = await conversion_of(db, row)
    if conversion is None:
        raise HTTPException(status_code=404, detail="This lead has no recorded conversion")
    reason = clean(reason, "Reason", 500, required=True)
    snapshot = {
        "converted_by": conversion.converted_by,
        "converted_on": conversion.converted_on.isoformat(),
        "package": conversion.package_code,
        "value": money_json(conversion.value),
        "company": conversion.customer_slug,
        "reason": reason,
    }
    await db.delete(conversion)
    row.status = "negotiation"
    row.status_changed_at = row.updated_at = utcnow()
    add_event(db, row, actor_id, "status_change", body=reason, from_value="converted", to_value="negotiation")
    await db.flush()
    await audit(db, row.tenant_id, actor_id, "conversion_removed", "mkt_prospect", row.id, snapshot)


async def list_conversions(db: AsyncSession, tenant_id: str, *, start: date | None = None, end: date | None = None, converted_by: str | None = None) -> list[dict]:
    stmt = (
        select(m.MktConversion, m.MktProspect.business_name)
        .join(m.MktProspect, m.MktProspect.id == m.MktConversion.prospect_id)
        .where(m.MktConversion.tenant_id == tenant_id)
        .order_by(m.MktConversion.converted_on.desc())
    )
    if start:
        stmt = stmt.where(m.MktConversion.converted_on >= start)
    if end:
        stmt = stmt.where(m.MktConversion.converted_on <= end)
    if converted_by:
        stmt = stmt.where(m.MktConversion.converted_by == converted_by)
    rows = (await db.execute(stmt.limit(500))).all()
    names = await user_names(db, tenant_id, [x for c, _ in rows for x in (c.converted_by, c.registered_by)])
    out = [serialize_conversion(c, names, business) for c, business in rows]
    paid = await _paid_to_date(db, [c["customer_tenant_id"] for c in out])
    for item in out:
        item["paid_to_date"] = paid.get(item["customer_tenant_id"])
    return out


async def _paid_to_date(db: AsyncSession, company_ids: list[str | None]) -> dict[str, float]:
    """Subscription invoices actually paid by each linked company, read from billing."""
    wanted = sorted({c for c in company_ids if c})
    if not wanted:
        return {}
    rows = await desk_routing.rows_on_every_desk(
        db,
        select(m.TenantBillingInvoice.tenant_id, func.sum(m.TenantBillingInvoice.amount))
        .where(m.TenantBillingInvoice.tenant_id.in_(wanted), m.TenantBillingInvoice.status == "paid")
        .group_by(m.TenantBillingInvoice.tenant_id),
    )
    out = {c: 0.0 for c in wanted}
    for tenant, amount in rows:
        out[tenant] = out.get(tenant, 0.0) + money_json(amount)
    return out


async def company_options(db: AsyncSession, tenant_id: str, q: str | None) -> list[dict]:
    from app.tenants import PROTECTED_TENANT_SLUGS

    stmt = select(m.Tenant.id, m.Tenant.slug, m.Tenant.company_name, m.Tenant.industry, m.Tenant.package_code, m.Tenant.status).order_by(m.Tenant.created_at.desc())
    needle = (q or "").strip().lower()
    if needle:
        like = "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(func.lower(m.Tenant.company_name).like(like, escape="\\"), func.lower(m.Tenant.slug).like(like, escape="\\")))
    rows = [r for r in await desk_routing.rows_on_every_desk(db, stmt.limit(30)) if r[1] not in PROTECTED_TENANT_SLUGS]
    linked = set(
        (await db.execute(select(m.MktConversion.customer_tenant_id).where(m.MktConversion.tenant_id == tenant_id))).scalars()
    )
    return [
        {"id": r[0], "slug": r[1], "company_name": r[2], "industry": r[3], "package_code": r[4], "status": r[5], "already_linked": r[0] in linked}
        for r in rows[:30]
    ]
