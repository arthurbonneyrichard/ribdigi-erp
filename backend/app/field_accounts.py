"""Field marketer accounts and territories, managed by the software owner."""

from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth_guard, desk_routing
from app import models as m
from app.field_core import (
    audit,
    clean,
    coords,
    iso,
    marketer_rows,
    name_key,
    normalize_phone,
    notify_user,
    require_marketer,
    utcnow,
)
from app.honesty import require_honest_narrative
from app.rbac import FIELD_MARKETER_ROLE, permissions_for_role
from app.security import hash_password, validate_password_strength

PROFILE_TEXT = (("region", 80), ("home_address", 300), ("emergency_contact", 160), ("notes", 2000))


async def _taken(db: AsyncSession, *, tenant_id: str, email: str | None, username: str | None, except_id: str | None = None) -> None:
    if email:
        stmt = select(m.User.id).where(m.User.tenant_id == tenant_id, func.lower(m.User.email) == email)
        if except_id:
            stmt = stmt.where(m.User.id != except_id)
        if (await db.execute(stmt.limit(1))).first():
            raise HTTPException(status_code=409, detail="That email already has an account here")
    if username:
        stmt = select(m.User.id).where(m.User.username == username)
        if except_id:
            stmt = stmt.where(m.User.id != except_id)
        if (await db.execute(stmt.limit(1))).first() or await desk_routing.taken_on_any_desk(stmt):
            raise HTTPException(status_code=409, detail="That username is taken")


async def _next_code(db: AsyncSession, tenant_id: str) -> str:
    codes = (await db.execute(select(m.MktMarketer.code).where(m.MktMarketer.tenant_id == tenant_id))).scalars().all()
    highest = max((int(c[3:]) for c in codes if c.startswith("FM-") and c[3:].isdigit()), default=0)
    return f"FM-{highest + 1:03d}"


async def _end_sessions(db: AsyncSession, user_id: str) -> None:
    now = datetime.utcnow()
    for session in (
        await db.execute(select(m.AuthSession).where(m.AuthSession.user_id == user_id, m.AuthSession.revoked_at.is_(None)))
    ).scalars():
        session.revoked_at = now
    for token in (
        await db.execute(select(m.AuthToken).where(m.AuthToken.user_id == user_id, m.AuthToken.used_at.is_(None)))
    ).scalars():
        token.used_at = now


