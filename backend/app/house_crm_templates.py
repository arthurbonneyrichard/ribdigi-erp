"""WhatsApp message templates: drafted here, reviewed by Meta, kept in step with what Meta says.

Templates written here have a text header, a body and a footer. One with a picture or a file in its
header is made in WhatsApp Manager; "Sync" brings it in and campaigns can then use it.
"""

from __future__ import annotations

import re
import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_contacts as contacts
from app import house_whatsapp as wa
from app import models as m
from app.house_crm_contacts import iso, utcnow

EDITABLE = {"DRAFT", "REJECTED"}
NAME = re.compile(r"^[a-z0-9_]{1,120}$")
VARIABLE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


def variables(text: str) -> int:
    """How many numbered values the text takes. They must be 1, 2, 3 with no gaps."""
    found = VARIABLE.findall(text or "")
    if not all(item.isdigit() for item in found):
        raise HTTPException(status_code=422, detail="Write values as {{1}}, {{2}} and so on")
    numbers = sorted({int(item) for item in found})
    if numbers != list(range(1, len(numbers) + 1)):
        raise HTTPException(status_code=422, detail="Number the values from {{1}} with none missing")
    return len(numbers)


def serialize(row: m.HcTemplate) -> dict:
    return {
        "id": row.id, "waba_id": row.waba_id, "name": row.name, "language": row.language, "category": row.category,
        "header_format": row.header_format, "header_text": row.header_text, "body": row.body, "footer": row.footer,
        "examples": row.examples or [], "status": row.status, "reason": row.reason, "updated_at": iso(row.updated_at),
        "editable": row.status in EDITABLE,
    }


async def _number(db: AsyncSession, tenant_id: str, number_id: str) -> tuple[m.HcWhatsappNumber, str]:
    number = await db.get(m.HcWhatsappNumber, number_id)
    if number is None or number.tenant_id != tenant_id or number.status == "disconnected" or not number.access_token_enc:
        raise HTTPException(status_code=409, detail={"code": "WHATSAPP_NOT_CONNECTED", "message": "That WhatsApp number is not connected"})
    try:
        return number, wa.decrypt_token(number.access_token_enc)
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=409, detail={"code": "WHATSAPP_NOT_CONNECTED", "message": str(exc)}) from exc


async def search(db: AsyncSession, tenant_id: str) -> list[dict]:
    rows = (await db.execute(select(m.HcTemplate).where(m.HcTemplate.tenant_id == tenant_id).order_by(m.HcTemplate.name, m.HcTemplate.language))).scalars()
    return [serialize(r) for r in rows]


