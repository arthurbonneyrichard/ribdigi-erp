"""Helping a company that uses the ERP, without becoming its administrator.

Two levels, both for Ribdigi House staff only:

* **Lookup** shows a fixed list of support facts. No money, no customers, no passwords or secrets.
* **Elevated access** is a time-limited grant, approved by a second person, that allows a short fixed
  list of support actions. There is no sign-in as the company and no access to its business records.
  Every action is recorded against the grant and in the company's own audit log, and the company's
  administrators are told when access starts.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import HTTPException, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import auth_guard
from app import house_crm_contacts as contacts
from app import models as m
from app import notifications as notifications_svc
from app import packages
from app.config import settings
from app.db import SessionLocal, on_desk
from app.desk_routing import locate_desk, rows_on_every_desk
from app.desks import separate_databases
from app.house_crm_access import CAPS, can, need
from app.house_crm_contacts import iso, utcnow
from app.tenants import PROTECTED_TENANT_SLUGS

OWNER_ROLES = {"super_admin", "platform_owner"}
MINUTES = (15, 240)


@asynccontextmanager
async def company_db(db: AsyncSession, company_id: str):
    """The database holding a company: the request's own unless desks are separate."""
    if not separate_databases():
        yield db
        return
    with on_desk(await locate_desk(company_id)):
        async with SessionLocal() as session:
            yield session
            await session.commit()


async def search(db: AsyncSession, q: str) -> list[dict]:
    """By business name, reference, email, phone or an administrator's name, email or phone."""
    text = q.strip()
    if len(text) < 2:
        raise HTTPException(status_code=422, detail="Type at least two characters")
    like = f"%{text}%"
    tenant = m.Tenant
    columns = (tenant.id, tenant.slug, tenant.company_name, tenant.industry, tenant.status)
    by_company = select(*columns).where(
        or_(tenant.company_name.ilike(like), tenant.slug.ilike(like), tenant.email.ilike(like), tenant.phone.ilike(like), tenant.contact_person.ilike(like))
    )
    by_admin = (
        select(*columns)
        .join(m.User, m.User.tenant_id == tenant.id)
        .where(m.User.role == "company_admin", or_(m.User.full_name.ilike(like), m.User.email.ilike(like), m.User.phone.ilike(like)))
    )
    found: dict[str, dict] = {}
    for statement in (by_company, by_admin):
        for row in await rows_on_every_desk(db, statement.order_by(tenant.company_name).limit(25)):
            if row.slug not in PROTECTED_TENANT_SLUGS:
                found[row.id] = {"id": row.id, "reference": row.slug, "company_name": row.company_name, "industry": row.industry, "status": row.status}
    return sorted(found.values(), key=lambda r: r["company_name"].lower())[:25]


async def _company(session: AsyncSession, company_id: str) -> m.Tenant:
    company = await session.get(m.Tenant, company_id)
    if company is None or company.slug in PROTECTED_TENANT_SLUGS:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


def _ticket_row(ticket: m.SupportTicket) -> dict:
    return {"id": ticket.id, "reference": ticket.reference, "subject": ticket.subject, "status": ticket.status, "priority": ticket.priority, "created_at": iso(ticket.created_at)}


