"""Moves a lifetime (own-machine) company onto the server.

The desktop app seals the company's logical export with a password (same RIBBAK1 container as its backups, see
desktop/electron/backup/archive.ts). A company administrator uploads it here, into a NEW company, and it is applied with
the same restore code the server's own backups use. Sign-in accounts are not in that export (they never are), so the
administrator of the server company keeps their own login and the lifetime accounts are recreated in Users.
"""
from __future__ import annotations

import gzip
import json
import struct
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import backup as backup_svc
from app import audit as audit_svc
from app import models as m
from app.db import get_db
from app.security import require_roles

MAGIC = b"RIBBAK1\n"
MAX_BYTES = 200 * 1024 * 1024
EXPORT_NAME = "export.json"


def open_container(blob: bytes, password: str) -> dict[str, bytes]:
    """Reads the container made by archive.ts `pack`. Wrong password and damage look the same, on purpose."""
    if len(blob) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="This file is too large to import.")
    if len(blob) < len(MAGIC) + 16 + 12 + 16 or not blob.startswith(MAGIC):
        raise HTTPException(status_code=400, detail="This is not a Ribdigi export file.")
    salt = blob[len(MAGIC) : len(MAGIC) + 16]
    iv = blob[len(MAGIC) + 16 : len(MAGIC) + 28]
    sealed = blob[len(MAGIC) + 28 :]  # ciphertext followed by the 16-byte tag, which AESGCM expects joined
    key = Scrypt(salt=salt, length=32, n=1 << 15, r=8, p=1).derive(password.encode("utf-8"))
    try:
        plain = gzip.decompress(AESGCM(key).decrypt(iv, sealed, None))
    except (InvalidTag, OSError, EOFError):
        raise HTTPException(status_code=400, detail="Wrong password, or the file is damaged.")
    try:
        (hlen,) = struct.unpack(">I", plain[:4])
        header = json.loads(plain[4 : 4 + hlen])
        at = 4 + hlen
        out: dict[str, bytes] = {}
        for f in header["files"]:
            size = int(f["size"])
            name = str(f["name"])
            if size < 0 or at + size > len(plain) or name.startswith("/") or ".." in name.split("/"):
                raise ValueError(name)
            out[name] = plain[at : at + size]
            at += size
        out["__meta__"] = json.dumps(header.get("meta") or {}).encode()
        return out
    except (ValueError, KeyError, struct.error, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="The file is damaged.")


async def company_is_empty(db: AsyncSession, tenant_id: str) -> bool:
    """Only a company with no business records yet can take an import, so two sets of books are never mixed."""
    for model in (m.Product, m.SalesInvoice, m.PurchaseOrder, m.Transaction, m.JournalEntry, m.Expense):
        count = (await db.execute(select(func.count()).select_from(model).where(model.tenant_id == tenant_id))).scalar_one()
        if count:
            return False
    return True


async def import_export(db: AsyncSession, tenant_id: str, blob: bytes, password: str, *, apply: bool) -> dict[str, Any]:
    files = open_container(blob, password)
    meta = json.loads(files.pop("__meta__").decode())
    if meta.get("kind") != "lifetime-export":
        raise HTTPException(status_code=400, detail="This file is a backup, not an export for the server. Use Move my data to the Ribdigi server in the app.")
    raw = files.get(EXPORT_NAME)
    if raw is None:
        raise HTTPException(status_code=400, detail="The export is incomplete.")
    payload = json.loads(raw.decode("utf-8"))
    if payload.get("format") != backup_svc.FORMAT_NAME:
        raise HTTPException(status_code=400, detail="This export was made by an incompatible version.")
    if not await company_is_empty(db, tenant_id):
        raise HTTPException(status_code=409, detail="This company already has records. Import into a new company with no products, sales or journals.")
    payload["tenant_id"] = tenant_id  # the records now belong to this company
    if not apply:
        report = await backup_svc.validate_restore_payload(payload, tenant_id)
        report.update(dry_run=True, applied=False, source_company=meta.get("company"))
        return report
    report = await backup_svc.apply_restore(db, tenant_id, payload)
    report["source_company"] = meta.get("company")
    return report


router = APIRouter(prefix="/backup", tags=["backup"])


@router.post("/import-lifetime")
async def import_lifetime(
    file: UploadFile = File(...),
    password: str = Form(..., min_length=1, max_length=200),
    apply: bool = Form(False),
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Check (apply=false, the default) or apply a lifetime export to the signed-in company, which must be empty."""
    blob = await file.read(MAX_BYTES + 1)
    tenant_id = claims["tenant_id"]
    async with db.begin_nested():
        report = await import_export(db, tenant_id, blob, password, apply=apply)
    if apply:
        await audit_svc.record_event(
            db,
            tenant_id=tenant_id,
            user_id=claims.get("sub"),
            module="backup",
            action="lifetime_import",
            entity="company",
            entity_id=tenant_id,
            details={"source_company": report.get("source_company"), "counts": report.get("record_counts") or report.get("restored")},
        )
    await db.commit()
    return {"success": True, "data": report, "message": "Imported" if apply else "Checked. Nothing was changed yet."}
