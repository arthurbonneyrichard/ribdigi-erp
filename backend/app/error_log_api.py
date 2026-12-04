"""HTTP API for the company error log.

Any signed-in person's device may add what it saw. Only the company's administrators may read
the log or mark a problem resolved, and only for their own company.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import error_log
from app import models as m
from app.db import get_db
from app.schemas import UuidIdValue
from app.security import current_claims

router = APIRouter(prefix="/error-reports", tags=["error log"])

ADMIN_ROLES = frozenset({"company_admin", "super_admin", "platform_owner", "platform_admin"})

Severity = Literal["critical", "error", "warning"]
Category = Literal[
    "network", "printer", "sync", "page", "authentication", "access", "database", "pos", "server", "validation"
]
ReferenceText = Annotated[str, Field(min_length=4, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")]


def env(data=None, message: str = "Operation completed successfully"):
    return {"success": True, "data": data, "message": message}


class DeviceReport(BaseModel):
    """Who and which company come from the sign-in, never from this body."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["request", "network", "timeout", "page", "printer", "sync"]
    severity: Severity
    title: str = Field(min_length=1, max_length=120)
    message: str = Field(default="", max_length=600)
    method: Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"] | None = None
    path: str = Field(default="", max_length=600)
    status_code: int | None = Field(default=None, ge=100, le=599)
    error_code: str | None = Field(default=None, max_length=80)
    reference: ReferenceText | None = None
    device_id: str | None = Field(default=None, max_length=64)


class DeviceReports(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reports: list[DeviceReport] = Field(min_length=1, max_length=20)


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, min_length=1, max_length=500)


def require_error_log_admin(claims: dict = Depends(current_claims)) -> dict:
    if claims.get("role") not in ADMIN_ROLES:
        raise HTTPException(status_code=403, detail="Only the company administrator can open the error log.")
    return claims


@router.post("")
async def add_reports(
    payload: DeviceReports,
    claims: dict = Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    accepted = 0
    for report in payload.reports:
        row = await error_log.record(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims.get("sub"),
            source="device",
            kind=report.kind,
            severity=report.severity,
            title=report.title,
            message=report.message,
            method=report.method or "",
            path=report.path,
            status_code=report.status_code,
            error_code=report.error_code,
            reference=report.reference,
            device_id=report.device_id,
        )
        accepted += 1 if row is not None else 0
    await db.commit()
    return env({"accepted": accepted}, "Noted")


@router.get("")
async def list_reports(
    state: Literal["open", "resolved", "all"] = Query(default="open"),
    severity: Severity | None = Query(default=None),
    category: Category | None = Query(default=None),
    reference: ReferenceText | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    claims: dict = Depends(require_error_log_admin),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await error_log.list_reports(
            db, claims["tenant_id"], state=state, severity=severity, category=category,
            reference=reference, limit=limit,
        )
    )


@router.get("/stats")
async def report_stats(claims: dict = Depends(require_error_log_admin), db: AsyncSession = Depends(get_db)):
    return env(await error_log.stats(db, claims["tenant_id"]))


async def _own(db: AsyncSession, tenant_id: str, report_id: str) -> m.ErrorReport:
    row = await db.get(m.ErrorReport, report_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Error report not found")
    return row


@router.post("/{report_id}/resolve")
async def resolve_report(
    report_id: UuidIdValue,
    payload: Resolution,
    claims: dict = Depends(require_error_log_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await _own(db, claims["tenant_id"], report_id)
    if row.resolved_at is None:
        row.resolved_at = datetime.utcnow()
        row.resolved_by = claims.get("sub")
        row.resolution_note = (payload.note or "").strip() or None
        await db.commit()
    return env({"id": row.id}, "Marked resolved")


@router.post("/{report_id}/reopen")
async def reopen_report(
    report_id: UuidIdValue,
    claims: dict = Depends(require_error_log_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await _own(db, claims["tenant_id"], report_id)
    row.resolved_at = None
    row.resolved_by = None
    row.resolution_note = None
    await db.commit()
    return env({"id": row.id}, "Reopened")