async def profile(db: AsyncSession, claims: dict, company_id: str) -> dict:
    """The support facts about one company. Field by field on purpose: nothing is passed through."""
    async with company_db(db, company_id) as session:
        company = await _company(session, company_id)
        admins = (
            await session.execute(select(m.User).where(m.User.tenant_id == company.id, m.User.role == "company_admin").order_by(m.User.full_name).limit(10))
        ).scalars().all()
        users = await session.scalar(select(func.count()).select_from(m.User).where(m.User.tenant_id == company.id, m.User.is_active.is_(True)))
        stores = await session.scalar(select(func.count()).select_from(m.Store).where(m.Store.tenant_id == company.id, m.Store.is_active.is_(True)))
        raised = (
            await session.execute(select(m.SupportTicket).where(m.SupportTicket.tenant_id == company.id).order_by(m.SupportTicket.created_at.desc()).limit(10))
        ).scalars().all()
        out = {
            "id": company.id,
            "reference": company.slug,
            "company_name": company.company_name,
            "industry": company.industry,
            "status": company.status,
            "package": company.package_code,
            "trial_ends_at": iso(company.trial_ends_at),
            "subscription_ends_at": iso(company.subscription_ends_at),
            "support_contact": company.contact_person,
            "phone": company.phone,
            "email": company.email,
            "administrators": [
                {"name": a.full_name, "email": a.email, "phone": a.phone, "active": a.is_active, "locked": auth_guard.is_locked(a, auth_guard.utcnow())} for a in admins
            ],
            "active_users": int(users or 0),
            "active_stores": int(stores or 0),
            "tickets": [_ticket_row(t) for t in raised],
        }
    # Tickets Ribdigi House staff raised for this company are filed under Ribdigi House.
    ours = (
        await db.execute(
            select(m.SupportTicket)
            .join(m.HcContact, m.HcContact.id == m.SupportTicket.contact_id)
            .where(m.SupportTicket.tenant_id == claims["tenant_id"], m.HcContact.linked_tenant_id == company_id)
            .order_by(m.SupportTicket.created_at.desc())
            .limit(10)
        )
    ).scalars().all()
    out["tickets"] = sorted(out["tickets"] + [_ticket_row(t) for t in ours], key=lambda t: t["created_at"] or "", reverse=True)[:10]
    # One build serves every company; health is for the whole platform, not per company.
    out["software_version"] = settings.RIBDIGI_BUILD_ID
    await contacts.audit(db, claims, "company_looked_up", "tenant", company_id, {"company": out["company_name"]})
    return out


# ------------------------------------------------------------------ grants


def _state(grant: m.HcSupportAccess) -> str:
    if grant.status == "active" and grant.expires_at <= utcnow():
        return "expired"
    return grant.status


async def _serialize(db: AsyncSession, grants: list[m.HcSupportAccess], tenant_id: str) -> list[dict]:
    names = await contacts.staff_names(db, tenant_id, [user_id for g in grants for user_id in (g.requested_by, g.decided_by)])
    ids = [g.id for g in grants]
    actions = (
        (await db.execute(select(m.HcSupportAction).where(m.HcSupportAction.access_id.in_(ids)).order_by(m.HcSupportAction.created_at))).scalars().all() if ids else []
    )
    return [
        {
            "id": g.id,
            "company_id": g.company_id,
            "company_name": g.company_name,
            "requested_by_id": g.requested_by,
            "requested_by": names.get(g.requested_by),
            "decided_by": names.get(g.decided_by),
            "reason": g.reason,
            "minutes": g.minutes,
            "status": _state(g),
            "requested_at": iso(g.requested_at),
            "starts_at": iso(g.starts_at),
            "expires_at": iso(g.expires_at),
            "ended_at": iso(g.ended_at),
            "actions": [{"action": a.action, "target": a.target, "at": iso(a.created_at)} for a in actions if a.access_id == g.id],
        }
        for g in grants
    ]


async def grants(db: AsyncSession, claims: dict, company_id: str | None = None) -> list[dict]:
    """Approvers see everyone's; others see their own."""
    where = [m.HcSupportAccess.tenant_id == claims["tenant_id"]]
    if not can(claims, "approve_access"):
        where.append(m.HcSupportAccess.requested_by == claims["sub"])
    if company_id:
        where.append(m.HcSupportAccess.company_id == company_id)
    rows = (await db.execute(select(m.HcSupportAccess).where(*where).order_by(m.HcSupportAccess.requested_at.desc()).limit(100))).scalars().all()
    return await _serialize(db, list(rows), claims["tenant_id"])


async def _grant(db: AsyncSession, claims: dict, access_id: str) -> m.HcSupportAccess:
    row = (
        await db.execute(select(m.HcSupportAccess).where(m.HcSupportAccess.id == access_id).with_for_update())
    ).scalar_one_or_none()
    if row is None or row.tenant_id != claims["tenant_id"]:
        raise HTTPException(status_code=404, detail="Access request not found")
    return row


