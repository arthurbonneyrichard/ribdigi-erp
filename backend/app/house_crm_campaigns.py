"""WhatsApp campaigns: approved templates to a chosen group, after a second person approves.

Rules that hold at every step:

* Anyone who has opted out is never included; a marketing template also needs their consent.
  Both are checked again at the moment of sending.
* The sweep claims recipients before sending and each send carries its own reference, so two workers
  or a restart cannot message a person twice. When it cannot know whether Meta got a message, it does
  not try again.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_contacts as contacts
from app import house_crm_inbox as inbox
from app import house_crm_quotes as quoting
from app import house_whatsapp as wa
from app import models as m
from app import notifications as notifications_svc
from app import storage
from app.honesty import money_json
from app.house_crm_access import CAPS
from app.house_crm_contacts import iso, utcnow

logger = logging.getLogger("ribdigi.house_crm")

CATEGORIES = (
    "erp_promotion", "product_announcement", "service_promotion", "new_features", "special_offer",
    "appreciation", "renewal_reminder", "educational", "event",
)
OWNER_ROLES = {"super_admin", "platform_owner"}
MAX_RECIPIENTS = 10_000
BATCH = 60  # per campaign per minute
MAX_ATTEMPTS = 3
STUCK_AFTER = timedelta(minutes=15)
REPLY_DAYS = 7
SALE_DAYS = 30
# Meta error numbers (WhatsApp Cloud API error codes).
RATE_LIMITED = {4, 80007, 130429}
PAIR_LIMITED = {131056}
QUALITY_HOLD = {131048, 131064}
NOT_TO_BE_RETRIED = {131049}
STOPPED_MARKETING = {131050}


# ------------------------------------------------------------------ who


def _segment_filters(tenant_id: str, segment: dict) -> list:
    where = [m.HcContact.tenant_id == tenant_id, m.HcContact.status == "active"]
    if segment.get("categories"):
        where.append(m.HcContact.category.in_(segment["categories"]))
    if segment.get("industries"):
        where.append(func.lower(m.HcContact.industry).in_([v.lower() for v in segment["industries"]]))
    if segment.get("sources"):
        where.append(m.HcContact.source.in_(segment["sources"]))
    if segment.get("location"):
        where.append(m.HcContact.location.ilike(f"%{segment['location']}%"))
    if segment.get("quiet_days"):
        cutoff = utcnow() - timedelta(days=int(segment["quiet_days"]))
        where.append((m.HcContact.last_contact_at.is_(None)) | (m.HcContact.last_contact_at < cutoff))
    return where


async def audience(db: AsyncSession, tenant_id: str, segment: dict, template_category: str) -> tuple[list, dict]:
    """The people a campaign would reach, and why others in the group are left out."""
    # Every matching contact, a few columns each: a limit here would silently leave people out.
    c = m.HcContact
    rows = (
        await db.execute(
            select(c.id, c.name, c.business_name, c.tags, c.phone_key, c.opted_out_at, c.marketing_consent)
            .where(*_segment_filters(tenant_id, segment))
            .order_by(c.name, c.id)
        )
    ).all()
    tags = {t.lower() for t in segment.get("tags") or []}
    if tags:
        rows = [r for r in rows if tags & {str(t).lower() for t in r.tags or []}]
    left_out = {"no_phone": 0, "opted_out": 0, "no_consent": 0}
    chosen = []
    for row in rows:
        if not row.phone_key:
            left_out["no_phone"] += 1
        elif row.opted_out_at:
            left_out["opted_out"] += 1
        elif template_category == "MARKETING" and not row.marketing_consent:
            left_out["no_consent"] += 1
        else:
            chosen.append(row)
    return chosen, left_out


def personalise(params: list[str], contact: m.HcContact) -> list[str]:
    values = {"{name}": contact.name, "{first_name}": (contact.name.split() or [contact.name])[0], "{business_name}": contact.business_name or contact.name}
    out = []
    for text in params:
        for token, value in values.items():
            text = text.replace(token, value)
        out.append(text)
    return out


# ------------------------------------------------------------------ records


async def _get(db: AsyncSession, tenant_id: str, campaign_id: str, *, lock: bool = False) -> m.HcCampaign:
    query = select(m.HcCampaign).where(m.HcCampaign.id == campaign_id, m.HcCampaign.tenant_id == tenant_id)
    if lock:
        query = query.with_for_update()
    row = (await db.execute(query.execution_options(populate_existing=True))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return row


async def _counts(db: AsyncSession, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(m.HcCampaignRecipient.campaign_id, m.HcCampaignRecipient.status, func.count())
            .where(m.HcCampaignRecipient.campaign_id.in_(ids))
            .group_by(m.HcCampaignRecipient.campaign_id, m.HcCampaignRecipient.status)
        )
    ).all()
    out: dict[str, dict] = {}
    for campaign_id, status, count in rows:
        out.setdefault(campaign_id, {})[status] = count
    return out


def _serialize(row: m.HcCampaign, names: dict, counts: dict) -> dict:
    return {
        "id": row.id, "name": row.name, "category": row.category, "status": row.status, "number_id": row.number_id,
        "template_name": row.template_name, "template_language": row.template_language, "params": row.params or [],
        "segment": row.segment or {}, "media_name": row.media_name, "scheduled_at": iso(row.scheduled_at),
        "unit_cost": float(row.unit_cost) if row.unit_cost is not None else None, "last_error": row.last_error,
        "created_by_id": row.created_by, "created_by": names.get(row.created_by), "approved_by": names.get(row.approved_by),
        "approved_at": iso(row.approved_at), "started_at": iso(row.started_at), "finished_at": iso(row.finished_at),
        "created_at": iso(row.created_at), "recipients": sum(counts.values()), "queue": counts,
    }


async def search(db: AsyncSession, tenant_id: str) -> list[dict]:
    rows = (await db.execute(select(m.HcCampaign).where(m.HcCampaign.tenant_id == tenant_id).order_by(m.HcCampaign.created_at.desc()).limit(200))).scalars().all()
    names = await contacts.staff_names(db, tenant_id, [u for r in rows for u in (r.created_by, r.approved_by)])
    counts = await _counts(db, [r.id for r in rows])
    return [_serialize(r, names, counts.get(r.id, {})) for r in rows]


async def results(db: AsyncSession, row: m.HcCampaign) -> dict:
    """Delivery from WhatsApp's receipts; replies, opt-outs, leads and sales from what followed.

    A reply or opt-out counts within 7 days of the send; a new lead or an accepted quotation within
    30 days. A person in two campaigns counts towards both.
    """
    sent = (
        await db.execute(
            select(m.HcCampaignRecipient.contact_id, m.HcCampaignRecipient.sent_at, m.HcMessage.status, m.HcMessage.conversation_id, m.HcMessage.billable)
            .join(m.HcMessage, m.HcMessage.id == m.HcCampaignRecipient.message_id)
            .where(m.HcCampaignRecipient.campaign_id == row.id, m.HcCampaignRecipient.status == "sent")
        )
    ).all()
    states = (await _counts(db, [row.id])).get(row.id, {})
    out = {
        "recipients": sum(states.values()),
        "sent": len(sent),
        "delivered": sum(1 for s in sent if s.status in {"delivered", "read"}),
        "read": sum(1 for s in sent if s.status == "read"),
        # Refused when sending, or reported undeliverable afterwards.
        "failed": states.get("failed", 0) + sum(1 for s in sent if s.status == "failed"),
        "skipped": states.get("skipped", 0),
        "replies": 0, "opt_outs": 0, "leads": 0, "sales": 0, "sales_value": 0.0,
        "billable": sum(1 for s in sent if s.billable), "cost": None,
    }
    if row.unit_cost is not None:
        out["cost"] = money_json(round(out["billable"] * float(row.unit_cost), 2))
    if not sent:
        return out
    when = {s.contact_id: s.sent_at for s in sent}
    ids = list(when)
    first = min(when.values())
    inbound = (
        await db.execute(
            select(m.HcConversation.contact_id, m.HcMessage.created_at)
            .join(m.HcConversation, m.HcConversation.id == m.HcMessage.conversation_id)
            .where(m.HcMessage.tenant_id == row.tenant_id, m.HcMessage.direction == "in", m.HcMessage.created_at >= first, m.HcConversation.contact_id.in_(ids))
        )
    ).all()
    out["replies"] = len({cid for cid, at in inbound if when[cid] <= at <= when[cid] + timedelta(days=REPLY_DAYS)})
    people = (await db.execute(select(m.HcContact.id, m.HcContact.opted_out_at, m.MktProspect.created_at).outerjoin(m.MktProspect, m.MktProspect.id == m.HcContact.linked_prospect_id).where(m.HcContact.id.in_(ids)))).all()
    out["opt_outs"] = sum(1 for cid, stopped, _ in people if stopped and when[cid] <= stopped <= when[cid] + timedelta(days=REPLY_DAYS))
    out["leads"] = sum(1 for cid, _, lead_at in people if lead_at and when[cid] <= lead_at <= when[cid] + timedelta(days=SALE_DAYS))
    accepted = (
        await db.execute(
            select(m.HcQuote.contact_id, m.HcQuote.accepted_at, m.SalesQuotation.total_amount)
            .join(m.SalesQuotation, m.SalesQuotation.id == m.HcQuote.quotation_id)
            .where(m.HcQuote.contact_id.in_(ids), m.HcQuote.accepted_at.is_not(None))
        )
    ).all()
    won = [total for cid, at, total in accepted if when[cid] <= at <= when[cid] + timedelta(days=SALE_DAYS)]
    out["sales"], out["sales_value"] = len(won), money_json(round(sum(float(t or 0) for t in won), 2))
    return out


async def detail(db: AsyncSession, tenant_id: str, campaign_id: str) -> dict:
    row = await _get(db, tenant_id, campaign_id)
    names = await contacts.staff_names(db, tenant_id, [row.created_by, row.approved_by])
    counts = await _counts(db, [row.id])
    problems = (
        await db.execute(
            select(m.HcContact.name, m.HcCampaignRecipient.status, m.HcCampaignRecipient.error)
            .join(m.HcContact, m.HcContact.id == m.HcCampaignRecipient.contact_id)
            .where(m.HcCampaignRecipient.campaign_id == row.id, m.HcCampaignRecipient.error.is_not(None))
            .order_by(m.HcContact.name)
            .limit(50)
        )
    ).all()
    return {
        **_serialize(row, names, counts.get(row.id, {})),
        "results": await results(db, row),
        "currency": await quoting.house_currency(db, tenant_id),
        "problems": [{"name": n, "status": s, "error": e} for n, s, e in problems],
    }


async def save(db: AsyncSession, claims: dict, data: dict, campaign_id: str | None = None) -> dict:
    tenant_id = claims["tenant_id"]
    row = await _get(db, tenant_id, campaign_id, lock=True) if campaign_id else None
    if row is not None and row.status != "draft":
        raise HTTPException(status_code=409, detail="Only a draft can be changed")
    number = await db.get(m.HcWhatsappNumber, data["number_id"])
    if number is None or number.tenant_id != tenant_id:
        raise HTTPException(status_code=422, detail="Choose a WhatsApp number")
    if row is None:
        row = m.HcCampaign(id=str(uuid.uuid4()), tenant_id=tenant_id, created_by=claims["sub"], created_at=utcnow(), status="draft")
        db.add(row)
    for field in ("name", "category", "number_id", "template_name", "template_language", "params", "segment", "scheduled_at", "unit_cost"):
        setattr(row, field, data.get(field))
    row.last_error = None
    await db.flush()
    await contacts.audit(db, claims, "campaign_saved", "hc_campaign", row.id, {"name": row.name})
    return await detail(db, tenant_id, row.id)


async def set_media(db: AsyncSession, claims: dict, campaign_id: str, data: bytes | None, mime: str | None, filename: str | None) -> dict:
    row = await _get(db, claims["tenant_id"], campaign_id, lock=True)
    if row.status != "draft":
        raise HTTPException(status_code=409, detail="Only a draft can be changed")
    if data is None:
        row.media_key = row.media_mime = row.media_name = None
    else:
        if inbox.check_media(data, mime or "") not in {"image", "video", "document"}:
            raise HTTPException(status_code=422, detail="Attach a picture, video or PDF")
        row.media_key = inbox._store_media(row.tenant_id, data, mime, filename or "attachment")
        row.media_mime, row.media_name = mime, (filename or "attachment")[:180]
    await db.flush()
    return await detail(db, claims["tenant_id"], row.id)


def _header_kind(row: m.HcCampaign) -> str | None:
    return inbox.OUTGOING_MEDIA[row.media_mime][0] if row.media_key else None


async def _template(db: AsyncSession, row: m.HcCampaign) -> tuple[dict, list[dict]]:
    """The approved template as Meta has it now."""
    number = await db.get(m.HcWhatsappNumber, row.number_id)
    if number is None or number.status == "disconnected" or not number.access_token_enc:
        raise HTTPException(status_code=409, detail={"code": "WHATSAPP_NOT_CONNECTED", "message": "The campaign's number is not connected"})
    known = await inbox.approved_templates(number, wa.decrypt_token(number.access_token_enc))
    template = next((t for t in known if t.get("name") == row.template_name and t.get("language") == row.template_language), None)
    if template is None:
        raise HTTPException(status_code=422, detail="That template is not approved on this WhatsApp account")
    return template, known


async def preview(db: AsyncSession, tenant_id: str, campaign_id: str) -> dict:
    row = await _get(db, tenant_id, campaign_id)
    template, known = await _template(db, row)
    category = str(template.get("category", "")).upper()
    people, left_out = await audience(db, tenant_id, row.segment or {}, category)
    sample = people[0] if people else m.HcContact(name="Ama Mensah", business_name="Ama's Shop", marketing_consent=True)
    _content, rendered, _ = inbox.build_template(
        known, sample, row.template_name, row.template_language, personalise(row.params or [], sample), header_kind=_header_kind(row)
    )
    return {
        "recipients": len(people), "left_out": left_out, "template_category": category, "text": rendered,
        "sample_name": sample.name if people else None, "media_name": row.media_name,
    }


async def submit(db: AsyncSession, claims: dict, campaign_id: str) -> dict:
    row = await _get(db, claims["tenant_id"], campaign_id, lock=True)
    if row.status != "draft":
        raise HTTPException(status_code=409, detail="This campaign has already been submitted")
    shown = await preview(db, claims["tenant_id"], campaign_id)
    if not shown["recipients"]:
        raise HTTPException(status_code=422, detail="Nobody in that group can receive this message")
    if shown["recipients"] > MAX_RECIPIENTS:
        raise HTTPException(status_code=422, detail=f"Narrow the group: at most {MAX_RECIPIENTS:,} people in one campaign")
    row.status, row.last_error = "pending_approval", None
    await contacts.audit(db, claims, "campaign_submitted", "hc_campaign", row.id, {"recipients": shown["recipients"]})
    await notifications_svc.create_notification(
        db, tenant_id=row.tenant_id, roles=sorted(r for r, caps in CAPS.items() if "approve" in caps), exclude_user_ids={claims["sub"]},
        title="A campaign needs approval", message=f"{row.name}: {shown['recipients']} people"[:400], entity_type="hc_campaign", entity_id=row.id, send_email=False,
    )
    return await detail(db, row.tenant_id, row.id)


async def decide(db: AsyncSession, claims: dict, campaign_id: str, *, approve: bool, reason: str | None) -> dict:
    row = await _get(db, claims["tenant_id"], campaign_id, lock=True)
    if row.status != "pending_approval":
        raise HTTPException(status_code=409, detail="This campaign is not waiting for approval")
    if not approve:
        row.status, row.last_error = "draft", f"Sent back: {reason or 'no reason given'}"[:400]
        await contacts.audit(db, claims, "campaign_sent_back", "hc_campaign", row.id)
        return await detail(db, row.tenant_id, row.id)
    # A second person approves. The software owner may approve their own: there may be nobody else.
    if row.created_by == claims["sub"] and claims.get("role") not in OWNER_ROLES:
        raise HTTPException(status_code=403, detail="Somebody else has to approve your campaign")
    template, _ = await _template(db, row)
    people, _left = await audience(db, row.tenant_id, row.segment or {}, str(template.get("category", "")).upper())
    if not people:
        raise HTTPException(status_code=422, detail="Nobody in that group can receive this message now")
    if len(people) > MAX_RECIPIENTS:
        raise HTTPException(status_code=422, detail=f"The group has grown past {MAX_RECIPIENTS:,} people. Send it back and narrow it.")
    await db.execute(delete(m.HcCampaignRecipient).where(m.HcCampaignRecipient.campaign_id == row.id))
    db.add_all(
        m.HcCampaignRecipient(id=str(uuid.uuid4()), tenant_id=row.tenant_id, campaign_id=row.id, contact_id=p.id, status="queued", attempts=0)
        for p in people
    )
    row.status, row.approved_by, row.approved_at, row.last_error = "scheduled", claims["sub"], utcnow(), None
    row.scheduled_at = row.scheduled_at or utcnow()
    await db.flush()
    await contacts.audit(db, claims, "campaign_approved", "hc_campaign", row.id, {"recipients": len(people)})
    return await detail(db, row.tenant_id, row.id)


async def control(db: AsyncSession, claims: dict, campaign_id: str, action: str) -> dict:
    row = await _get(db, claims["tenant_id"], campaign_id, lock=True)
    allowed = {"pause": {"scheduled", "running"}, "resume": {"paused"}, "cancel": {"draft", "pending_approval", "scheduled", "running", "paused"}}
    if row.status not in allowed[action]:
        raise HTTPException(status_code=409, detail=f"A campaign that is {row.status.replace('_', ' ')} cannot be {action}d")
    if action == "pause":
        row.status = "paused"
    elif action == "resume":
        row.status, row.last_error = "scheduled", None
    else:
        row.status, row.finished_at = "cancelled", utcnow()
        await db.execute(
            update(m.HcCampaignRecipient)
            .where(m.HcCampaignRecipient.campaign_id == row.id, m.HcCampaignRecipient.status == "queued")
            .values(status="skipped", error="Campaign cancelled")
        )
    await contacts.audit(db, claims, f"campaign_{action}", "hc_campaign", row.id)
    return await detail(db, row.tenant_id, row.id)


# ------------------------------------------------------------------ sending (called by the sweep job)


async def _recover(db: AsyncSession, campaign_id: str) -> None:
    """Recipients a stopped worker left half done. Send again only if nothing was ever written."""
    rows = (
        await db.execute(
            select(m.HcCampaignRecipient)
            .where(m.HcCampaignRecipient.campaign_id == campaign_id, m.HcCampaignRecipient.status == "sending", m.HcCampaignRecipient.next_try_at < utcnow() - STUCK_AFTER)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for row in rows:
        message = (
            await db.execute(select(m.HcMessage).where(m.HcMessage.tenant_id == row.tenant_id, m.HcMessage.client_ref == _ref(row)))
        ).scalar_one_or_none()
        if message is None:
            row.status = "queued"
        elif message.status in {"sent", "delivered", "read"}:
            row.status, row.message_id, row.sent_at = "sent", message.id, message.created_at
        else:
            row.status, row.message_id = "failed", message.id
            row.error = (message.error or "Not known whether it was sent; not tried again")[:300]
    await db.commit()


def _ref(row: m.HcCampaignRecipient) -> str:
    return f"c-{row.id}-{row.attempts}"


async def _claim(db: AsyncSession, campaign_id: str) -> list[str]:
    now = utcnow()
    rows = (
        await db.execute(
            select(m.HcCampaignRecipient)
            .where(
                m.HcCampaignRecipient.campaign_id == campaign_id,
                m.HcCampaignRecipient.status == "queued",
                (m.HcCampaignRecipient.next_try_at.is_(None)) | (m.HcCampaignRecipient.next_try_at <= now),
            )
            .order_by(m.HcCampaignRecipient.id)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for row in rows:
        row.status, row.next_try_at = "sending", now
        row.attempts += 1
    ids = [row.id for row in rows]
    await db.commit()
    return ids


async def _release(db: AsyncSession, ids: list[str]) -> None:
    """Hand back claimed recipients that were not tried."""
    if ids:
        await db.execute(
            update(m.HcCampaignRecipient)
            .where(m.HcCampaignRecipient.id.in_(ids), m.HcCampaignRecipient.status == "sending")
            .values(status="queued", attempts=m.HcCampaignRecipient.attempts - 1, next_try_at=None)
        )
        await db.commit()


def _later(row: m.HcCampaignRecipient, minutes: int, error: str) -> None:
    error = (error or "")[:300]
    if row.attempts >= MAX_ATTEMPTS:
        row.status, row.error = "failed", error
    else:
        row.status, row.error, row.next_try_at = "queued", error, utcnow() + timedelta(minutes=minutes)


async def _pause(db: AsyncSession, campaign: m.HcCampaign, why: str) -> None:
    campaign.status, campaign.last_error = "paused", why[:400]
    await notifications_svc.create_notification(
        db, tenant_id=campaign.tenant_id, roles=sorted(r for r, caps in CAPS.items() if "approve" in caps),
        title="A campaign was paused", message=f"{campaign.name}: {why}"[:400], entity_type="hc_campaign", entity_id=campaign.id, send_email=False,
    )


async def _send_batch(db: AsyncSession, campaign_id: str, tenant_id: str) -> int:
    campaign = await _get(db, tenant_id, campaign_id)
    ids = await _claim(db, campaign_id)
    if not ids:
        return 0
    try:
        _template_row, known = await _template(db, campaign)
        uploaded = None
        if campaign.media_key:
            number = await db.get(m.HcWhatsappNumber, campaign.number_id)
            data = storage.read_object(campaign.media_key, tenant_id=tenant_id).data
            media_id = await wa.upload_media(number.phone_number_id, wa.decrypt_token(number.access_token_enc), data, campaign.media_mime, campaign.media_name)
            uploaded = (_header_kind(campaign), media_id, campaign.media_name)
    except Exception as exc:  # noqa: BLE001 - nothing was sent: hand the recipients back and pause
        if not isinstance(exc, (HTTPException, wa.WhatsAppError)):
            logger.exception("Campaign %s could not be prepared", campaign_id)
        await _release(db, ids)
        campaign = await _get(db, tenant_id, campaign_id, lock=True)
        detail_ = exc.detail if isinstance(exc, HTTPException) else str(exc) if isinstance(exc, wa.WhatsAppError) else "The attached file could not be read"
        await _pause(db, campaign, detail_.get("message") if isinstance(detail_, dict) else str(detail_))
        await db.commit()
        return 0

    sent = 0
    for index, recipient_id in enumerate(ids):
        campaign = await _get(db, tenant_id, campaign_id)
        if campaign.status != "running":
            await _release(db, ids[index:])
            break
        row = await db.get(m.HcCampaignRecipient, recipient_id, populate_existing=True)
        contact = await db.get(m.HcContact, row.contact_id, populate_existing=True)
        if contact is None or contact.status != "active" or contact.opted_out_at or not contact.phone_key:
            row.status, row.error = "skipped", "Opted out" if contact and contact.opted_out_at else "No longer reachable"
            await db.commit()
            continue
        try:
            conversation = await inbox.thread_for(db, tenant_id, contact, campaign.number_id, status="resolved")
            message, code = await inbox.deliver(
                db, conversation, contact, client_ref=_ref(row), sent_by=None, by_person=False,
                template=(campaign.template_name, campaign.template_language, personalise(campaign.params or [], contact)),
                known=known, uploaded=uploaded,
            )
        except HTTPException as exc:
            await db.rollback()
            row = await db.get(m.HcCampaignRecipient, recipient_id, populate_existing=True)
            found = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
            if found.get("code") == "NO_MARKETING_CONSENT":
                row.status, row.error = "skipped", "No consent"
                await db.commit()
                continue
            row.status, row.error = "failed", str(found.get("message"))[:300]
            await db.commit()
            continue
        except IntegrityError:
            # The person wrote in at the same moment and their chat was just made. Try on the next pass.
            await db.rollback()
            await _release(db, [recipient_id])
            continue
        row = await db.get(m.HcCampaignRecipient, recipient_id, populate_existing=True)
        row.message_id = message.id
        if message.status != "failed":
            row.status, row.error, row.sent_at = "sent", None, utcnow()
            sent += 1
        elif code in RATE_LIMITED:
            _later(row, 5, message.error)
            await db.commit()
            await _release(db, ids[index + 1 :])
            break
        elif code in PAIR_LIMITED:
            _later(row, 10, message.error)
        elif code in QUALITY_HOLD:
            _later(row, 60, message.error)
            await _pause(db, await _get(db, tenant_id, campaign_id, lock=True), f"Meta is holding sends back: {message.error}")
            await db.commit()
            await _release(db, ids[index + 1 :])
            break
        else:
            row.status, row.error = "failed", (message.error or "")[:300]
            if code in STOPPED_MARKETING:
                contact = await db.get(m.HcContact, row.contact_id)
                contact.opted_out_at, contact.marketing_consent = utcnow(), False
        await db.commit()
    return sent


async def run_due(db: AsyncSession) -> int:
    """Start campaigns whose time has come and send the next batch of each running one."""
    now = utcnow()
    await db.execute(
        update(m.HcCampaign)
        .where(m.HcCampaign.status == "scheduled", m.HcCampaign.scheduled_at <= now)
        .values(status="running", started_at=func.coalesce(m.HcCampaign.started_at, now))
    )
    await db.commit()
    running = (await db.execute(select(m.HcCampaign.id, m.HcCampaign.tenant_id).where(m.HcCampaign.status == "running"))).all()
    total = 0
    for campaign_id, tenant_id in running:
        try:
            await _recover(db, campaign_id)
            total += await _send_batch(db, campaign_id, tenant_id)
            left = await db.scalar(
                select(func.count()).select_from(m.HcCampaignRecipient).where(m.HcCampaignRecipient.campaign_id == campaign_id, m.HcCampaignRecipient.status.in_(("queued", "sending")))
            )
            if not left:
                await db.execute(update(m.HcCampaign).where(m.HcCampaign.id == campaign_id, m.HcCampaign.status == "running").values(status="done", finished_at=utcnow()))
            await db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Campaign %s failed this pass", campaign_id)
            await db.rollback()
    return total
