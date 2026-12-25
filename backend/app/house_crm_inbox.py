"""The shared WhatsApp inbox: webhook events in, replies out."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_contacts as contacts
from app import house_whatsapp as wa
from app import models as m
from app import notifications as notifications_svc
from app import storage
from app.house_crm_access import CAPS, OPEN_QUEUES, can
from app.house_crm_contacts import iso, utcnow
from app.tenants import PROTECTED_TENANT_SLUGS

logger = logging.getLogger(__name__)

REPLY_WINDOW = timedelta(hours=24)
MAX_ATTEMPTS = 5
STATUS_RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}
STOP_WORDS = {"stop", "unsubscribe", "opt out", "optout"}
START_WORDS = {"start", "subscribe"}
# What an agent may attach, with Meta's size ceiling for each.
OUTGOING_MEDIA = {
    "image/jpeg": ("image", 5), "image/png": ("image", 5),
    "video/mp4": ("video", 16), "audio/mpeg": ("audio", 16), "audio/ogg": ("audio", 16), "audio/mp4": ("audio", 16),
    "application/pdf": ("document", 16), "text/plain": ("document", 16),
    "application/msword": ("document", 16), "application/vnd.ms-excel": ("document", 16),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ("document", 16),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ("document", 16),
}
MEDIA_EXT = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4", "video/3gpp": ".3gp",
    "audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac", "audio/amr": ".amr",
    "application/pdf": ".pdf",
}


async def house_tenant(db: AsyncSession) -> m.Tenant | None:
    return (
        await db.execute(select(m.Tenant).where(m.Tenant.slug.in_(sorted(PROTECTED_TENANT_SLUGS))).order_by(m.Tenant.slug).limit(1))
    ).scalar_one_or_none()


# ------------------------------------------------------------------ incoming


async def store_event(db: AsyncSession, tenant_id: str, raw: bytes, payload: dict) -> m.HcWebhookEvent | None:
    """Keep the event before acting on it. A second delivery of the same bytes returns None."""
    digest = hashlib.sha256(raw).hexdigest()
    event = m.HcWebhookEvent(tenant_id=tenant_id, body_sha256=digest, payload=payload, received_at=utcnow())
    try:
        async with db.begin_nested():
            db.add(event)
    except IntegrityError:
        return None
    return event


async def process_event(db: AsyncSession, event: m.HcWebhookEvent) -> None:
    """Apply one stored event. A failure rolls back only this event and leaves it for the retry job."""
    event.attempts += 1
    try:
        async with db.begin_nested():
            await _apply(db, event.tenant_id, event.payload)
        event.status, event.error, event.processed_at = "done", None, utcnow()
    except Exception as exc:  # noqa: BLE001
        logger.exception("WhatsApp event %s failed", event.id)
        event.status, event.error = "failed", type(exc).__name__[:200]
    await db.flush()


async def retry_events(db: AsyncSession) -> int:
    """Failed or unfinished events, oldest first. Also drops processed raw events after 30 days."""
    rows = (
        await db.execute(
            select(m.HcWebhookEvent)
            .where(m.HcWebhookEvent.status != "done", m.HcWebhookEvent.attempts < MAX_ATTEMPTS)
            .order_by(m.HcWebhookEvent.received_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for event in rows:
        await process_event(db, event)
    old = (
        await db.execute(select(m.HcWebhookEvent).where(m.HcWebhookEvent.status == "done", m.HcWebhookEvent.received_at < utcnow() - timedelta(days=30)).limit(500))
    ).scalars().all()
    for event in old:
        await db.delete(event)
    return len(rows)


async def _apply(db: AsyncSession, tenant_id: str, payload: dict) -> None:
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            if change.get("field") == "message_template_status_update":
                from app.house_crm_templates import apply_status_update

                await apply_status_update(db, tenant_id, str(entry.get("id") or ""), change.get("value") or {})
                continue
            if change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            number = (
                await db.execute(
                    select(m.HcWhatsappNumber).where(
                        m.HcWhatsappNumber.tenant_id == tenant_id,
                        m.HcWhatsappNumber.phone_number_id == str((value.get("metadata") or {}).get("phone_number_id") or ""),
                    )
                )
            ).scalar_one_or_none()
            if number is None or number.status == "disconnected":
                continue
            names = {str(c.get("wa_id")): (c.get("profile") or {}).get("name") for c in value.get("contacts") or []}
            for message in value.get("messages") or []:
                await _incoming(db, number, message, names.get(str(message.get("from"))))
            for status in value.get("statuses") or []:
                await _status(db, tenant_id, status)
            # Noted last and at most once a minute: every message writing this one row would make them queue.
            now = utcnow()
            if number.last_webhook_at is None or now - number.last_webhook_at > timedelta(minutes=1):
                number.last_webhook_at = now


def _when(raw) -> datetime:
    try:
        stamp = datetime.fromtimestamp(int(raw), tz=timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        return utcnow()
    return min(stamp, utcnow())


def _content(message: dict) -> dict:
    kind = str(message.get("type") or "unsupported")
    part = message.get(kind) or {}
    out = {"kind": kind, "body": None, "media_id": None, "media_mime": None, "media_name": None}
    if kind == "text":
        out["body"] = part.get("body")
    elif kind in {"image", "video", "audio", "document", "sticker"}:
        out.update(
            kind="image" if kind == "sticker" else kind,
            body=part.get("caption"),
            media_id=part.get("id"),
            media_mime=str(part.get("mime_type") or "").split(";")[0].strip() or None,
            media_name=(part.get("filename") or None),
        )
    elif kind == "location":
        label = ", ".join(str(x) for x in (part.get("name"), part.get("address")) if x)
        out["body"] = f"{label + ' — ' if label else ''}https://maps.google.com/?q={float(part.get('latitude', 0))},{float(part.get('longitude', 0))}"
    elif kind == "interactive":
        reply = part.get("button_reply") or part.get("list_reply") or {}
        out["body"] = reply.get("title")
    elif kind == "button":
        out.update(kind="interactive", body=part.get("text"))
    elif kind == "reaction":
        out["body"] = part.get("emoji") or "(reaction removed)"
    else:
        out.update(kind="unsupported", body="A message type this inbox cannot show. Open it on the phone.")
    return out


def _preview(kind: str, body: str | None) -> str:
    text = (body or "").strip().replace("\n", " ")
    if kind in {"image", "video", "audio", "document"}:
        text = f"[{kind}] {text}".strip()
    return text[:200] or f"[{kind}]"


async def _contact_for(db: AsyncSession, tenant_id: str, wa_id: str, profile_name: str | None) -> m.HcContact:
    key = contacts.phone_key(wa_id) or re.sub(r"\D", "", wa_id)[:20]
    contact = await contacts.find_by_phone(db, tenant_id, key)
    if contact:
        return contact
    contact = m.HcContact(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name=(profile_name or f"+{key}")[:180],
        phone=f"+{key}",
        phone_key=key,
        source="whatsapp",
        category="prospect",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    await contacts.link_known_records(db, contact)
    db.add(contact)
    await db.flush()
    return contact


async def _incoming(db: AsyncSession, number: m.HcWhatsappNumber, message: dict, profile_name: str | None) -> None:
    wa_id, sender = str(message.get("id") or "")[:160], str(message.get("from") or "")
    if not wa_id or not sender:
        return
    if await db.scalar(select(m.HcMessage.id).where(m.HcMessage.wa_message_id == wa_id)):
        return
    tenant_id = number.tenant_id
    contact = await _contact_for(db, tenant_id, sender, profile_name)
    conversation = (
        await db.execute(
            select(m.HcConversation).where(m.HcConversation.number_id == number.id, m.HcConversation.contact_id == contact.id).with_for_update()
        )
    ).scalar_one_or_none()
    created = conversation is None
    if created:
        conversation = m.HcConversation(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            number_id=number.id,
            contact_id=contact.id,
            department="support" if contact.category == "erp_tenant" else "general",
            assignee_id=contact.support_owner_id or contact.sales_owner_id,
            # A contact somebody already looks after is theirs, not the AI receptionist's.
            ai_paused=bool(contact.support_owner_id or contact.sales_owner_id),
            ai_note="This customer has an owner" if contact.support_owner_id or contact.sales_owner_id else None,
            unread_count=0,
            created_at=utcnow(),
        )
        db.add(conversation)
        await db.flush()
    at = _when(message.get("timestamp"))
    # Meta's clock is in whole seconds. A message arriving live keeps its arrival order; a delayed one keeps its own time.
    if utcnow() - at < timedelta(minutes=1):
        at = utcnow()
    content = _content(message)
    db.add(
        m.HcMessage(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            direction="in",
            status="received",
            wa_message_id=wa_id,
            reply_to_wa_id=(message.get("context") or {}).get("id") or (message.get("reaction") or {}).get("message_id"),
            created_at=at,
            **content,
        )
    )
    was_resolved = conversation.status == "resolved"
    was_read = conversation.unread_count == 0
    conversation.status = "open"
    conversation.unread_count += 1
    if not conversation.last_message_at or at >= conversation.last_message_at:
        conversation.last_message_at = at
        conversation.last_preview = _preview(content["kind"], content["body"])
    conversation.last_inbound_at = max(filter(None, (conversation.last_inbound_at, at)))
    conversation.updated_at = utcnow()
    contact.last_contact_at = conversation.last_message_at
    word = (content["body"] or "").strip().lower() if content["kind"] == "text" else ""
    if word in STOP_WORDS:
        contact.opted_out_at, contact.marketing_consent = utcnow(), False
    elif word in START_WORDS:
        contact.opted_out_at, contact.marketing_consent, contact.consent_at = None, True, utcnow()
    await db.flush()
    # One notice when a thread starts needing attention, not one per message.
    if created or was_resolved or was_read:
        await _notify_new_message(db, conversation, contact)


async def _notify_new_message(db: AsyncSession, conversation: m.HcConversation, contact: m.HcContact) -> None:
    if conversation.assignee_id:
        people = [conversation.assignee_id]
    else:
        roles = [role for role, caps in CAPS.items() if "assign" in caps]
        people = (
            await db.execute(select(m.User.id).where(m.User.tenant_id == conversation.tenant_id, m.User.is_active.is_(True), m.User.role.in_(roles)).limit(20))
        ).scalars().all()
    for user_id in people:
        await notifications_svc.create_notification(
            db,
            tenant_id=conversation.tenant_id,
            user_id=user_id,
            title=f"WhatsApp message from {contact.name}"[:150],
            message=conversation.last_preview or "New message",
            entity_type="hc_conversation",
            entity_id=conversation.id,
            send_email=False,
        )


async def _status(db: AsyncSession, tenant_id: str, status: dict) -> None:
    row = (
        await db.execute(select(m.HcMessage).where(m.HcMessage.tenant_id == tenant_id, m.HcMessage.wa_message_id == str(status.get("id") or "")))
    ).scalar_one_or_none()
    if row is None or row.direction != "out":
        return
    state = str(status.get("status") or "")
    if state == "failed":
        # A later "failed" cannot take back a message the phone already received.
        if STATUS_RANK.get(row.status, 0) >= STATUS_RANK["delivered"]:
            return
        errors = status.get("errors") or [{}]
        row.error = str((errors[0].get("error_data") or {}).get("details") or errors[0].get("title") or "Delivery failed")[:500]
    elif state not in STATUS_RANK or STATUS_RANK[state] <= STATUS_RANK.get(row.status, -1):
        # Receipts arrive out of order; the state only moves forward.
        return
    row.status, row.status_at = state, _when(status.get("timestamp"))
    pricing = status.get("pricing") or {}
    if "billable" in pricing:
        row.billable = bool(pricing["billable"])
        row.pricing_category = str(pricing.get("category") or "")[:24] or row.pricing_category
    conversation = await db.get(m.HcConversation, row.conversation_id)
    if conversation:
        conversation.updated_at = utcnow()


def incoming_ids(payload: dict) -> list[str]:
    """WhatsApp ids of the customer messages in one webhook delivery."""
    try:
        return [
            str(message["id"])[:160]
            for entry in payload.get("entry") or []
            for change in entry.get("changes") or []
            for message in (change.get("value") or {}).get("messages") or []
        ]
    except (AttributeError, KeyError, TypeError):
        return []


# ------------------------------------------------------------------ reading


def visibility(claims: dict) -> list:
    """SQL conditions for the conversations this person may open."""
    if can(claims, "view_all"):
        return []
    queues = OPEN_QUEUES.get(claims.get("role") or "", ())
    mine = m.HcConversation.assignee_id == claims["sub"]
    if not queues:
        return [mine]
    return [or_(mine, (m.HcConversation.assignee_id.is_(None)) & (m.HcConversation.department.in_(queues)))]


async def require_conversation(db: AsyncSession, claims: dict, conversation_id: str, *, lock: bool = False) -> m.HcConversation:
    query = select(m.HcConversation).where(
        m.HcConversation.id == conversation_id, m.HcConversation.tenant_id == claims["tenant_id"], *visibility(claims)
    )
    if lock:
        query = query.with_for_update()
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return row


def window_open(conversation: m.HcConversation) -> bool:
    return bool(conversation.last_inbound_at and utcnow() - conversation.last_inbound_at < REPLY_WINDOW)


def serialize_conversation(row: m.HcConversation, contact: m.HcContact, names: dict[str, str]) -> dict:
    return {
        "id": row.id,
        "contact_id": contact.id,
        "name": contact.name,
        "business_name": contact.business_name,
        "phone": contact.phone,
        "category": contact.category,
        "status": row.status,
        "assignee_id": row.assignee_id,
        "assignee": names.get(row.assignee_id or ""),
        "department": row.department,
        "topic": row.topic,
        "priority": row.priority,
        "unread_count": row.unread_count,
        "last_preview": row.last_preview,
        "last_message_at": iso(row.last_message_at),
        "window_open": window_open(row),
        "is_new": row.first_reply_at is None,
        "ai_paused": row.ai_paused,
        "ai_note": row.ai_note,
    }


async def list_conversations(db: AsyncSession, claims: dict, *, view: str, q: str | None, limit: int, offset: int) -> dict:
    tenant_id = claims["tenant_id"]
    filters = [m.HcConversation.tenant_id == tenant_id, *visibility(claims)]
    extra = {
        "open": [m.HcConversation.status == "open"],
        "new": [m.HcConversation.first_reply_at.is_(None), m.HcConversation.status != "resolved"],
        "unassigned": [m.HcConversation.assignee_id.is_(None), m.HcConversation.status != "resolved"],
        "mine": [m.HcConversation.assignee_id == claims["sub"], m.HcConversation.status != "resolved"],
        "pending": [m.HcConversation.status == "pending"],
        "resolved": [m.HcConversation.status == "resolved"],
        "sales": [m.HcConversation.topic == "sales"],
        "support": [m.HcConversation.topic == "support"],
        "complaint": [m.HcConversation.topic == "complaint"],
        "erp_tenant": [m.HcContact.category == "erp_tenant"],
        "prospect": [m.HcContact.category == "prospect"],
    }.get(view, [])
    filters += extra
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        filters.append(or_(*(c.ilike(like, escape="\\") for c in (m.HcContact.name, m.HcContact.business_name, m.HcContact.phone))))
    base = select(m.HcConversation, m.HcContact).join(m.HcContact, m.HcContact.id == m.HcConversation.contact_id).where(*filters)
    total = await db.scalar(select(func.count()).select_from(base.subquery()))
    rows = (await db.execute(base.order_by(m.HcConversation.last_message_at.desc(), m.HcConversation.id).limit(limit).offset(offset))).all()
    names = await contacts.staff_names(db, tenant_id, [c.assignee_id for c, _ in rows])
    return {"total": int(total or 0), "items": [serialize_conversation(c, p, names) for c, p in rows]}


async def version(db: AsyncSession, claims: dict) -> dict:
    """Cheap thing for the screen to poll; it reloads only when this changes."""
    changed, unread, count = (
        await db.execute(
            select(func.max(m.HcConversation.updated_at), func.coalesce(func.sum(m.HcConversation.unread_count), 0), func.count()).where(
                m.HcConversation.tenant_id == claims["tenant_id"], *visibility(claims)
            )
        )
    ).one()
    return {"version": f"{changed.isoformat() if changed else '0'}:{count}:{unread}", "unread": int(unread)}


def serialize_message(row: m.HcMessage, names: dict[str, str]) -> dict:
    return {
        "id": row.id,
        "direction": row.direction,
        "kind": row.kind,
        "body": row.body,
        "status": row.status,
        "error": row.error,
        "has_media": bool(row.media_id or row.media_key),
        "media_mime": row.media_mime,
        "media_name": row.media_name,
        "wa_message_id": row.wa_message_id,
        "reply_to": row.reply_to_wa_id,
        "template_name": row.template_name,
        "sent_by": "AI receptionist" if row.by_ai else names.get(row.sent_by or ""),
        "created_at": iso(row.created_at),
    }


async def messages(db: AsyncSession, claims: dict, conversation: m.HcConversation, *, before: datetime | None, limit: int) -> list[dict]:
    filters = [m.HcMessage.conversation_id == conversation.id, m.HcMessage.tenant_id == claims["tenant_id"]]
    if before:
        filters.append(m.HcMessage.created_at < before)
    rows = (await db.execute(select(m.HcMessage).where(*filters).order_by(m.HcMessage.created_at.desc(), m.HcMessage.id).limit(limit))).scalars().all()
    names = await contacts.staff_names(db, claims["tenant_id"], [r.sent_by for r in rows])
    return [serialize_message(r, names) for r in reversed(rows)]


# ------------------------------------------------------------------ replying


async def _number_for(db: AsyncSession, conversation: m.HcConversation) -> tuple[m.HcWhatsappNumber, str]:
    number = await db.get(m.HcWhatsappNumber, conversation.number_id)
    if number is None or number.status == "disconnected" or not number.access_token_enc:
        raise HTTPException(status_code=409, detail={"code": "WHATSAPP_NOT_CONNECTED", "message": "This WhatsApp number is not connected"})
    try:
        return number, wa.decrypt_token(number.access_token_enc)
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=409, detail={"code": "WHATSAPP_NOT_CONNECTED", "message": str(exc)}) from exc


def _need_window(conversation: m.HcConversation) -> None:
    if not window_open(conversation):
        raise HTTPException(
            status_code=409,
            detail={"code": "WINDOW_CLOSED", "message": "More than 24 hours since the customer wrote. Send an approved template instead."},
        )


async def add_note(db: AsyncSession, claims: dict, conversation: m.HcConversation, body: str) -> m.HcMessage:
    row = m.HcMessage(
        tenant_id=claims["tenant_id"], conversation_id=conversation.id, direction="note", kind="note",
        body=body, status="note", sent_by=claims["sub"], created_at=utcnow(),
    )
    db.add(row)
    conversation.updated_at = utcnow()
    await db.flush()
    return row


async def approved_templates(number: m.HcWhatsappNumber, token: str) -> list[dict]:
    try:
        known = await wa.templates(number.waba_id, token)
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return [t for t in known if t.get("status") == "APPROVED"]


def header_format(template: dict) -> str | None:
    """TEXT, IMAGE, VIDEO or DOCUMENT, when the template has a header."""
    return next((str(c.get("format") or "TEXT").upper() for c in template.get("components") or [] if str(c.get("type", "")).upper() == "HEADER"), None)


def build_template(known: list[dict], contact: m.HcContact, name: str, language: str, params: list[str], *, header_kind: str | None = None) -> tuple[dict, str, str]:
    """Message content, the words the person will read, and the template's category.

    Only a template Meta has approved; marketing ones never go to someone who opted out.
    ``header_kind`` is image, video or document when a file goes with it.
    """
    template = next((t for t in known if t.get("name") == name and t.get("language") == language and t.get("status") == "APPROVED"), None)
    if template is None:
        raise HTTPException(status_code=422, detail="That template is not approved on this WhatsApp account")
    category = str(template.get("category", "")).upper()
    if category == "MARKETING" and (contact.opted_out_at or not contact.marketing_consent):
        raise HTTPException(status_code=409, detail={"code": "NO_MARKETING_CONSENT", "message": "This contact has not agreed to marketing messages"})
    wanted_file = header_format(template)
    wanted_file = wanted_file.lower() if wanted_file in {"IMAGE", "VIDEO", "DOCUMENT"} else None
    if wanted_file != header_kind:
        detail = f"This template needs a {wanted_file} attached" if wanted_file else "This template does not take a file"
        raise HTTPException(status_code=422, detail={"code": "TEMPLATE_FILE", "message": detail})
    text = next((c.get("text", "") for c in template.get("components") or [] if str(c.get("type", "")).upper() == "BODY"), "")
    wanted = len(set(re.findall(r"\{\{(\w+)\}\}", text)))
    if wanted != len(params):
        raise HTTPException(status_code=422, detail=f"This template needs {wanted} value(s)")
    for index, value in enumerate(params, start=1):
        text = text.replace("{{%d}}" % index, value)
    content = {"type": "template", "template": {"name": name, "language": {"code": language}}}
    if params:
        content["template"]["components"] = [{"type": "body", "parameters": [{"type": "text", "text": v} for v in params]}]
    return content, text or name, category


def add_header(content: dict, kind: str, media_id: str, filename: str) -> None:
    part = {"id": media_id, "filename": filename} if kind == "document" else {"id": media_id}
    header = {"type": "header", "parameters": [{"type": kind, kind: part}]}
    content["template"].setdefault("components", []).insert(0, header)


def check_media(data: bytes, mime: str) -> str:
    kind, limit_mb = OUTGOING_MEDIA.get(mime, (None, 0))
    if not kind:
        raise HTTPException(status_code=422, detail="WhatsApp does not accept that file type")
    if not data or len(data) > limit_mb * 1024 * 1024:
        raise HTTPException(status_code=422, detail=f"That file must be under {limit_mb} MB")
    return kind


async def thread_for(db: AsyncSession, tenant_id: str, contact: m.HcContact, number_id: str | None = None, *, status: str = "open", department: str = "general") -> m.HcConversation:
    """The conversation with a contact on a number, made if there is none yet."""
    if not number_id:
        latest = (
            await db.execute(
                select(m.HcConversation)
                .join(m.HcWhatsappNumber, m.HcWhatsappNumber.id == m.HcConversation.number_id)
                .where(m.HcConversation.tenant_id == tenant_id, m.HcConversation.contact_id == contact.id, m.HcWhatsappNumber.status != "disconnected")
                .order_by(m.HcConversation.last_message_at.desc().nulls_last())
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest is not None:
            return latest
        number_id = await db.scalar(
            select(m.HcWhatsappNumber.id)
            .where(m.HcWhatsappNumber.tenant_id == tenant_id, m.HcWhatsappNumber.status != "disconnected")
            .order_by(m.HcWhatsappNumber.is_primary.desc())
            .limit(1)
        )
    if not number_id:
        raise HTTPException(status_code=409, detail={"code": "WHATSAPP_NOT_CONNECTED", "message": "No WhatsApp number is connected"})
    if not contact.phone_key:
        raise HTTPException(status_code=422, detail="This contact has no phone number")
    row = (
        await db.execute(select(m.HcConversation).where(m.HcConversation.number_id == number_id, m.HcConversation.contact_id == contact.id))
    ).scalar_one_or_none()
    if row is None:
        row = m.HcConversation(
            id=str(uuid.uuid4()), tenant_id=tenant_id, number_id=number_id, contact_id=contact.id, status=status,
            department=department, unread_count=0, created_at=utcnow(), updated_at=utcnow(),
        )
        db.add(row)
        await db.flush()
    return row


async def deliver(
    db: AsyncSession,
    conversation: m.HcConversation,
    contact: m.HcContact,
    *,
    client_ref: str,
    sent_by: str | None,
    by_person: bool,
    text: str | None = None,
    template: tuple[str, str, list[str]] | None = None,
    media: tuple[bytes, str, str] | None = None,
    reply_to: str | None = None,
    known: list[dict] | None = None,
    uploaded: tuple[str, str, str] | None = None,
) -> tuple[m.HcMessage, int | None]:
    """Save the message as queued, commit, then hand it to Meta. ``client_ref`` makes a retry harmless.

    ``uploaded`` is (kind, media id, file name) for a template header already on Meta.
    Returns the message and Meta's error number when it refused.
    """
    tenant_id = conversation.tenant_id
    earlier = (
        await db.execute(select(m.HcMessage).where(m.HcMessage.tenant_id == tenant_id, m.HcMessage.client_ref == client_ref))
    ).scalar_one_or_none()
    if earlier is not None:
        if earlier.conversation_id != conversation.id:
            raise HTTPException(status_code=409, detail="That send reference was already used")
        return earlier, None
    number, token = await _number_for(db, conversation)
    row = m.HcMessage(
        id=str(uuid.uuid4()), tenant_id=tenant_id, conversation_id=conversation.id, direction="out", status="queued",
        client_ref=client_ref, sent_by=sent_by, reply_to_wa_id=reply_to, created_at=utcnow(),
    )
    content: dict = {}
    header_kind = None
    if media:
        data, mime, filename = media
        header_kind = check_media(data, mime)
        row.media_mime, row.media_name = mime, filename[:180]
    elif uploaded:
        header_kind = uploaded[0]
    if template:
        known = known if known is not None else await approved_templates(number, token)
        content, rendered, row.pricing_category = build_template(known, contact, *template, header_kind=header_kind)
        row.kind, row.body, row.template_name = "template", rendered, template[0]
    else:
        _need_window(conversation)
        if media:
            row.kind, row.body = header_kind, text
        elif text:
            row.kind, row.body = "text", text
            content = {"type": "text", "text": {"body": text, "preview_url": True}}
        else:
            raise HTTPException(status_code=422, detail="Write a message")
    # Nothing is written to storage for a message that was refused above.
    if media:
        row.media_key = _store_media(tenant_id, media[0], media[1], media[2])
    db.add(row)
    conversation.last_message_at = row.created_at
    conversation.last_preview = _preview(row.kind, row.body)
    if by_person:
        conversation.first_reply_at = conversation.first_reply_at or row.created_at
        conversation.assignee_id = conversation.assignee_id or sent_by
        conversation.ai_paused, conversation.ai_note = True, "A person replied"
        conversation.unread_count = 0
    conversation.updated_at = utcnow()
    contact.last_contact_at = row.created_at
    await db.commit()
    code = None
    try:
        if media:
            data, mime, filename = media
            media_id = await wa.upload_media(number.phone_number_id, token, data, mime, filename)
            row.media_id = media_id
            if template:
                add_header(content, header_kind, media_id, row.media_name)
            else:
                part: dict = {"id": media_id}
                if text and row.kind != "audio":
                    part["caption"] = text
                if row.kind == "document":
                    part["filename"] = row.media_name
                content = {"type": row.kind, row.kind: part}
        elif uploaded:
            add_header(content, *uploaded)
        row.wa_message_id = await wa.send_message(number.phone_number_id, token, contact.phone_key or "", content, reply_to=reply_to)
        row.status = "sent"
    except wa.WhatsAppError as exc:
        row.status, row.error, code = "failed", str(exc)[:500], exc.code
    row.status_at = utcnow()
    conversation.updated_at = utcnow()
    await db.commit()
    return row, code


async def send(
    db: AsyncSession,
    claims: dict,
    conversation_id: str,
    *,
    client_ref: str,
    text: str | None = None,
    template: tuple[str, str, list[str]] | None = None,
    media: tuple[bytes, str, str] | None = None,
    reply_to: str | None = None,
) -> m.HcMessage:
    """A reply written by a member of staff, in a conversation they may open."""
    conversation = await require_conversation(db, claims, conversation_id, lock=True)
    contact = await contacts.get(db, claims["tenant_id"], conversation.contact_id)
    row, _ = await deliver(
        db, conversation, contact, client_ref=client_ref, sent_by=claims["sub"], by_person=True,
        text=text, template=template, media=media, reply_to=reply_to,
    )
    return row


def _store_media(tenant_id: str, data: bytes, mime: str, filename: str | None) -> str:
    ext = MEDIA_EXT.get(mime, ".bin")
    key = f"{tenant_id}/whatsapp/{uuid.uuid4().hex}{ext}"
    storage._put_bytes(key, data, mime)
    return key


async def media_bytes(db: AsyncSession, claims: dict, message_id: str) -> tuple[bytes, str, str]:
    """Serve a message's file, keeping a copy the first time (Meta deletes media after 30 days)."""
    row = await db.get(m.HcMessage, message_id)
    if row is None or row.tenant_id != claims["tenant_id"]:
        raise HTTPException(status_code=404, detail="File not found")
    conversation = await require_conversation(db, claims, row.conversation_id)
    mime = row.media_mime or "application/octet-stream"
    name = row.media_name or f"whatsapp-{row.id[:8]}{MEDIA_EXT.get(mime, '')}"
    if row.media_key:
        return storage.read_object(row.media_key, tenant_id=row.tenant_id).data, mime, name
    if not row.media_id:
        raise HTTPException(status_code=404, detail="File not found")
    await _fetch_and_keep(db, conversation, row)
    return storage.read_object(row.media_key, tenant_id=row.tenant_id).data, row.media_mime or mime, name


