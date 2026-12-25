"""Ribdigi House CRM routes. Every route but the Meta webhook requires a Ribdigi House CRM role."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import BackgroundTasks, APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import field_accounts, field_leads
from app import house_crm_contacts as contacts
from app import house_crm_inbox as inbox
from app import house_receptionist as receptionist
from app import house_crm_tickets as tickets
from app import house_whatsapp as wa
from app import support_tickets as support
from app import models as m
from app.config import settings
from app.db import get_db
from app.field_schemas import AdminProspectCreate, MarketerStatusValue, TaskCreate
from app.house_crm_access import CAPS, can, require_crm
from app.rbac import HOUSE_CRM_ROLES, ROLE_LABELS, permissions_for_role
from app.schemas import UserFullNameValue, UserPasswordValue, UuidIdValue
from app.security import hash_password, validate_password_strength

router = APIRouter(prefix="/platform/crm", tags=["house-crm"])
webhook_router = APIRouter(prefix="/public/whatsapp", tags=["house-crm"])


def env(data=None, message: str = "OK"):
    return {"success": True, "data": data, "message": message}


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
Long = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=8000)]
MetaId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{5,32}$")]
PriorityValue = Literal["low", "normal", "high", "urgent"]
Department = Literal["general", "sales", "support", "technical"]


async def _commit(db: AsyncSession, data=None):
    await db.commit()
    return env(data)


async def _commit_ticket(db: AsyncSession, data=None):
    """Ticket changes may queue the desk's own emails; send them once saved."""
    await db.commit()
    support.enqueue_support_delivery()
    return env(data)


# ------------------------------------------------------------------ me and overview


@router.get("/me")
async def me(claims: dict = Depends(require_crm())):
    return env({"id": claims["sub"], "role": claims["role"], "label": ROLE_LABELS.get(claims["role"], "Software owner"), "capabilities": sorted(CAPS[claims["role"]])})


@router.get("/overview")
async def overview(claims: dict = Depends(require_crm()), db: AsyncSession = Depends(get_db)):
    """Counts from the records this person may see."""
    tenant_id = claims["tenant_id"]
    out: dict = {}
    if can(claims, "inbox"):
        mine = [m.HcConversation.tenant_id == tenant_id, *inbox.visibility(claims)]
        rows = (
            await db.execute(
                select(m.HcConversation.status, func.count(), func.coalesce(func.sum(m.HcConversation.unread_count), 0)).where(*mine).group_by(m.HcConversation.status)
            )
        ).all()
        out["conversations"] = {
            "open": sum(c for s, c, _ in rows if s == "open"),
            "pending": sum(c for s, c, _ in rows if s == "pending"),
            "unread_messages": sum(int(u) for _, _, u in rows),
            "unassigned": await db.scalar(
                select(func.count()).select_from(m.HcConversation).where(*mine, m.HcConversation.assignee_id.is_(None), m.HcConversation.status != "resolved")
            ),
        }
    if can(claims, "tickets"):
        counts = {}
        for view in ("open", "mine", "unassigned", "overdue"):
            counts[view] = (await tickets.search(db, claims, view=view, q=None, priority=None, contact_id=None, limit=1, offset=0))["total"]
        counts["urgent"] = (await tickets.search(db, claims, view="open", q=None, priority="urgent", contact_id=None, limit=1, offset=0))["total"]
        out["tickets"] = counts
    if can(claims, "leads"):
        own = None if can(claims, "view_all") else claims["sub"]
        leads = await field_leads.list_prospects(db, tenant_id, marketer_id=own, limit=1)
        out["leads"] = leads["by_status"]
    if can(claims, "contacts"):
        out["contacts"] = await db.scalar(
            select(func.count()).select_from(m.HcContact).where(m.HcContact.tenant_id == tenant_id, m.HcContact.status == "active")
        )
    return env(out)


@router.get("/staff")
async def staff(claims: dict = Depends(require_crm()), db: AsyncSession = Depends(get_db)):
    """People work can be assigned to."""
    rows = (
        await db.execute(
            select(m.User).where(m.User.tenant_id == claims["tenant_id"], m.User.is_active.is_(True), m.User.role.in_(sorted(CAPS))).order_by(m.User.full_name)
        )
    ).scalars()
    return env([{"id": u.id, "full_name": u.full_name, "role": u.role, "capabilities": sorted(CAPS[u.role])} for u in rows])


