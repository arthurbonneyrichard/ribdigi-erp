"""Installer downloads for the software owner: the newest Windows installer of each product, one file each.

Uploading a new installer replaces the old one (only the latest is kept). Files live in MEDIA_DIR/platform-software
with a small JSON note beside each. MEDIA_DIR is not part of company backups, so keep your own copy of each installer.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import settings
from app.rbac import is_platform_owner_role
from app.security import require_platform_permission

router = APIRouter(prefix="/platform/software", tags=["platform"])

Product = Literal["lifetime", "desktop"]
PRODUCTS: dict[str, str] = {"lifetime": "Ribdigi ERP Lifetime (own computer)", "desktop": "Ribdigi ERP Desktop (cloud)"}
MAX_BYTES = 600 * 1024 * 1024
CHUNK = 1024 * 1024
VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,39}$")


def env(data=None, message: str = "Operation completed successfully"):
    return {"success": True, "data": data, "message": message}


def _dir() -> Path:
    d = Path(settings.MEDIA_DIR) / "platform-software"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _note(product: str) -> dict | None:
    f = _dir() / f"{product}.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if (_dir() / f"{product}.exe").exists() else None


def _row(product: str) -> dict:
    n = _note(product)
    return {
        "product": product,
        "label": PRODUCTS[product],
        "available": n is not None,
        "filename": (n or {}).get("filename"),
        "version": (n or {}).get("version"),
        "size_bytes": (n or {}).get("size_bytes"),
        "sha256": (n or {}).get("sha256"),
        "uploaded_at": (n or {}).get("uploaded_at"),
    }


def _owner_or_admin(claims: dict) -> dict:
    role = claims.get("role") or ""
    if not (is_platform_owner_role(role) or role == "platform_admin"):
        raise HTTPException(status_code=403, detail="Only the software owner or a platform admin can change installers")
    return claims


@router.get("")
async def list_software(claims: dict = Depends(require_platform_permission("platform", "read"))):
    return env([_row(p) for p in PRODUCTS])


@router.post("/{product}")
async def upload_software(
    product: Product,
    file: UploadFile = File(...),
    version: str = Form(""),
    claims: dict = Depends(require_platform_permission("platform", "write")),
):
    """Replaces the stored installer for this product. The old file is removed only after the new one is complete."""
    _owner_or_admin(claims)
    version = version.strip()
    if version and not VERSION.match(version):
        raise HTTPException(status_code=422, detail="Version: letters, digits and . + _ - only")
    name = re.sub(r"[^0-9A-Za-z._ -]", "_", os.path.basename(file.filename or f"{product}.exe"))[:120] or f"{product}.exe"
    if not name.lower().endswith(".exe"):
        raise HTTPException(status_code=422, detail="Upload the Windows installer (.exe).")
    d = _dir()
    part = d / f"{product}.exe.part"
    h = hashlib.sha256()
    size = 0
    first = b""
    try:
        with open(part, "wb") as out:
            while True:
                chunk = await file.read(CHUNK)
                if not chunk:
                    break
                if not first:
                    first = chunk[:2]
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(status_code=413, detail="The installer is larger than 600 MB.")
                h.update(chunk)
                out.write(chunk)
        if size < 1024 or first != b"MZ":
            raise HTTPException(status_code=422, detail="This does not look like a Windows program file.")
        os.replace(part, d / f"{product}.exe")
    finally:
        if part.exists():
            part.unlink()
    note = {
        "filename": name,
        "version": version or None,
        "size_bytes": size,
        "sha256": h.hexdigest(),
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "uploaded_by": claims.get("sub"),
    }
    (d / f"{product}.json").write_text(json.dumps(note), encoding="utf-8")
    return env(_row(product), "Installer saved. The previous one was replaced.")


@router.get("/{product}/download")
async def download_software(product: Product, claims: dict = Depends(require_platform_permission("platform", "read"))):
    n = _note(product)
    if not n:
        raise HTTPException(status_code=404, detail="No installer has been uploaded for this product yet.")
    return FileResponse(
        _dir() / f"{product}.exe",
        media_type="application/octet-stream",
        filename=n.get("filename") or f"{product}.exe",
        headers={"X-Checksum-SHA256": n.get("sha256") or ""},
    )


@router.delete("/{product}")
async def delete_software(product: Product, claims: dict = Depends(require_platform_permission("platform", "write"))):
    _owner_or_admin(claims)
    for suffix in (".exe", ".json"):
        (_dir() / f"{product}{suffix}").unlink(missing_ok=True)
    return env(_row(product), "Installer removed.")