async def territory_ids_of(db: AsyncSession, tenant_id: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for row in (await db.execute(select(m.MktTerritoryMember).where(m.MktTerritoryMember.tenant_id == tenant_id))).scalars():
        out.setdefault(row.user_id, []).append(row.territory_id)
    return out


async def _set_territories(db: AsyncSession, tenant_id: str, user_id: str, territory_ids: list[str]) -> None:
    for territory_id in territory_ids:
        row = await db.get(m.MktTerritory, territory_id)
        if row is None or row.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Territory not found")
    await db.execute(
        delete(m.MktTerritoryMember).where(
            m.MktTerritoryMember.tenant_id == tenant_id, m.MktTerritoryMember.user_id == user_id
        )
    )
    for territory_id in dict.fromkeys(territory_ids):
        db.add(m.MktTerritoryMember(tenant_id=tenant_id, territory_id=territory_id, user_id=user_id))
    await db.flush()


async def serialize_marketer(db: AsyncSession, profile: m.MktMarketer, user: m.User, *, territories: dict | None = None, names: dict | None = None) -> dict:
    if territories is None:
        territories = await territory_ids_of(db, profile.tenant_id)
    if names is None:
        names = await territory_names(db, profile.tenant_id)
    mine = territories.get(user.id, [])
    lock_state = auth_guard.lock_state(user)
    return {
        "user_id": user.id,
        "code": profile.code,
        "full_name": user.full_name,
        "email": user.email,
        "username": user.username,
        "phone": user.phone,
        "is_active": bool(user.is_active),
        "locked": bool(lock_state.get("locked")),
        "region": profile.region,
        "home_address": profile.home_address,
        "emergency_contact": profile.emergency_contact,
        "started_on": profile.started_on.isoformat() if profile.started_on else None,
        "notes": profile.notes,
        "has_photo": bool(profile.photo_key),
        "territory_ids": mine,
        "territories": [names[i] for i in mine if i in names],
        "notice_accepted": profile.notice_accepted_at is not None,
        "sharing_enabled": bool(profile.sharing_enabled),
        "last_location": coords(profile.last_latitude, profile.last_longitude, profile.last_accuracy_m),
        "last_location_at": iso(profile.last_location_at),
        "created_at": iso(profile.created_at),
    }


async def list_marketers(db: AsyncSession, tenant_id: str) -> list[dict]:
    territories = await territory_ids_of(db, tenant_id)
    names = await territory_names(db, tenant_id)
    return [
        await serialize_marketer(db, profile, user, territories=territories, names=names)
        for profile, user in await marketer_rows(db, tenant_id)
    ]


async def create_marketer(db: AsyncSession, tenant_id: str, payload, *, actor_id: str) -> tuple[m.MktMarketer, m.User]:
    email = str(payload.email).strip().lower()
    username = payload.username
    validate_password_strength(payload.password)
    await _taken(db, tenant_id=tenant_id, email=email, username=username)
    user = m.User(
        tenant_id=tenant_id,
        email=email,
        username=username,
        full_name=require_honest_narrative(payload.full_name, label="full name", max_length=150),
        phone=normalize_phone(payload.phone),
        password_hash=await asyncio.to_thread(hash_password, payload.password),
        role=FIELD_MARKETER_ROLE,
        permissions=permissions_for_role(FIELD_MARKETER_ROLE),
        # The software owner creates the account and hands over the details in person.
        email_verified=True,
        is_active=True,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="That email or username is already used") from exc
    profile = m.MktMarketer(
        tenant_id=tenant_id,
        user_id=user.id,
        code=await _next_code(db, tenant_id),
        started_on=payload.started_on,
        sharing_enabled=False,
        created_at=utcnow(),
    )
    for field, size in PROFILE_TEXT:
        setattr(profile, field, clean(getattr(payload, field), field.replace("_", " "), size))
    db.add(profile)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Another marketer was created at the same moment. Try again.") from exc
    await _set_territories(db, tenant_id, user.id, payload.territory_ids)
    await audit(db, tenant_id, actor_id, "marketer_created", "mkt_marketer", user.id, {"code": profile.code})
    return profile, user


async def update_marketer(db: AsyncSession, tenant_id: str, user_id: str, payload, *, actor_id: str) -> tuple[m.MktMarketer, m.User]:
    profile, user = await require_marketer(db, tenant_id, user_id)
    sent = payload.model_dump(exclude_unset=True)
    email = str(sent["email"]).strip().lower() if sent.get("email") else None
    await _taken(db, tenant_id=tenant_id, email=email, username=sent.get("username"), except_id=user.id)
    if email:
        user.email = email
    if sent.get("username"):
        user.username = sent["username"]
    if sent.get("full_name"):
        user.full_name = require_honest_narrative(sent["full_name"], label="full name", max_length=150)
    if "phone" in sent:
        user.phone = normalize_phone(sent["phone"])
    for field, size in PROFILE_TEXT:
        if field in sent:
            setattr(profile, field, clean(sent[field], field.replace("_", " "), size))
    if "started_on" in sent:
        profile.started_on = sent["started_on"]
    if sent.get("territory_ids") is not None:
        await _set_territories(db, tenant_id, user.id, sent["territory_ids"])
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="That email or username is already used") from exc
    await audit(db, tenant_id, actor_id, "marketer_updated", "mkt_marketer", user.id, {"fields": sorted(sent)})
    return profile, user


async def set_active(db: AsyncSession, tenant_id: str, user_id: str, active: bool, *, actor_id: str) -> tuple[m.MktMarketer, m.User]:
    profile, user = await require_marketer(db, tenant_id, user_id)
    user.is_active = active
    if not active:
        # Access stops at once, and so does location: duty is closed and sharing switched off.
        await _end_sessions(db, user.id)
        now = utcnow()
        for row in (
            await db.execute(
                select(m.MktVisit).where(m.MktVisit.tenant_id == tenant_id, m.MktVisit.user_id == user.id, m.MktVisit.checked_out_at.is_(None))
            )
        ).scalars():
            row.checked_out_at = now
            row.flags = [*(row.flags or []), "closed_by_admin"]
        for row in (
            await db.execute(
                select(m.MktAttendance).where(m.MktAttendance.tenant_id == tenant_id, m.MktAttendance.user_id == user.id, m.MktAttendance.checked_out_at.is_(None))
            )
        ).scalars():
            row.checked_out_at = now
            row.closed_by = "admin"
        profile.sharing_enabled = False
    await db.flush()
    await audit(db, tenant_id, actor_id, "marketer_activated" if active else "marketer_deactivated", "mkt_marketer", user.id)
    return profile, user