# ------------------------------------------------------------------ team accounts


class MemberCreate(Body):
    full_name: UserFullNameValue
    email: EmailStr
    username: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[a-z0-9][a-z0-9._-]{2,39}$")]
    password: UserPasswordValue
    role: Literal["crm_manager", "crm_supervisor", "crm_sales", "crm_support", "crm_engineer", "crm_marketing"]


class MemberUpdate(Body):
    role: Literal["crm_manager", "crm_supervisor", "crm_sales", "crm_support", "crm_engineer", "crm_marketing"] | None = None
    is_active: bool | None = None
    password: UserPasswordValue | None = None


def _member(user: m.User) -> dict:
    return {"id": user.id, "full_name": user.full_name, "email": user.email, "username": user.username, "role": user.role, "role_label": ROLE_LABELS[user.role], "is_active": user.is_active}


@router.get("/team")
async def team(claims: dict = Depends(require_crm("team")), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(m.User).where(m.User.tenant_id == claims["tenant_id"], m.User.role.in_(sorted(HOUSE_CRM_ROLES))).order_by(m.User.full_name))
    ).scalars()
    return env([_member(u) for u in rows])


@router.post("/team")
async def team_add(payload: MemberCreate, claims: dict = Depends(require_crm("team")), db: AsyncSession = Depends(get_db)):
    email = str(payload.email).strip().lower()
    validate_password_strength(payload.password)
    await field_accounts._taken(db, tenant_id=claims["tenant_id"], email=email, username=payload.username)
    user = m.User(
        tenant_id=claims["tenant_id"],
        email=email,
        username=payload.username,
        full_name=payload.full_name,
        password_hash=await asyncio.to_thread(hash_password, payload.password),
        role=payload.role,
        permissions=permissions_for_role(payload.role),
        # The software owner creates the account and hands over the details in person.
        email_verified=True,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    await contacts.audit(db, claims, "staff_created", "user", user.id, {"role": user.role})
    return await _commit(db, _member(user))


@router.patch("/team/{user_id}")
async def team_change(user_id: UuidIdValue, payload: MemberUpdate, claims: dict = Depends(require_crm("team")), db: AsyncSession = Depends(get_db)):
    user = await db.get(m.User, user_id)
    if user is None or user.tenant_id != claims["tenant_id"] or user.role not in HOUSE_CRM_ROLES:
        raise HTTPException(status_code=404, detail="Team member not found")
    if payload.role:
        user.role, user.permissions = payload.role, permissions_for_role(payload.role)
    if payload.password:
        validate_password_strength(payload.password)
        user.password_hash = await asyncio.to_thread(hash_password, payload.password)
    if payload.is_active is not None:
        user.is_active = payload.is_active
    # A new role, a new password or switching off all end the current sessions.
    await field_accounts._end_sessions(db, user.id)
    if payload.is_active is False:
        await db.execute(
            update(m.HcConversation)
            .where(m.HcConversation.assignee_id == user.id, m.HcConversation.status != "resolved")
            .values(assignee_id=None, updated_at=contacts.utcnow())
        )
        await db.execute(
            update(m.SupportTicket).where(m.SupportTicket.assignee_user_id == user.id, m.SupportTicket.status.not_in(tickets.DONE)).values(assignee_user_id=None)
        )
    await contacts.audit(db, claims, "staff_updated", "user", user.id, {"role": payload.role, "is_active": payload.is_active, "password_reset": bool(payload.password)})
    return await _commit(db, _member(user))


# ------------------------------------------------------------------ WhatsApp numbers


class NumberConnect(Body):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
    waba_id: MetaId
    phone_number_id: MetaId
    access_token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=600, pattern=r"^[A-Za-z0-9_\-|.]+$")]
    make_primary: bool = False


def _number(row: m.HcWhatsappNumber) -> dict:
    return {
        "id": row.id,
        "label": row.label,
        "waba_id": row.waba_id,
        "phone_number_id": row.phone_number_id,
        "display_phone": row.display_phone,
        "verified_name": row.verified_name,
        "quality_rating": row.quality_rating,
        "token_hint": row.token_hint,
        "token_saved": bool(row.access_token_enc),
        "is_primary": row.is_primary,
        "status": row.status,
        "last_error": row.last_error,
        "last_checked_at": contacts.iso(row.last_checked_at),
        "last_webhook_at": contacts.iso(row.last_webhook_at),
    }