async def _fetch_and_keep(db: AsyncSession, conversation: m.HcConversation, row: m.HcMessage) -> None:
    _, token = await _number_for(db, conversation)
    try:
        data, mime = await wa.download_media(row.media_id, token)
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    row.media_mime = row.media_mime or mime.split(";")[0].strip()
    row.media_key = _store_media(row.tenant_id, data, row.media_mime, row.media_name)
    await db.flush()


async def keep_pending_media(db: AsyncSession, limit: int = 25) -> int:
    """Job: copy incoming files into our storage before Meta drops them."""
    rows = (
        await db.execute(
            select(m.HcMessage)
            .where(m.HcMessage.direction == "in", m.HcMessage.media_id.is_not(None), m.HcMessage.media_key.is_(None), m.HcMessage.created_at > utcnow() - timedelta(days=29))
            .order_by(m.HcMessage.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    kept = 0
    for row in rows:
        conversation = await db.get(m.HcConversation, row.conversation_id)
        try:
            await _fetch_and_keep(db, conversation, row)
            kept += 1
        except HTTPException:
            continue
    return kept


async def update_conversation(db: AsyncSession, claims: dict, conversation_id: str, data: dict) -> m.HcConversation:
    conversation = await require_conversation(db, claims, conversation_id, lock=True)
    if "assignee_id" in data:
        target = data["assignee_id"] or None
        # Anyone in the inbox may pick a thread up or let their own go; handing it to a colleague needs "assign".
        own_move = target == claims["sub"] or (target is None and conversation.assignee_id == claims["sub"])
        if not own_move and not can(claims, "assign"):
            # A person handling a thread may still pass it on.
            if conversation.assignee_id != claims["sub"]:
                raise HTTPException(status_code=403, detail="Only a supervisor can assign other people's conversations")
        if target:
            user = await db.get(m.User, target)
            if user is None or user.tenant_id != claims["tenant_id"] or not user.is_active or "inbox" not in CAPS.get(user.role, ()):
                raise HTTPException(status_code=422, detail="Choose an active inbox user")
        if target != conversation.assignee_id:
            conversation.assignee_id = target
            if target:
                conversation.ai_paused, conversation.ai_note = True, "Assigned to a person"
            if target and target != claims["sub"]:
                contact = await contacts.get(db, claims["tenant_id"], conversation.contact_id)
                await notifications_svc.create_notification(
                    db, tenant_id=claims["tenant_id"], user_id=target, title="A conversation was assigned to you",
                    message=contact.name, entity_type="hc_conversation", entity_id=conversation.id, send_email=False,
                )
    if data.get("ai_paused") is not None:
        conversation.ai_paused = data["ai_paused"]
        conversation.ai_note = "Turned off by a person" if data["ai_paused"] else None
    for field in ("status", "department", "topic", "priority"):
        if data.get(field):
            setattr(conversation, field, data[field])
    conversation.updated_at = utcnow()
    await db.flush()
    await contacts.audit(db, claims, "conversation_updated", "hc_conversation", conversation.id, data)
    return conversation