async def request_access(db: AsyncSession, claims: dict, company_id: str, *, reason: str, minutes: int, ticket_id: str | None) -> dict:
    need(claims, "elevate")
    async with company_db(db, company_id) as session:
        company = await _company(session, company_id)
        name = company.company_name
    open_one = (
        await db.execute(
            select(m.HcSupportAccess).where(
                m.HcSupportAccess.tenant_id == claims["tenant_id"],
                m.HcSupportAccess.company_id == company_id,
                m.HcSupportAccess.requested_by == claims["sub"],
                m.HcSupportAccess.status.in_(("pending", "active")),
            )
        )
    ).scalars().all()
    if any(_state(g) != "expired" for g in open_one):
        raise HTTPException(status_code=409, detail="You already have a request or access open for this company")
    row = m.HcSupportAccess(
        tenant_id=claims["tenant_id"], company_id=company_id, company_name=name, requested_by=claims["sub"],
        reason=reason, minutes=minutes, ticket_id=ticket_id, requested_at=utcnow(), status="pending",
    )
    db.add(row)
    await db.flush()
    await contacts.audit(db, claims, "support_access_requested", "hc_support_access", row.id, {"company": name, "reason": reason, "minutes": minutes})
    approvers = sorted(role for role, caps in CAPS.items() if "approve_access" in caps)
    await notifications_svc.create_notification(
        db, tenant_id=claims["tenant_id"], roles=approvers, exclude_user_ids={claims["sub"]}, title="Support access needs approval",
        message=f"{name}: {reason}"[:400], entity_type="hc_support_access", entity_id=row.id, send_email=False,
    )
    return (await _serialize(db, [row], claims["tenant_id"]))[0]


async def decide(db: AsyncSession, claims: dict, access_id: str, *, approve: bool) -> dict:
    need(claims, "approve_access")
    row = await _grant(db, claims, access_id)
    if row.status != "pending":
        raise HTTPException(status_code=409, detail="That request has already been decided")
    # A second person approves. The software owner may approve their own: there may be nobody else.
    if row.requested_by == claims["sub"] and claims.get("role") not in OWNER_ROLES:
        raise HTTPException(status_code=403, detail="Somebody else has to approve your request")
    row.decided_by = claims["sub"]
    if not approve:
        row.status = "rejected"
        await contacts.audit(db, claims, "support_access_rejected", "hc_support_access", row.id)
    else:
        row.status, row.starts_at = "active", utcnow()
        row.expires_at = row.starts_at + timedelta(minutes=row.minutes)
        details = {"reason": row.reason, "minutes": row.minutes, "requested_by": row.requested_by, "approved_by": claims["sub"]}
        await contacts.audit(db, claims, "support_access_started", "hc_support_access", row.id, {**details, "company": row.company_name})
        async with company_db(db, row.company_id) as session:
            await audit_svc.record_event(
                session, tenant_id=row.company_id, user_id=row.requested_by, action="support_access_started",
                entity="support_access", entity_id=row.id, details=details, module="house_crm",
            )
            await notifications_svc.create_notification(
                session, tenant_id=row.company_id, roles=["company_admin"], title="Ribdigi House support has access",
                message=f"For {row.minutes} minutes: {row.reason}. Sign-in help and setup details only; it appears in your audit log."[:400],
                entity_type="support_access", entity_id=row.id, send_email=True,
            )
    await db.flush()
    return (await _serialize(db, [row], claims["tenant_id"]))[0]


async def end(db: AsyncSession, claims: dict, access_id: str) -> dict:
    row = await _grant(db, claims, access_id)
    if row.requested_by != claims["sub"] and not can(claims, "approve_access"):
        raise HTTPException(status_code=403, detail="Not your access")
    if row.status in {"pending", "active"}:
        was_active = row.status == "active"
        row.status, row.ended_at, row.ended_by = "ended", utcnow(), claims["sub"]
        await contacts.audit(db, claims, "support_access_ended", "hc_support_access", row.id)
        if was_active:
            async with company_db(db, row.company_id) as session:
                await audit_svc.record_event(
                    session, tenant_id=row.company_id, user_id=claims["sub"], action="support_access_ended",
                    entity="support_access", entity_id=row.id, details={}, module="house_crm",
                )
    await db.flush()
    return (await _serialize(db, [row], claims["tenant_id"]))[0]


async def close_expired(db: AsyncSession) -> int:
    """Record the end of access whose time ran out (called by the sweep job)."""
    rows = (
        await db.execute(
            select(m.HcSupportAccess).where(m.HcSupportAccess.status == "active", m.HcSupportAccess.expires_at <= utcnow()).with_for_update(skip_locked=True).limit(50)
        )
    ).scalars().all()
    for row in rows:
        row.status, row.ended_at = "expired", row.expires_at
        async with company_db(db, row.company_id) as session:
            await audit_svc.record_event(
                session, tenant_id=row.company_id, user_id=row.requested_by, action="support_access_ended",
                entity="support_access", entity_id=row.id, details={"why": "time ran out"}, module="house_crm",
            )
        await db.commit()
    return len(rows)


# ------------------------------------------------------------------ what a grant allows


