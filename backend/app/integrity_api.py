"""Books health check and record tracing. Read-only, scoped to the caller's company."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app import integrity as svc
from app.db import get_db
from app.schemas import UuidIdValue
from app.security import require_permission

router = APIRouter(prefix="/integrity", tags=["integrity"])
Read = Depends(require_permission("accounting", "read"))


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


@router.get("/check")
async def check(
    include_audit_chain: Annotated[bool, Query()] = True,
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    return _env(await svc.run_checks(db, claims["tenant_id"], include_audit_chain=include_audit_chain))


@router.get("/trace")
async def trace(
    source_type: Annotated[str, Query(min_length=2, max_length=40, pattern="^[a-z_]+$")],
    source_id: Annotated[UuidIdValue, Query()],
    claims=Read,
    db: AsyncSession = Depends(get_db),
):
    return _env(await svc.trace(db, claims["tenant_id"], source_type, source_id))