async def _require_number(db: AsyncSession, claims: dict, number_id: str) -> m.HcWhatsappNumber:
    row = await db.get(m.HcWhatsappNumber, number_id)
    if row is None or row.tenant_id != claims["tenant_id"]:
        raise HTTPException(status_code=404, detail="Number not found")
    return row


async def _make_primary(db: AsyncSession, row: m.HcWhatsappNumber) -> None:
    await db.execute(update(m.HcWhatsappNumber).where(m.HcWhatsappNumber.tenant_id == row.tenant_id).values(is_primary=False))
    row.is_primary = True


@router.get("/whatsapp")
async def whatsapp_status(request: Request, claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(m.HcWhatsappNumber).where(m.HcWhatsappNumber.tenant_id == claims["tenant_id"]).order_by(m.HcWhatsappNumber.created_at))
    ).scalars()
    failed = await db.scalar(select(func.count()).select_from(m.HcWebhookEvent).where(m.HcWebhookEvent.status == "failed"))
    return env(
        {
            "numbers": [_number(r) for r in rows],
            "webhook_path": "/api/v1/public/whatsapp/webhook",
            "app_secret_set": bool(settings.WHATSAPP_APP_SECRET.strip()),
            "verify_token_set": bool(settings.WHATSAPP_VERIFY_TOKEN.strip()),
            "failed_events": int(failed or 0),
        }
    )


@router.post("/whatsapp/numbers")
async def whatsapp_connect(payload: NumberConnect, claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    """Connect, or reconnect with a new token. Nothing is saved unless Meta accepts the token."""
    try:
        details = await wa.number_details(payload.phone_number_id, payload.access_token)
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=422, detail=f"Meta did not accept these details: {exc}") from exc
    row = (await db.execute(select(m.HcWhatsappNumber).where(m.HcWhatsappNumber.phone_number_id == payload.phone_number_id))).scalar_one_or_none()
    if row is None:
        row = m.HcWhatsappNumber(tenant_id=claims["tenant_id"], phone_number_id=payload.phone_number_id, created_by=claims["sub"])
        db.add(row)
    row.label, row.waba_id = payload.label, payload.waba_id
    row.display_phone = details.get("display_phone_number")
    row.verified_name = details.get("verified_name")
    row.quality_rating = details.get("quality_rating")
    row.access_token_enc = wa.encrypt_token(payload.access_token)
    row.token_hint = "…" + payload.access_token[-4:]
    row.status, row.last_error, row.last_checked_at = "connected", None, contacts.utcnow()
    try:
        await wa.subscribe_app(payload.waba_id, payload.access_token)
    except wa.WhatsAppError as exc:
        row.last_error = f"Connected, but Meta would not subscribe the app to incoming messages: {exc}"[:500]
    await db.flush()
    has_primary = await db.scalar(select(m.HcWhatsappNumber.id).where(m.HcWhatsappNumber.tenant_id == claims["tenant_id"], m.HcWhatsappNumber.is_primary.is_(True)))
    if payload.make_primary or not has_primary:
        await _make_primary(db, row)
    await contacts.audit(db, claims, "whatsapp_connected", "hc_whatsapp_number", row.id, {"phone_number_id": row.phone_number_id})
    return await _commit(db, _number(row))