async def _get(db: AsyncSession, tenant_id: str, template_id: str) -> m.HcTemplate:
    row = await db.get(m.HcTemplate, template_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Template not found")
    return row


def _check(data: dict) -> None:
    if not NAME.match(data["name"]):
        raise HTTPException(status_code=422, detail="A template name uses small letters, numbers and underscores")
    if data.get("header_text") and VARIABLE.search(data["header_text"]):
        raise HTTPException(status_code=422, detail="The header cannot hold a value")
    if data.get("footer") and VARIABLE.search(data["footer"]):
        raise HTTPException(status_code=422, detail="The footer cannot hold a value")
    wanted = variables(data["body"])
    examples = [e.strip() for e in data.get("examples") or []]
    if len(examples) != wanted or not all(examples):
        raise HTTPException(status_code=422, detail=f"Give an example for each of the {wanted} value(s); Meta needs them to review")


async def save(db: AsyncSession, claims: dict, data: dict, template_id: str | None = None) -> dict:
    tenant_id = claims["tenant_id"]
    _check(data)
    number, _token = await _number(db, tenant_id, data["number_id"])
    row = await _get(db, tenant_id, template_id) if template_id else None
    if row is not None and row.status not in EDITABLE:
        raise HTTPException(status_code=409, detail="Meta has this template. Make a new one with another name.")
    clash = await db.scalar(
        select(m.HcTemplate.id).where(
            m.HcTemplate.tenant_id == tenant_id, m.HcTemplate.waba_id == number.waba_id, m.HcTemplate.name == data["name"], m.HcTemplate.language == data["language"]
        )
    )
    if clash and (row is None or clash != row.id):
        raise HTTPException(status_code=409, detail="A template with that name and language already exists")
    if row is None:
        row = m.HcTemplate(id=str(uuid.uuid4()), tenant_id=tenant_id, created_by=claims["sub"], created_at=utcnow(), status="DRAFT")
        db.add(row)
    row.waba_id, row.name, row.language, row.category = number.waba_id, data["name"], data["language"], data["category"]
    row.header_text = data.get("header_text") or None
    row.header_format = "TEXT" if row.header_text else None
    row.body, row.footer = data["body"], data.get("footer") or None
    row.examples = [e.strip() for e in data.get("examples") or []]
    row.updated_at = utcnow()
    await db.flush()
    await contacts.audit(db, claims, "template_saved", "hc_template", row.id, {"name": row.name})
    return serialize(row)


async def remove(db: AsyncSession, claims: dict, template_id: str) -> None:
    row = await _get(db, claims["tenant_id"], template_id)
    if row.status not in EDITABLE:
        raise HTTPException(status_code=409, detail="Delete a submitted template in WhatsApp Manager, then sync")
    await contacts.audit(db, claims, "template_deleted", "hc_template", row.id, {"name": row.name})
    await db.delete(row)


def _payload(row: m.HcTemplate) -> dict:
    parts: list[dict] = []
    if row.header_text:
        parts.append({"type": "HEADER", "format": "TEXT", "text": row.header_text})
    body: dict = {"type": "BODY", "text": row.body}
    if row.examples:
        body["example"] = {"body_text": [row.examples]}
    parts.append(body)
    if row.footer:
        parts.append({"type": "FOOTER", "text": row.footer})
    return {"name": row.name, "language": row.language, "category": row.category, "components": parts}


async def submit(db: AsyncSession, claims: dict, template_id: str, number_id: str) -> dict:
    row = await _get(db, claims["tenant_id"], template_id)
    if row.status not in EDITABLE:
        raise HTTPException(status_code=409, detail="This template has already been submitted")
    number, token = await _number(db, claims["tenant_id"], number_id)
    if number.waba_id != row.waba_id:
        raise HTTPException(status_code=422, detail="Use a number on the account this template was written for")
    try:
        answer = await wa.create_template(row.waba_id, token, _payload(row))
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    row.meta_id = str(answer.get("id") or "")[:40] or None
    # Meta's word, not ours: it is only approved when Meta says so.
    row.status = str(answer.get("status") or "PENDING").upper()[:20]
    row.reason, row.updated_at = None, utcnow()
    await contacts.audit(db, claims, "template_submitted", "hc_template", row.id, {"name": row.name})
    return serialize(row)


async def sync(db: AsyncSession, claims: dict, number_id: str) -> dict:
    """Bring in every template on the account with Meta's current status."""
    tenant_id = claims["tenant_id"]
    number, token = await _number(db, tenant_id, number_id)
    try:
        known = await wa.templates(number.waba_id, token)
    except wa.WhatsAppError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    rows = {
        (r.name, r.language): r
        for r in (await db.execute(select(m.HcTemplate).where(m.HcTemplate.tenant_id == tenant_id, m.HcTemplate.waba_id == number.waba_id))).scalars()
    }
    for item in known:
        key = (str(item.get("name") or "")[:120], str(item.get("language") or "")[:12])
        row = rows.get(key)
        if row is None:
            row = m.HcTemplate(id=str(uuid.uuid4()), tenant_id=tenant_id, waba_id=number.waba_id, name=key[0], language=key[1], body="", created_by=claims["sub"], created_at=utcnow())
            db.add(row)
        row.status = str(item.get("status") or "PENDING").upper()[:20]
        row.category = str(item.get("category") or "UTILITY").upper()[:16]
        row.meta_id = str(item.get("id") or row.meta_id or "")[:40] or None
        parts = {str(c.get("type", "")).upper(): c for c in item.get("components") or []}
        header = parts.get("HEADER") or {}
        row.header_format = str(header.get("format") or "TEXT").upper()[:12] if header else None
        row.header_text = (str(header.get("text") or "")[:60] or None) if header else None
        row.body = str((parts.get("BODY") or {}).get("text") or "")
        row.footer = str((parts.get("FOOTER") or {}).get("text") or "")[:60] or None
        row.updated_at = utcnow()
    await db.flush()
    return {"synced": len(known), "items": await search(db, tenant_id)}


async def apply_status_update(db: AsyncSession, tenant_id: str, waba_id: str, value: dict) -> None:
    """The ``message_template_status_update`` webhook."""
    name = str(value.get("message_template_name") or "")
    language = str(value.get("message_template_language") or "")
    event = str(value.get("event") or "").upper()[:20]
    if not name or not event:
        return
    where = [m.HcTemplate.tenant_id == tenant_id, m.HcTemplate.waba_id == waba_id, m.HcTemplate.name == name]
    if language:
        where.append(m.HcTemplate.language == language)
    for row in (await db.execute(select(m.HcTemplate).where(*where))).scalars():
        row.status, row.updated_at = event, utcnow()
        reason = str(value.get("reason") or "")
        row.reason = reason[:300] if reason and reason.upper() != "NONE" else None
