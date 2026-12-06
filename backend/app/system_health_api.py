"""System health for a company's administrator."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app import system_health
from app.db import get_db
from app.error_log_api import env, require_error_log_admin

router = APIRouter(prefix="/system-health", tags=["system health"])


@router.get("")
async def system_health_report(
    claims: dict = Depends(require_error_log_admin), db: AsyncSession = Depends(get_db)
):
    return env(await system_health.company_health(db, claims["tenant_id"]))
