"""The central Ribdigi House contact book: matching by number, editing and merging.

Only people who write to Ribdigi House (or are added by its staff) are registered here. A company's
own customer lists are never read or copied.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import models as m
from app.honesty import optional_honest_narrative, require_honest_narrative
from app.tenants import PROTECTED_TENANT_SLUGS

CATEGORIES = ("prospect", "house_customer", "erp_tenant")
SOURCES = ("whatsapp", "website", "phone", "instagram", "tiktok", "facebook", "field", "referral", "visit", "email", "other")
TEXT_FIELDS = (
    ("business_name", 180),
    ("address", 400),
    ("location", 200),
    ("industry", 60),
)


def utcnow() -> datetime:
    return datetime.utcnow()


def iso(value: datetime | None) -> str | None:
    return value.replace(microsecond=0).isoformat() + "Z" if value else None


def phone_key(raw: str | None) -> str | None:
    """Digits in international form. A ten-digit number starting 0 is read as a Ghana number."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("0"):
        digits = "233" + digits[1:]
    return digits if 8 <= len(digits) <= 15 else None


async def audit(db: AsyncSession, claims: dict, action: str, entity: str, entity_id: str, details: dict | None = None) -> None:
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        action=action,
        entity=entity,
        entity_id=entity_id,
        details=details or {},
        module="house_crm",
    )


def serialize(row: m.HcContact, names: dict[str, str] | None = None) -> dict:
    names = names or {}
    return {
        "id": row.id,
        "name": row.name,
        "business_name": row.business_name,
        "phone": row.phone,
        "alt_phone": row.alt_phone,
        "email": row.email,
        "address": row.address,
        "location": row.location,
        "industry": row.industry,
        "category": row.category,
        "source": row.source,
        "status": row.status,
        "linked_tenant_id": row.linked_tenant_id,
        "linked_party_id": row.linked_party_id,
        "linked_prospect_id": row.linked_prospect_id,
        "sales_owner_id": row.sales_owner_id,
        "sales_owner": names.get(row.sales_owner_id or ""),
        "support_owner_id": row.support_owner_id,
        "support_owner": names.get(row.support_owner_id or ""),
        "marketing_consent": row.marketing_consent,
        "opted_out": row.opted_out_at is not None,
        "notes": row.notes,
        "tags": row.tags or [],
        "last_contact_at": iso(row.last_contact_at),
        "created_at": iso(row.created_at),
    }


