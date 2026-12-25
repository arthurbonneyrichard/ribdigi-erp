"""Activation of the lifetime (own-machine) edition.

The owner makes an activation code in the console; the customer's app sends it here once, with the computer code. The server
marks the code used, ties it to that computer, and returns a licence signed with LICENCE_SIGNING_KEY. After that the app
needs no server. Only a hash of each code is stored. The licence layout and signed bytes must match
desktop/electron/licence/licence.ts (`canonical`).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth_guard
from app.config import settings
from app.db import get_db
from app.models import LicenceActivation
from app.tenants import VALID_INDUSTRIES
from app.security import require_platform_permission

router = APIRouter(prefix="/platform/licence-codes", tags=["platform"])
public_router = APIRouter(prefix="/public/licence", tags=["public"])

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
MACHINE = re.compile(r"^[0-9A-F]{4}(-[0-9A-F]{4}){4}$")
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I


def env(data=None, message: str = "Operation completed successfully"):
    return {"success": True, "data": data, "message": message}


def new_code() -> str:
    return "RIB-" + "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))


def normalize_code(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (raw or "").upper())


def hash_code(raw: str) -> str:
    return hashlib.sha256(("ribdigi-licence-code:" + normalize_code(raw)).encode()).hexdigest()


def canonical(body: dict) -> bytes:
    """Same bytes as `canonical` in licence.ts: fixed key order, no spaces, no ASCII escaping."""
    keys = ("v", "edition", "company", "slug", "adminEmail", "industry", "machine", "issuedAt", "id")
    return json.dumps({k: body[k] for k in keys}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_licence(body: dict) -> str:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    pem = (settings.LICENCE_SIGNING_KEY or "").replace("\\n", "\n").strip()
    if not pem:
        raise HTTPException(status_code=503, detail="Online activation is not set up on this server")
    try:
        key = load_pem_private_key(pem.encode(), password=None)
        signature = base64.b64encode(key.sign(canonical(body))).decode()
    except Exception:
        raise HTTPException(status_code=503, detail="Online activation is not set up on this server")
    return json.dumps({"licence": body, "signature": signature})


def licence_body(row: LicenceActivation) -> dict:
    return {
        "v": 1,
        "edition": "lifetime-local",
        "company": row.company,
        "slug": row.slug,
        "adminEmail": row.admin_email,
        "industry": row.industry,
        "machine": row.machine,
        "issuedAt": (row.activated_at or datetime.utcnow()).replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z"),
        "id": row.licence_id or row.id,
    }


class CodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str = Field(min_length=2, max_length=200)
    slug: str
    admin_email: str = Field(max_length=200)
    industry: str = "retail"

    @field_validator("company")
    @classmethod
    def _company(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("company name is too short")
        return v

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        v = v.strip().lower()
        if not SLUG.match(v):
            raise ValueError("company code: lower-case letters, digits and hyphens only")
        return v

    @field_validator("admin_email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL.match(v):
            raise ValueError("not a valid email address")
        return v

    @field_validator("industry")
    @classmethod
    def _industry(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in VALID_INDUSTRIES:
            raise ValueError("choose one of: " + ", ".join(sorted(VALID_INDUSTRIES)))
        return v


class Activate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=6, max_length=40)
    machine: str

    @field_validator("machine")
    @classmethod
    def _machine(cls, v: str) -> str:
        v = v.strip().upper()
        if not MACHINE.match(v):
            raise ValueError("not a computer code")
        return v


def serialize(row: LicenceActivation) -> dict:
    return {
        "id": row.id,
        "code_hint": row.code_hint,
        "company": row.company,
        "slug": row.slug,
        "admin_email": row.admin_email,
        "industry": row.industry,
        "status": row.status,
        "machine": row.machine,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "activated_at": row.activated_at.isoformat() if row.activated_at else None,
    }


@router.get("")
async def list_codes(
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "read")),
):
    rows = (await db.execute(select(LicenceActivation).order_by(LicenceActivation.created_at.desc()).limit(500))).scalars().all()
    return env({"signing_ready": bool((settings.LICENCE_SIGNING_KEY or "").strip()), "items": [serialize(r) for r in rows]})


@router.post("")
async def create_code(
    body: CodeCreate,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "write")),
):
    code = new_code()
    row = LicenceActivation(
        code_hash=hash_code(code),
        code_hint=normalize_code(code)[-4:],
        company=body.company,
        slug=body.slug,
        admin_email=body.admin_email,
        industry=body.industry,
        created_by=claims.get("sub"),
    )
    db.add(row)
    await db.commit()
    # The code is returned only here. It cannot be read again.
    return env({**serialize(row), "code": code}, "Activation code created. Copy it now: it is not shown again.")


@router.post("/{code_id}/cancel")
async def cancel_code(
    code_id: str,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "write")),
):
    row = await db.get(LicenceActivation, code_id)
    if not row:
        raise HTTPException(status_code=404, detail="Code not found")
    if row.status == "activated":
        raise HTTPException(status_code=409, detail="This code is already in use on a computer. A licence cannot be taken back.")
    row.status = "cancelled"
    await db.commit()
    return env(serialize(row))


@router.post("/{code_id}/reset-machine")
async def reset_machine(
    code_id: str,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(require_platform_permission("platform", "write")),
):
    """The customer's computer was lost or replaced: let the same code be activated once more, on a new computer.
    The old computer's licence file keeps working offline (it cannot be recalled), so only do this when the old one is gone."""
    row = await db.get(LicenceActivation, code_id)
    if not row:
        raise HTTPException(status_code=404, detail="Code not found")
    if row.status != "activated":
        raise HTTPException(status_code=409, detail="This code has not been activated, so there is nothing to move.")
    row.status = "issued"
    row.machine = None
    await db.commit()
    return env(serialize(row), "The code can now be activated on a new computer.")


@public_router.post("/activate", dependencies=[Depends(auth_guard.ip_limit("otp_verify"))])
async def activate(body: Activate, db: AsyncSession = Depends(get_db)):
    """Used once by the customer's app. A code works on one computer; the same computer may ask again (reinstall)."""
    row = (await db.execute(select(LicenceActivation).where(LicenceActivation.code_hash == hash_code(body.code)).with_for_update())).scalar_one_or_none()
    if not row or row.status == "cancelled":
        raise HTTPException(status_code=404, detail="This activation code is not valid.")
    if row.status == "activated" and row.machine != body.machine:
        raise HTTPException(status_code=409, detail="This code was already used on another computer. Contact Ribdigi House.")
    if row.status == "issued":
        row.status = "activated"
        row.machine = body.machine
        row.licence_id = row.licence_id or secrets.token_hex(16)
        row.activated_at = datetime.utcnow()
    text = sign_licence(licence_body(row))  # raises 503 before anything is saved when signing is not set up
    await db.commit()
    return env({"licence": text}, "Activated")