@router.post("/whatsapp/numbers/{number_id}/check")
async def whatsapp_check(number_id: UuidIdValue, claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    row = await _require_number(db, claims, number_id)
    if not row.access_token_enc:
        raise HTTPException(status_code=409, detail="This number is disconnected. Connect it again.")
    try:
        details = await wa.number_details(row.phone_number_id, wa.decrypt_token(row.access_token_enc))
        row.status, row.last_error = "connected", None
        row.quality_rating = details.get("quality_rating")
    except wa.WhatsAppError as exc:
        row.status, row.last_error = "error", str(exc)[:500]
    row.last_checked_at = contacts.utcnow()
    return await _commit(db, _number(row))


@router.post("/whatsapp/numbers/{number_id}/primary")
async def whatsapp_primary(number_id: UuidIdValue, claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    row = await _require_number(db, claims, number_id)
    await _make_primary(db, row)
    return await _commit(db, _number(row))


@router.post("/whatsapp/numbers/{number_id}/disconnect")
async def whatsapp_disconnect(number_id: UuidIdValue, claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    row = await _require_number(db, claims, number_id)
    row.access_token_enc, row.token_hint, row.status, row.is_primary = None, None, "disconnected", False
    await contacts.audit(db, claims, "whatsapp_disconnected", "hc_whatsapp_number", row.id)
    return await _commit(db, _number(row))


# ------------------------------------------------------------------ AI receptionist


@router.get("/receptionist")
async def receptionist_get(claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    row = await receptionist.config(db, claims["tenant_id"])
    return env({**receptionist.serialize_config(row), "usage": await receptionist.usage(db, claims["tenant_id"])})


@router.put("/receptionist")
async def receptionist_save(payload: ReceptionistBody, claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    row = await receptionist.save_config(db, claims, payload.model_dump())
    return await _commit(db, receptionist.serialize_config(row))


@router.post("/receptionist/try")
async def receptionist_try(payload: TryBody, claims: dict = Depends(require_crm("settings")), db: AsyncSession = Depends(get_db)):
    return env(await receptionist.try_out(db, payload.knowledge, [line.model_dump() for line in payload.messages]))


# ------------------------------------------------------------------ Meta webhook (no sign-in; signed)


@webhook_router.get("/webhook")
async def webhook_verify(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge", max_length=200),
):
    expected = settings.WHATSAPP_VERIFY_TOKEN.strip()
    if not expected or mode != "subscribe" or token != expected:
        raise HTTPException(status_code=403, detail="Verification failed")
    return Response(content=challenge, media_type="text/plain")


@webhook_router.post("/webhook")
async def webhook_receive(request: Request, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    if int(request.headers.get("content-length") or 0) > 1_000_000:
        raise HTTPException(status_code=413, detail="Too large")
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise HTTPException(status_code=413, detail="Too large")
    if not wa.signature_ok(raw, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=401, detail="Bad signature")
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Not JSON") from exc
    house = await inbox.house_tenant(db)
    if house is None or not isinstance(payload, dict):
        return env({"accepted": False})
    event = await inbox.store_event(db, house.id, raw, payload)
    if event is None:
        return env({"accepted": True, "duplicate": True})
    # Database work only (no calls out), so it fits in Meta's reply time. Failures are retried by a job.
    await inbox.process_event(db, event)
    await db.commit()
    waiting = await receptionist.conversations_to_answer(db, house.id, inbox.incoming_ids(payload))
    await db.commit()  # the reply runs after this; hold no connection meanwhile
    if waiting:
        background.add_task(receptionist.answer_soon, waiting)
    return env({"accepted": True})


# ------------------------------------------------------------------ inbox


class ConversationUpdate(Body):
    status: Literal["open", "pending", "resolved"] | None = None
    assignee_id: UuidIdValue | None = None
    department: Department | None = None
    topic: Literal["general", "sales", "support", "complaint"] | None = None
    priority: PriorityValue | None = None
    ai_paused: bool | None = None


class ReceptionistBody(Body):
    enabled: bool
    knowledge: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20000)]
    max_per_chat: int = Field(default=10, ge=1, le=50)
    max_per_day: int = Field(default=200, ge=1, le=5000)


class TryLine(Body):
    who: Literal["customer", "us"]
    text: Message


class TryBody(Body):
    knowledge: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20000)]
    messages: list[TryLine] = Field(min_length=1, max_length=20)


class SendBody(Body):
    client_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    text: Message | None = None
    template_name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,120}$")] | None = None
    template_language: Annotated[str, StringConstraints(pattern=r"^[A-Za-z_]{2,10}$")] | None = None
    template_params: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]] = Field(default_factory=list, max_length=15)
    reply_to: Annotated[str, StringConstraints(max_length=160)] | None = None


class NoteBody(Body):
    body: Message


class QuickReplyBody(Body):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
    body: Message