async def staff_names(db: AsyncSession, tenant_id: str, ids) -> dict[str, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    rows = (await db.execute(select(m.User.id, m.User.full_name).where(m.User.tenant_id == tenant_id, m.User.id.in_(wanted)))).all()
    return {user_id: name for user_id, name in rows}


async def get_member(db: AsyncSession, tenant_id: str, user_id: str) -> m.User:
    from app.house_crm_access import CAPS

    user = await db.get(m.User, user_id)
    if user is None or user.tenant_id != tenant_id or user.role not in CAPS:
        raise HTTPException(status_code=404, detail="That person is not on the CRM team")
    return user


async def get(db: AsyncSession, tenant_id: str, contact_id: str) -> m.HcContact:
    row = await db.get(m.HcContact, contact_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Contact not found")
    return row


async def follow_merges(db: AsyncSession, row: m.HcContact) -> m.HcContact:
    """A merged record keeps its number, so a message from it lands on the record it was merged into."""
    for _ in range(10):
        if not row.merged_into_id:
            break
        row = await get(db, row.tenant_id, row.merged_into_id)
    return row


async def find_by_phone(db: AsyncSession, tenant_id: str, key: str) -> m.HcContact | None:
    row = (await db.execute(select(m.HcContact).where(m.HcContact.tenant_id == tenant_id, m.HcContact.phone_key == key))).scalar_one_or_none()
    return await follow_merges(db, row) if row else None


def _plain(column):
    """A stored number without the spacing people type."""
    for character in (" ", "-", "(", ")"):
        column = func.replace(column, character, "")
    return column


async def link_known_records(db: AsyncSession, row: m.HcContact) -> None:
    """Match a new number against House's own customers, field leads and the companies on the ERP."""
    key = row.phone_key
    if not key:
        return
    tail = f"%{key[-9:]}"
    parties = (
        await db.execute(select(m.Party).where(m.Party.tenant_id == row.tenant_id, m.Party.kind == "customer", _plain(m.Party.phone).like(tail)).limit(5))
    ).scalars()
    for party in parties:
        if phone_key(party.phone) == key:
            row.linked_party_id, row.category = party.id, "house_customer"
            break
    prospects = (
        await db.execute(
            select(m.MktProspect).where(m.MktProspect.tenant_id == row.tenant_id, or_(_plain(m.MktProspect.phone).like(tail), _plain(m.MktProspect.whatsapp).like(tail))).limit(5)
        )
    ).scalars()
    for prospect in prospects:
        if key in {phone_key(prospect.phone), phone_key(prospect.whatsapp)}:
            row.linked_prospect_id = prospect.id
            row.business_name = row.business_name or prospect.business_name
            break
    # A company on the ERP: its registered number, or one of its administrators' numbers.
    candidates = (
        await db.execute(
            select(m.Tenant)
            .outerjoin(m.User, (m.User.tenant_id == m.Tenant.id) & (m.User.role == "company_admin"))
            .where(m.Tenant.slug.not_in(sorted(PROTECTED_TENANT_SLUGS)), or_(_plain(m.Tenant.phone).like(tail), _plain(m.User.phone).like(tail)))
            .limit(10)
        )
    ).scalars().unique()
    matches = []
    for tenant in candidates:
        admin_phones = (await db.execute(select(m.User.phone).where(m.User.tenant_id == tenant.id, m.User.role == "company_admin"))).scalars()
        if key in {phone_key(p) for p in [tenant.phone, *admin_phones] if p}:
            matches.append(tenant)
    # A number shared by two companies says nothing about which one is writing; staff choose.
    if len(matches) == 1:
        row.linked_tenant_id, row.category = matches[0].id, "erp_tenant"
        row.business_name = row.business_name or matches[0].company_name


def _apply_phone(row: m.HcContact, raw: str | None) -> None:
    if not raw:
        row.phone, row.phone_key = None, None
        return
    key = phone_key(raw)
    if not key:
        raise HTTPException(status_code=422, detail="Enter the number with its country code, for example +233 24 123 4567")
    row.phone, row.phone_key = f"+{key}", key


async def _check_owner(db: AsyncSession, tenant_id: str, user_id: str | None) -> None:
    from app.house_crm_access import CAPS

    if not user_id:
        return
    user = await db.get(m.User, user_id)
    if user is None or user.tenant_id != tenant_id or not user.is_active or user.role not in CAPS:
        raise HTTPException(status_code=422, detail="Choose an active member of the CRM team")


async def _check_links(db: AsyncSession, tenant_id: str, data: dict) -> None:
    if data.get("linked_party_id"):
        party = await db.get(m.Party, data["linked_party_id"])
        if party is None or party.tenant_id != tenant_id or party.kind != "customer":
            raise HTTPException(status_code=422, detail="That is not one of Ribdigi House's customers")
    if data.get("linked_tenant_id"):
        tenant = await db.get(m.Tenant, data["linked_tenant_id"])
        if tenant is None or tenant.slug in PROTECTED_TENANT_SLUGS:
            raise HTTPException(status_code=422, detail="Company not found")


async def save(db: AsyncSession, claims: dict, data: dict, row: m.HcContact | None = None) -> m.HcContact:
    """Create or update from the fields actually sent."""
    tenant_id = claims["tenant_id"]
    creating = row is None
    if creating:
        row = m.HcContact(id=str(uuid.uuid4()), tenant_id=tenant_id, created_by=claims["sub"], created_at=utcnow())
    if "name" in data or creating:
        row.name = require_honest_narrative(data.get("name"), label="name", max_length=180)
    for field, size in TEXT_FIELDS:
        if field in data:
            setattr(row, field, optional_honest_narrative(data[field], label=field.replace("_", " "), max_length=size))
    if "phone" in data:
        _apply_phone(row, data["phone"])
        if row.phone_key:
            other = await find_by_phone(db, tenant_id, row.phone_key)
            if other is not None and other.id != row.id:
                raise HTTPException(status_code=409, detail={"code": "DUPLICATE_CONTACT", "message": f"{other.name} already has that number", "contact_id": other.id})
    for field in ("alt_phone", "email", "notes"):
        if field in data:
            setattr(row, field, (str(data[field]).strip() or None) if data[field] else None)
    for field in ("category", "source", "tags"):
        if data.get(field) is not None:
            setattr(row, field, data[field])
    await _check_links(db, tenant_id, data)
    for field in ("linked_tenant_id", "linked_party_id"):
        if field in data:
            setattr(row, field, data[field] or None)
    for field in ("sales_owner_id", "support_owner_id"):
        if field in data:
            await _check_owner(db, tenant_id, data[field])
            setattr(row, field, data[field] or None)
    if data.get("marketing_consent") is not None:
        row.marketing_consent = bool(data["marketing_consent"])
        row.consent_at = utcnow()
        # Only the person can undo their own STOP; staff recording consent does not lift it.
        if not row.marketing_consent:
            row.opted_out_at = row.opted_out_at or utcnow()
    row.updated_at = utcnow()
    if creating:
        if row.phone_key and not data.get("linked_tenant_id") and not data.get("linked_party_id"):
            await link_known_records(db, row)
        db.add(row)
    await db.flush()
    await audit(db, claims, "contact_created" if creating else "contact_updated", "hc_contact", row.id, {"fields": sorted(data)})
    return row


async def make_lead(db: AsyncSession, claims: dict, contact: m.HcContact) -> m.MktProspect:
    """Register a contact as a lead in the field marketing pipeline, owned by whoever asked."""
    from app import field_leads
    from app.field_schemas import AdminProspectCreate

    if contact.linked_prospect_id:
        raise HTTPException(status_code=409, detail="This contact already has a lead")
    payload = AdminProspectCreate(
        business_name=contact.business_name or contact.name,
        contact_name=contact.name,
        phone=contact.phone,
        whatsapp=contact.phone,
        email=contact.email,
        location=contact.location,
    )
    row = await field_leads.register(db, claims["tenant_id"], payload, actor_id=claims["sub"], marketer_id=None)
    row.assigned_to = claims["sub"]
    contact.linked_prospect_id, contact.updated_at = row.id, utcnow()
    return row


async def search(db: AsyncSession, tenant_id: str, *, q: str | None, category: str | None, limit: int, offset: int) -> dict:
    filters = [m.HcContact.tenant_id == tenant_id, m.HcContact.status != "merged"]
    if category:
        filters.append(m.HcContact.category == category)
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        parts = [column.ilike(like, escape="\\") for column in (m.HcContact.name, m.HcContact.business_name, m.HcContact.email, m.HcContact.phone)]
        digits = re.sub(r"\D", "", q)
        if len(digits) >= 4:
            parts.append(m.HcContact.phone_key.like(f"%{digits.lstrip('0')}%"))
        filters.append(or_(*parts))
    total = await db.scalar(select(func.count()).select_from(m.HcContact).where(*filters))
    rows = (
        await db.execute(select(m.HcContact).where(*filters).order_by(m.HcContact.updated_at.desc(), m.HcContact.id).limit(limit).offset(offset))
    ).scalars().all()
    names = await staff_names(db, tenant_id, [r.sales_owner_id for r in rows] + [r.support_owner_id for r in rows])
    return {"total": int(total or 0), "items": [serialize(r, names) for r in rows]}


async def merge(db: AsyncSession, claims: dict, source_id: str, target_id: str) -> m.HcContact:
    """Fold ``source`` into ``target``: its conversations, tickets and empty details move across."""
    tenant_id = claims["tenant_id"]
    if source_id == target_id:
        raise HTTPException(status_code=422, detail="Choose two different contacts")
    source, target = await get(db, tenant_id, source_id), await get(db, tenant_id, target_id)
    if source.merged_into_id or target.merged_into_id:
        raise HTTPException(status_code=409, detail="One of these contacts was already merged")
    for field in ("business_name", "email", "address", "location", "industry", "linked_tenant_id", "linked_party_id", "linked_prospect_id", "sales_owner_id", "support_owner_id"):
        if not getattr(target, field) and getattr(source, field):
            setattr(target, field, getattr(source, field))
    if not target.phone and source.phone:
        key, phone = source.phone_key, source.phone
        source.phone_key = None
        await db.flush()
        target.phone, target.phone_key = phone, key
    elif source.phone and source.phone != target.phone and not target.alt_phone:
        target.alt_phone = source.phone
    if source.notes:
        target.notes = "\n".join(part for part in (target.notes, source.notes) if part)
    target.tags = sorted({*(target.tags or []), *(source.tags or [])}) or None
    # Either record saying no marketing wins.
    target.opted_out_at = target.opted_out_at or source.opted_out_at
    if target.opted_out_at:
        target.marketing_consent = False

    mine = (await db.execute(select(m.HcConversation).where(m.HcConversation.contact_id == target.id))).scalars().all()
    by_number = {c.number_id: c for c in mine}
    for conversation in (await db.execute(select(m.HcConversation).where(m.HcConversation.contact_id == source.id))).scalars().all():
        keep = by_number.get(conversation.number_id)
        if keep is None:
            conversation.contact_id, conversation.updated_at = target.id, utcnow()
            continue
        await db.execute(update(m.HcMessage).where(m.HcMessage.conversation_id == conversation.id).values(conversation_id=keep.id))
        await db.execute(update(m.SupportTicket).where(m.SupportTicket.conversation_id == conversation.id).values(conversation_id=keep.id))
        await db.execute(update(m.HcAiTurn).where(m.HcAiTurn.conversation_id == conversation.id).values(conversation_id=keep.id))
        if conversation.ai_paused and not keep.ai_paused:
            keep.ai_paused, keep.ai_note = True, conversation.ai_note
        keep.unread_count += conversation.unread_count
        newer = (conversation.last_message_at or datetime.min) > (keep.last_message_at or datetime.min)
        if newer:
            keep.last_message_at, keep.last_preview = conversation.last_message_at, conversation.last_preview
        keep.last_inbound_at = max(filter(None, (keep.last_inbound_at, conversation.last_inbound_at)), default=None)
        keep.updated_at = utcnow()
        await db.delete(conversation)
    await db.execute(update(m.SupportTicket).where(m.SupportTicket.contact_id == source.id).values(contact_id=target.id))
    source.status, source.merged_into_id, source.updated_at = "merged", target.id, utcnow()
    target.updated_at = utcnow()
    await db.flush()
    await audit(db, claims, "contacts_merged", "hc_contact", target.id, {"merged": source.id, "name": source.name})
    return target