async def _use(db: AsyncSession, session: AsyncSession, claims: dict, grant: m.HcSupportAccess, action: str, target: str | None) -> None:
    """Record before doing, so nothing happens that is not on file."""
    db.add(m.HcSupportAction(tenant_id=claims["tenant_id"], access_id=grant.id, user_id=claims["sub"], action=action, target=(target or "")[:200] or None, created_at=utcnow()))
    await audit_svc.record_event(
        session, tenant_id=grant.company_id, user_id=claims["sub"], action=f"support_{action}",
        entity="support_access", entity_id=grant.id, details={"target": target} if target else {}, module="house_crm",
    )
    await db.flush()


async def _live_grant(db: AsyncSession, claims: dict, access_id: str) -> m.HcSupportAccess:
    need(claims, "elevate")
    row = await _grant(db, claims, access_id)
    if row.requested_by != claims["sub"]:
        raise HTTPException(status_code=403, detail="This access was given to somebody else")
    if _state(row) != "active":
        raise HTTPException(status_code=403, detail={"code": "NO_SUPPORT_ACCESS", "message": "This access is not active. Request it again."})
    return row


async def view_setup(db: AsyncSession, claims: dict, access_id: str) -> dict:
    grant = await _live_grant(db, claims, access_id)
    async with company_db(db, grant.company_id) as session:
        await _use(db, session, claims, grant, "viewed_setup", None)
        company = await _company(session, grant.company_id)
        stores = (await session.execute(select(m.Store).where(m.Store.tenant_id == company.id).order_by(m.Store.name).limit(200))).scalars().all()
        warehouses = (await session.execute(select(m.Warehouse).where(m.Warehouse.tenant_id == company.id).order_by(m.Warehouse.name).limit(200))).scalars().all()
        return {
            "modules": sorted(packages.resolve_enabled_modules(company)),
            "timezone": company.timezone,
            "currency": company.currency,
            "inactivity_timeout_minutes": company.inactivity_timeout_minutes,
            "stores": [{"name": s.name, "code": s.code, "active": s.is_active} for s in stores],
            "warehouses": [{"name": w.name, "code": w.code, "active": w.is_active, "linked_to_store": bool(w.store_id)} for w in warehouses],
        }


async def view_users(db: AsyncSession, claims: dict, access_id: str) -> list[dict]:
    grant = await _live_grant(db, claims, access_id)
    async with company_db(db, grant.company_id) as session:
        await _use(db, session, claims, grant, "viewed_users", None)
        users = (await session.execute(select(m.User).where(m.User.tenant_id == grant.company_id).order_by(m.User.full_name).limit(500))).scalars().all()
        now = auth_guard.utcnow()
        return [
            {
                "id": u.id, "name": u.full_name, "email": u.email, "username": u.username, "role": u.role, "active": u.is_active,
                "email_verified": u.email_verified, "two_step": bool(u.totp_enabled), "locked": auth_guard.is_locked(u, now),
                "failed_attempts": int(u.failed_login_attempts or 0),
            }
            for u in users
        ]


async def _company_user(session: AsyncSession, company_id: str, user_id: str) -> m.User:
    user = await session.get(m.User, user_id)
    if user is None or user.tenant_id != company_id:
        raise HTTPException(status_code=404, detail="User not found")
    return user


async def view_sign_ins(db: AsyncSession, claims: dict, access_id: str, user_id: str) -> list[dict]:
    grant = await _live_grant(db, claims, access_id)
    async with company_db(db, grant.company_id) as session:
        user = await _company_user(session, grant.company_id, user_id)
        await _use(db, session, claims, grant, "viewed_sign_ins", user.email)
        events = await auth_guard.recent_auth_events(session, tenant_id=grant.company_id, user_id=user.id, limit=20)
        # What happened and when; not the person's address or device.
        return [{"action": e.get("action"), "at": e.get("created_at")} for e in events]


async def unlock_user(db: AsyncSession, claims: dict, access_id: str, user_id: str, request: Request) -> None:
    grant = await _live_grant(db, claims, access_id)
    async with company_db(db, grant.company_id) as session:
        user = await _company_user(session, grant.company_id, user_id)
        await _use(db, session, claims, grant, "unlocked_user", user.email)
        await auth_guard.unlock_account(
            session, user, actor_id=claims["sub"], actor_tenant_id=claims["tenant_id"], request=request, note=f"Support access: {grant.reason}"
        )