@router.get("/inbox/version")
async def inbox_version(claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    return env(await inbox.version(db, claims))


@router.get("/conversations")
async def conversations(
    view: Literal["all", "open", "new", "unassigned", "mine", "pending", "resolved", "sales", "support", "complaint", "erp_tenant", "prospect"] = "all",
    q: str | None = Query(None, max_length=80),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    claims: dict = Depends(require_crm("inbox")),
    db: AsyncSession = Depends(get_db),
):
    return env(await inbox.list_conversations(db, claims, view=view, q=q, limit=limit, offset=offset))


@router.get("/conversations/{conversation_id}")
async def conversation(
    conversation_id: UuidIdValue,
    before: datetime | None = None,
    claims: dict = Depends(require_crm("inbox")),
    db: AsyncSession = Depends(get_db),
):
    row = await inbox.require_conversation(db, claims, conversation_id)
    if before is not None and before.tzinfo is not None:
        before = before.astimezone(timezone.utc).replace(tzinfo=None)
    contact = await contacts.get(db, claims["tenant_id"], row.contact_id)
    names = await contacts.staff_names(db, claims["tenant_id"], [row.assignee_id, contact.sales_owner_id, contact.support_owner_id])
    thread = await inbox.messages(db, claims, row, before=before, limit=60)
    related = []
    if can(claims, "tickets"):
        related = (await tickets.search(db, claims, view="all", q=None, priority=None, contact_id=contact.id, limit=10, offset=0))["items"]
    return env(
        {
            "conversation": inbox.serialize_conversation(row, contact, names),
            "contact": contacts.serialize(contact, names),
            "messages": thread,
            "has_more": len(thread) == 60,
            "tickets": related,
        }
    )


@router.post("/conversations/{conversation_id}/read")
async def conversation_read(conversation_id: UuidIdValue, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    row = await inbox.require_conversation(db, claims, conversation_id)
    if row.unread_count:
        row.unread_count, row.updated_at = 0, contacts.utcnow()
    return await _commit(db)


@router.patch("/conversations/{conversation_id}")
async def conversation_change(
    conversation_id: UuidIdValue, payload: ConversationUpdate, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)
):
    await inbox.update_conversation(db, claims, conversation_id, payload.model_dump(exclude_unset=True))
    return await _commit(db)


@router.post("/conversations/{conversation_id}/messages")
async def conversation_send(conversation_id: UuidIdValue, payload: SendBody, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    template = None
    if payload.template_name:
        template = (payload.template_name, payload.template_language or "en", payload.template_params)
    row = await inbox.send(db, claims, conversation_id, client_ref=payload.client_ref, text=payload.text, template=template, reply_to=payload.reply_to)
    return env(inbox.serialize_message(row, {}))


@router.post("/conversations/{conversation_id}/files")
async def conversation_file(
    conversation_id: UuidIdValue,
    client_ref: Annotated[str, Form(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
    upload: UploadFile = File(...),
    caption: Annotated[str | None, Form(max_length=1000)] = None,
    claims: dict = Depends(require_crm("inbox")),
    db: AsyncSession = Depends(get_db),
):
    data = await upload.read(wa.MAX_MEDIA_BYTES + 1)
    mime = (upload.content_type or "").split(";")[0].strip().lower()
    row = await inbox.send(
        db, claims, conversation_id, client_ref=client_ref, text=(caption or "").strip() or None,
        media=(data, mime, upload.filename or "file"),
    )
    return env(inbox.serialize_message(row, {}))


@router.post("/conversations/{conversation_id}/notes")
async def conversation_note(conversation_id: UuidIdValue, payload: NoteBody, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    row = await inbox.require_conversation(db, claims, conversation_id)
    await inbox.add_note(db, claims, row, payload.body)
    return await _commit(db)


@router.get("/conversations/{conversation_id}/templates")
async def conversation_templates(conversation_id: UuidIdValue, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    """Approved templates, read live from Meta so a withdrawn one never shows."""
    row = await inbox.require_conversation(db, claims, conversation_id)
    number, token = await inbox._number_for(db, row)
    try:
        known = await wa.templates(number.waba_id, token)
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    out = []
    for t in known:
        if t.get("status") != "APPROVED":
            continue
        body = next((c.get("text", "") for c in t.get("components") or [] if str(c.get("type", "")).upper() == "BODY"), "")
        out.append({"name": t.get("name"), "language": t.get("language"), "category": t.get("category"), "body": body})
    return env(out)


@router.get("/messages/{message_id}/media")
async def message_media(message_id: UuidIdValue, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    data, mime, name = await inbox.media_bytes(db, claims, message_id)
    await db.commit()
    inline = mime in {"image/jpeg", "image/png", "image/webp", "video/mp4", "audio/ogg", "audio/mpeg", "audio/mp4"}
    return Response(
        content=data,
        # Anything else is a plain download, so a file from a stranger never runs in the page.
        media_type=mime if inline else "application/octet-stream",
        headers={"Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(name)}", "Cache-Control": "private, no-store"},
    )


@router.get("/quick-replies")
async def quick_replies(claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(m.HcQuickReply).where(m.HcQuickReply.tenant_id == claims["tenant_id"]).order_by(m.HcQuickReply.title))).scalars()
    return env([{"id": r.id, "title": r.title, "body": r.body} for r in rows])


@router.post("/quick-replies")
async def quick_reply_add(payload: QuickReplyBody, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    row = m.HcQuickReply(tenant_id=claims["tenant_id"], title=payload.title, body=payload.body, created_by=claims["sub"])
    db.add(row)
    await db.flush()
    return await _commit(db, {"id": row.id, "title": row.title, "body": row.body})


@router.delete("/quick-replies/{reply_id}")
async def quick_reply_remove(reply_id: UuidIdValue, claims: dict = Depends(require_crm("inbox")), db: AsyncSession = Depends(get_db)):
    row = await db.get(m.HcQuickReply, reply_id)
    if row is None or row.tenant_id != claims["tenant_id"] or (row.created_by != claims["sub"] and not can(claims, "assign")):
        raise HTTPException(status_code=404, detail="Quick reply not found")
    await db.delete(row)
    return await _commit(db)


# ------------------------------------------------------------------ contacts


class ContactBody(Body):
    name: Short | None = None
    business_name: Short | None = None
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None
    alt_phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None
    email: EmailStr | None = None
    address: Line | None = None
    location: Short | None = None
    industry: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    category: Literal["prospect", "house_customer", "erp_tenant"] | None = None
    source: Literal["whatsapp", "website", "phone", "instagram", "tiktok", "facebook", "field", "referral", "visit", "email", "other"] | None = None
    linked_tenant_id: UuidIdValue | None = None
    linked_party_id: UuidIdValue | None = None
    sales_owner_id: UuidIdValue | None = None
    support_owner_id: UuidIdValue | None = None
    marketing_consent: bool | None = None
    notes: Annotated[str, StringConstraints(max_length=4000)] | None = None
    tags: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]] | None = Field(None, max_length=12)


class MergeBody(Body):
    into_id: UuidIdValue


@router.get("/contacts")
async def contact_list(
    q: str | None = Query(None, max_length=80),
    category: Literal["prospect", "house_customer", "erp_tenant"] | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    claims: dict = Depends(require_crm("contacts")),
    db: AsyncSession = Depends(get_db),
):
    return env(await contacts.search(db, claims["tenant_id"], q=q, category=category, limit=limit, offset=offset))


@router.post("/contacts")
async def contact_add(payload: ContactBody, claims: dict = Depends(require_crm("contacts")), db: AsyncSession = Depends(get_db)):
    row = await contacts.save(db, claims, payload.model_dump(exclude_unset=True))
    return await _commit(db, contacts.serialize(row))


@router.get("/contacts/{contact_id}")
async def contact_get(contact_id: UuidIdValue, claims: dict = Depends(require_crm("contacts")), db: AsyncSession = Depends(get_db)):
    row = await contacts.get(db, claims["tenant_id"], contact_id)
    names = await contacts.staff_names(db, claims["tenant_id"], [row.sales_owner_id, row.support_owner_id])
    threads = []
    if can(claims, "inbox"):
        rows = (
            await db.execute(
                select(m.HcConversation).where(m.HcConversation.contact_id == row.id, m.HcConversation.tenant_id == claims["tenant_id"], *inbox.visibility(claims))
            )
        ).scalars()
        threads = [inbox.serialize_conversation(c, row, {}) for c in rows]
    related = []
    if can(claims, "tickets"):
        related = (await tickets.search(db, claims, view="all", q=None, priority=None, contact_id=row.id, limit=20, offset=0))["items"]
    return env({**contacts.serialize(row, names), "conversations": threads, "tickets": related})


@router.patch("/contacts/{contact_id}")
async def contact_change(contact_id: UuidIdValue, payload: ContactBody, claims: dict = Depends(require_crm("contacts")), db: AsyncSession = Depends(get_db)):
    row = await contacts.get(db, claims["tenant_id"], contact_id)
    if row.status == "merged":
        raise HTTPException(status_code=409, detail="This contact was merged into another")
    await contacts.save(db, claims, payload.model_dump(exclude_unset=True), row)
    return await _commit(db, contacts.serialize(row))


@router.post("/contacts/{contact_id}/merge")
async def contact_merge(contact_id: UuidIdValue, payload: MergeBody, claims: dict = Depends(require_crm("assign")), db: AsyncSession = Depends(get_db)):
    row = await contacts.merge(db, claims, contact_id, payload.into_id)
    return await _commit(db, contacts.serialize(row))


# ------------------------------------------------------------------ tickets


class TicketBody(Body):
    contact_id: UuidIdValue
    conversation_id: UuidIdValue | None = None
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    description: Long
    category: Annotated[str, StringConstraints(max_length=40)]
    priority: PriorityValue = "normal"
    source: Literal["whatsapp", "phone", "email", "website", "staff"] = "staff"


class TicketChange(Body):
    status: Literal["new", "in_progress", "waiting_for_tenant", "resolved", "closed"] | None = None
    priority: PriorityValue | None = None
    category: Annotated[str, StringConstraints(max_length=40)] | None = None
    assignee_user_id: UuidIdValue | None = None
    satisfaction_rating: int | None = Field(None, ge=1, le=5)


class TicketText(Body):
    body: Long


@router.get("/tickets/categories")
async def ticket_categories(claims: dict = Depends(require_crm("tickets"))):
    return env(tickets.categories())


@router.get("/tickets")
async def ticket_list(
    view: Literal["all", "open", "mine", "unassigned", "overdue", "done"] = "open",
    q: str | None = Query(None, max_length=80),
    priority: PriorityValue | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    claims: dict = Depends(require_crm("tickets")),
    db: AsyncSession = Depends(get_db),
):
    return env(await tickets.search(db, claims, view=view, q=q, priority=priority, contact_id=None, limit=limit, offset=offset))


@router.post("/tickets")
async def ticket_add(payload: TicketBody, claims: dict = Depends(require_crm("tickets")), db: AsyncSession = Depends(get_db)):
    row = await tickets.create(db, claims, payload.model_dump())
    return await _commit(db, {"id": row.id, "reference": row.reference})


@router.get("/tickets/{ticket_id}")
async def ticket_get(ticket_id: UuidIdValue, claims: dict = Depends(require_crm("tickets")), db: AsyncSession = Depends(get_db)):
    return env(await tickets.detail(db, claims, await tickets.require(db, claims, ticket_id)))


@router.patch("/tickets/{ticket_id}")
async def ticket_change(ticket_id: UuidIdValue, payload: TicketChange, claims: dict = Depends(require_crm("tickets")), db: AsyncSession = Depends(get_db)):
    row = await tickets.require(db, claims, ticket_id)
    await tickets.change(db, claims, row, payload.model_dump(exclude_unset=True))
    return await _commit_ticket(db)


@router.post("/tickets/{ticket_id}/replies")
async def ticket_reply(ticket_id: UuidIdValue, payload: TicketText, claims: dict = Depends(require_crm("tickets")), db: AsyncSession = Depends(get_db)):
    await tickets.reply(db, claims, await tickets.require(db, claims, ticket_id), payload.body)
    return await _commit_ticket(db)


@router.post("/tickets/{ticket_id}/notes")
async def ticket_note(ticket_id: UuidIdValue, payload: TicketText, claims: dict = Depends(require_crm("tickets")), db: AsyncSession = Depends(get_db)):
    await tickets.note(db, claims, await tickets.require(db, claims, ticket_id), payload.body)
    return await _commit(db)


@router.post("/tickets/{ticket_id}/escalate")
async def ticket_escalate(ticket_id: UuidIdValue, payload: TicketText, claims: dict = Depends(require_crm("tickets")), db: AsyncSession = Depends(get_db)):
    await tickets.escalate(db, claims, await tickets.require(db, claims, ticket_id), payload.body)
    return await _commit(db)


# ------------------------------------------------------------------ leads (the field marketing leads)


class LeadStatus(Body):
    status: MarketerStatusValue
    note: Annotated[str, StringConstraints(max_length=4000)] | None = None


class LeadAssign(Body):
    assigned_to: UuidIdValue | None = None


class TaskOutcome(Body):
    done: bool = True
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=4000)]


def _own_leads(claims: dict) -> str | None:
    """None sees every lead; otherwise only the ones assigned to this person."""
    return None if can(claims, "view_all") else claims["sub"]


@router.get("/leads")
async def lead_list(
    q: str | None = Query(None, max_length=80),
    status: str | None = Query(None, max_length=30),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    claims: dict = Depends(require_crm("leads")),
    db: AsyncSession = Depends(get_db),
):
    return env(await field_leads.list_prospects(db, claims["tenant_id"], marketer_id=_own_leads(claims), status=status, q=q, limit=limit, offset=offset))


@router.post("/leads")
async def lead_add(payload: AdminProspectCreate, claims: dict = Depends(require_crm("leads")), db: AsyncSession = Depends(get_db)):
    if payload.assigned_to:
        raise HTTPException(status_code=422, detail="Create the lead first, then assign it")
    row = await field_leads.register(db, claims["tenant_id"], payload, actor_id=claims["sub"], marketer_id=None)
    if not can(claims, "view_all"):
        row.assigned_to = claims["sub"]
    return await _commit(db, await field_leads.serialize_one(db, row))


@router.post("/contacts/{contact_id}/lead")
async def contact_to_lead(contact_id: UuidIdValue, claims: dict = Depends(require_crm("leads")), db: AsyncSession = Depends(get_db)):
    contact = await contacts.get(db, claims["tenant_id"], contact_id)
    row = await contacts.make_lead(db, claims, contact)
    return await _commit(db, await field_leads.serialize_one(db, row))


@router.post("/leads/{lead_id}/status")
async def lead_status(lead_id: UuidIdValue, payload: LeadStatus, claims: dict = Depends(require_crm("leads")), db: AsyncSession = Depends(get_db)):
    row = await field_leads.get_prospect(db, claims["tenant_id"], lead_id, marketer_id=_own_leads(claims))
    await field_leads.change_status(db, row, payload.status, note=payload.note, actor_id=claims["sub"], marketer_id=None)
    return await _commit(db)


@router.post("/leads/{lead_id}/assign")
async def lead_assign(lead_id: UuidIdValue, payload: LeadAssign, claims: dict = Depends(require_crm("assign")), db: AsyncSession = Depends(get_db)):
    row = await field_leads.get_prospect(db, claims["tenant_id"], lead_id)
    if payload.assigned_to:
        user = await db.get(m.User, payload.assigned_to)
        if user is None or user.tenant_id != claims["tenant_id"] or not user.is_active or not ("leads" in CAPS.get(user.role, ()) or user.role == "field_marketer"):
            raise HTTPException(status_code=422, detail="Choose a salesperson or field marketer")
    field_leads.add_event(db, row, claims["sub"], "assignment", body="Assigned in the CRM")
    row.assigned_to, row.updated_at = payload.assigned_to, contacts.utcnow()
    await db.execute(
        update(m.MktTask)
        .where(m.MktTask.prospect_id == row.id, m.MktTask.status == "open")
        .values(assigned_to=payload.assigned_to or claims["sub"], reminded_at=None, overdue_notified_at=None)
    )
    await contacts.audit(db, claims, "lead_assigned", "mkt_prospect", row.id, {"to": payload.assigned_to})
    return await _commit(db)


@router.get("/follow-ups")
async def follow_ups(claims: dict = Depends(require_crm("leads")), db: AsyncSession = Depends(get_db)):
    return env(await field_leads.list_tasks(db, claims["tenant_id"], marketer_id=_own_leads(claims), status="open", kind=None))


@router.post("/follow-ups")
async def follow_up_add(payload: TaskCreate, claims: dict = Depends(require_crm("leads")), db: AsyncSession = Depends(get_db)):
    row = await field_leads.get_prospect(db, claims["tenant_id"], payload.prospect_id, marketer_id=_own_leads(claims))
    if not row.assigned_to:
        row.assigned_to = claims["sub"]
    await field_leads.create_task(db, row, payload, actor_id=claims["sub"], marketer_id=None)
    return await _commit(db)


@router.post("/follow-ups/{task_id}/close")
async def follow_up_close(task_id: UuidIdValue, payload: TaskOutcome, claims: dict = Depends(require_crm("leads")), db: AsyncSession = Depends(get_db)):
    task, row = await field_leads.get_task(db, claims["tenant_id"], task_id, marketer_id=_own_leads(claims))
    await field_leads.close_task(db, task, row, done=payload.done, note=payload.note, actor_id=claims["sub"])
    return await _commit(db)