async def reset_password(db: AsyncSession, tenant_id: str, user_id: str, password: str, *, actor_id: str) -> None:
    _profile, user = await require_marketer(db, tenant_id, user_id)
    validate_password_strength(password)
    user.password_hash = await asyncio.to_thread(hash_password, password)
    auth_guard.clear_after_password_reset(user)
    await _end_sessions(db, user.id)
    await db.flush()
    await audit(db, tenant_id, actor_id, "marketer_password_reset", "mkt_marketer", user.id)


# --- territories ------------------------------------------------------------------------


async def territory_names(db: AsyncSession, tenant_id: str) -> dict[str, str]:
    rows = (
        await db.execute(select(m.MktTerritory.id, m.MktTerritory.name).where(m.MktTerritory.tenant_id == tenant_id))
    ).all()
    return {r[0]: r[1] for r in rows}


async def list_territories(db: AsyncSession, tenant_id: str) -> list[dict]:
    rows = (
        await db.execute(select(m.MktTerritory).where(m.MktTerritory.tenant_id == tenant_id).order_by(m.MktTerritory.name))
    ).scalars().all()
    members = (await db.execute(select(m.MktTerritoryMember).where(m.MktTerritoryMember.tenant_id == tenant_id))).scalars().all()
    people = {u.id: u.full_name for _p, u in await marketer_rows(db, tenant_id)}
    counts = dict(
        (
            await db.execute(
                select(m.MktProspect.territory_id, func.count())
                .where(m.MktProspect.tenant_id == tenant_id)
                .group_by(m.MktProspect.territory_id)
            )
        ).all()
    )
    return [
        {
            "id": t.id,
            "name": t.name,
            "regions": t.regions or [],
            "districts": t.districts or [],
            "notes": t.notes,
            "is_active": bool(t.is_active),
            "marketers": [{"user_id": x.user_id, "name": people[x.user_id]} for x in members if x.territory_id == t.id and x.user_id in people],
            "prospects": int(counts.get(t.id, 0)),
        }
        for t in rows
    ]


def _places(values: list[str], label: str) -> list[str]:
    out = [clean(v, label, 120) for v in values]
    return list(dict.fromkeys(v for v in out if v))


async def save_territory(db: AsyncSession, tenant_id: str, payload, *, territory_id: str | None, actor_id: str) -> str:
    name = require_honest_narrative(payload.name, label="territory name", max_length=120)
    if territory_id:
        row = await db.get(m.MktTerritory, territory_id)
        if row is None or row.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Territory not found")
    else:
        row = m.MktTerritory(tenant_id=tenant_id, created_at=utcnow())
        db.add(row)
    row.name = name
    row.name_key = name_key(name)[:120]
    row.regions = _places(payload.regions, "region")
    row.districts = _places(payload.districts, "district")
    row.notes = clean(payload.notes, "notes", 2000)
    row.is_active = payload.is_active
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A territory with that name already exists") from exc
    if payload.marketer_ids is not None:
        current = {
            x.user_id
            for x in (
                await db.execute(select(m.MktTerritoryMember).where(m.MktTerritoryMember.tenant_id == tenant_id, m.MktTerritoryMember.territory_id == row.id))
            ).scalars()
        }
        for user_id in payload.marketer_ids:
            await require_marketer(db, tenant_id, user_id)
        await db.execute(
            delete(m.MktTerritoryMember).where(m.MktTerritoryMember.tenant_id == tenant_id, m.MktTerritoryMember.territory_id == row.id)
        )
        for user_id in dict.fromkeys(payload.marketer_ids):
            db.add(m.MktTerritoryMember(tenant_id=tenant_id, territory_id=row.id, user_id=user_id))
        await db.flush()
        for user_id in set(payload.marketer_ids) - current:
            await notify_user(db, tenant_id, user_id, "New territory", f"You have been assigned to {row.name}.", entity_type="mkt_territory", entity_id=row.id)
    await audit(db, tenant_id, actor_id, "territory_saved", "mkt_territory", row.id, {"name": row.name})
    return row.id
