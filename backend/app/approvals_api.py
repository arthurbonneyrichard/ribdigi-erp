"""Approval queue routes.

Till refunds are asked for and given under ``/pos/`` so the unlocked cashier is the author. Every
other route here, including deciding, is outside the paths a passcode session can reach.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import approvals as svc
from app import models as m
from app.db import get_db
from app.idempotency import idempotent
from app.schemas import JournalCreate, PosTillReturnCreate, StockAdjust, StockOut, UuidIdValue
from app.security import current_claims, require_permission

router = APIRouter(tags=["approvals"])
Note = Annotated[str, Field(min_length=3, max_length=500)]


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


def _till(action: str):
    from app.api import require_pos_permission

    return require_pos_permission(action)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StockAdjustAsk(_Body):
    product_id: UuidIdValue
    change: StockAdjust
    note: Note


class StockOutAsk(_Body):
    change: StockOut
    note: Note


class JournalAsk(_Body):
    entry: JournalCreate
    note: Note


class TillRefundAsk(_Body):
    refund: PosTillReturnCreate
    note: Note


class Decision(_Body):
    action: Literal["approve", "reject"]
    note: Note


def _person(claims: dict) -> dict:
    """Decisions need a person, in a company that can still write."""
    if claims.get("auth_method") == "api_key":
        raise HTTPException(status_code=403, detail="An API key cannot decide approvals")
    if claims.get("read_only"):
        raise HTTPException(
            status_code=403, detail={"code": "TENANT_READ_ONLY", "message": "The account is read-only."}
        )
    return claims


@router.post("/approvals/requests/stock-adjust")
@idempotent("/approvals/requests/stock-adjust")
async def ask_stock_adjust(
    payload: StockAdjustAsk,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = await svc.request_stock_adjust(db, claims, payload.product_id, payload.change, payload.note)
    await db.commit()
    return _env(data, "Sent for approval")


@router.post("/approvals/requests/stock-out")
@idempotent("/approvals/requests/stock-out")
async def ask_stock_out(
    payload: StockOutAsk,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = await svc.request_stock_out(db, claims, payload.change, payload.note)
    await db.commit()
    return _env(data, "Sent for approval")


@router.post("/approvals/requests/journal")
@idempotent("/approvals/requests/journal")
async def ask_journal(
    payload: JournalAsk,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = await svc.request_journal(db, claims, payload.entry, payload.note)
    await db.commit()
    return _env(data, "Sent for approval")


@router.get("/approvals/requests")
async def requests(
    kind: Annotated[list[Literal["stock_adjust", "stock_out", "journal", "till_refund"]] | None, Query()] = None,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    return _env(await svc.list_requests(db, claims, kinds=kind))


@router.post("/approvals/requests/{request_id}/decision")
async def decision(
    request_id: UuidIdValue,
    payload: Decision,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    data = await svc.decide(db, _person(claims), request_id, approve=payload.action == "approve", note=payload.note)
    await db.commit()
    return _env(data, "Decision recorded")


@router.post("/approvals/requests/{request_id}/cancel")
async def cancel(request_id: UuidIdValue, claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    data = await svc.cancel(db, claims, request_id)
    await db.commit()
    return _env(data, "Request cancelled")


@router.post("/pos/sales/{sale_id}/returns/approval-request")
@idempotent("/pos/sales/{id}/returns/approval-request")
async def ask_till_refund(
    sale_id: UuidIdValue,
    payload: TillRefundAsk,
    claims=Depends(_till("write")),
    db: AsyncSession = Depends(get_db),
):
    data = await svc.request_till_refund(db, claims, sale_id, payload.refund, payload.note)
    await db.commit()
    return _env(data, "Sent for approval")


@router.get("/pos/return-requests")
async def till_requests(claims=Depends(_till("read")), db: AsyncSession = Depends(get_db)):
    """The cashier's own refund requests."""
    data = await svc.list_requests(db, claims, kinds=["till_refund"])
    return _env({"items": [i for i in data["items"] if i["mine"]]})


@router.post("/pos/return-requests/{request_id}/give")
@idempotent("/pos/return-requests/{id}/give")
async def give(request_id: UuidIdValue, claims=Depends(_till("write")), db: AsyncSession = Depends(get_db)):
    from app import pos as pos_svc
    from app.sales_docs import serialize_return

    ret = await svc.give_till_refund(db, claims, request_id)
    await db.commit()
    data = await serialize_return(db, ret)
    session = await db.get(m.PosSession, ret.session_id) if ret.session_id else None
    if session is not None:
        data["session"] = await pos_svc.serialize_session(db, session)
    return _env(data, f"Return {ret.return_number} saved")


@router.post("/pos/return-requests/{request_id}/cancel")
async def till_cancel(request_id: UuidIdValue, claims=Depends(_till("write")), db: AsyncSession = Depends(get_db)):
    data = await svc.cancel(db, claims, request_id, till_only=True)
    await db.commit()
    return _env(data, "Request cancelled")
