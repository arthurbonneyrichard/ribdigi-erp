"""Routes for customer and supplier import. Each kind follows the permission of a single add."""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import party_import as svc
from app.db import get_db
from app.schemas import UuidIdValue
from app.security import require_permission

router = APIRouter()


class UndoBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[str, Field(min_length=3, max_length=500)]


def _env(data, message: str = "OK") -> dict:
    return {"success": True, "data": data, "message": message}


def _options(mapping: str | None, country_code: str | None) -> tuple[dict | None, str | None]:
    chosen = None
    if mapping:
        try:
            chosen = json.loads(mapping)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="mapping must be JSON") from exc
        if not isinstance(chosen, dict) or not all(
            k in svc.FIELDS and isinstance(v, str) for k, v in chosen.items()
        ):
            raise HTTPException(status_code=422, detail="mapping must name known fields and column headings")
    code = (country_code or "").strip()
    if code and not re.fullmatch(r"\+[1-9]\d{0,3}", code):
        raise HTTPException(status_code=422, detail="The country code looks like +233")
    return chosen, code or None


def _register(kind: str, module: str) -> None:
    base = f"/imports/{kind}s"
    read = Depends(require_permission(module, "read"))
    write = Depends(require_permission(module, "write"))

    @router.get(f"{base}/template", name=f"{kind}_import_template")
    async def template(fmt: Annotated[Literal["csv", "xlsx"], Query(alias="format")] = "csv", claims=read):
        media = "text/csv; charset=utf-8" if fmt == "csv" else (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return Response(
            content=svc.template(kind, fmt), media_type=media,
            headers={"Content-Disposition": f"attachment; filename={kind}s-import-template.{fmt}"},
        )

    @router.post(base, name=f"{kind}_import")
    async def upload(
        file: UploadFile = File(...),
        dry_run: bool = True,
        include_duplicates: bool = False,
        mapping: Annotated[str | None, Form(max_length=2000)] = None,
        country_code: Annotated[str | None, Form(max_length=6)] = None,
        claims=write,
        db: AsyncSession = Depends(get_db),
    ):
        chosen, code = _options(mapping, country_code)
        raw = await file.read(svc.MAX_BYTES + 1)
        if dry_run:
            headers, rows = svc.read_table(file.filename or "", raw)
            report = await svc.check(db, tenant_id=claims["tenant_id"], kind=kind, headers=headers,
                                     rows=rows, chosen=chosen, country_code=code)
            return _env(svc.public_report(report), "Checked. Nothing was saved.")
        batch = await svc.commit(db, claims, kind=kind, filename=file.filename or "", raw=raw,
                                 chosen=chosen, country_code=code, include_duplicates=include_duplicates)
        await db.commit()
        return _env(batch, f"Imported {batch['created_count']}")

    @router.get(f"{base}/batches", name=f"{kind}_import_batches")
    async def batches(claims=read, db: AsyncSession = Depends(get_db)):
        return _env({"items": await svc.list_batches(db, claims["tenant_id"], kind)})

    @router.post(f"{base}/batches/{{batch_id}}/undo", name=f"{kind}_import_undo")
    async def undo(batch_id: UuidIdValue, payload: UndoBody, claims=write, db: AsyncSession = Depends(get_db)):
        batch = await svc.undo(db, claims, kind=kind, batch_id=batch_id, reason=payload.reason)
        await db.commit()
        return _env(batch, "Import undone")


_register("customer", "sales")
_register("supplier", "purchasing")
