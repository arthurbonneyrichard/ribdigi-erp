"""Retry protection for routes that move money or stock.

A client sends ``Idempotency-Key``. The key is inserted into the request's own database session
before the work runs, so it commits in the same transaction as the business records: either both
are saved or neither is. A retry with the same key and the same request gets the first answer back
and nothing is booked again. The header is optional; callers that do not send it behave as before.

Outcomes for a repeated key:
- finished request, same contents  -> the stored response, with ``idempotent_replay: true``
- same key, different contents     -> 409 IDEMPOTENCY_KEY_REUSED
- first attempt saved something but its answer was never stored (crash or error after a commit)
                                   -> 409 IDEMPOTENCY_UNCONFIRMED; check the records first
"""

from __future__ import annotations

import functools
import hashlib
import inspect
import json
import logging
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Header, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from starlette.background import BackgroundTasks
from starlette.requests import Request
from starlette.responses import Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.schemas import ClientRequestIdValue

logger = logging.getLogger(__name__)

HEADER = "Idempotency-Key"
PARAM = "idempotency_key"
KEEP_DAYS = 30

PENDING = "pending"
DONE = "done"
UNCONFIRMED = "unconfirmed"


def request_fingerprint(route: str, user_id: str, values: dict) -> str:
    body = {
        k: v.model_dump(mode="json") if isinstance(v, BaseModel) else v
        for k, v in values.items()
        if not isinstance(v, (Request, Response, BackgroundTasks, AsyncSession))
    }
    text = json.dumps([route, user_id, jsonable_encoder(body)], sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message})


async def _find(db: AsyncSession, tenant_id: str, key: str) -> m.IdempotencyRecord | None:
    return (
        await db.execute(
            select(m.IdempotencyRecord)
            .where(m.IdempotencyRecord.tenant_id == tenant_id, m.IdempotencyRecord.key == key)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def _answer_from(row: m.IdempotencyRecord, fingerprint: str):
    if row.request_hash != fingerprint:
        raise _conflict(
            "IDEMPOTENCY_KEY_REUSED",
            "This retry key was already used for a different request. Nothing was saved.",
        )
    if row.status == DONE and row.response is not None:
        return {**row.response, "idempotent_replay": True}
    raise _conflict(
        "IDEMPOTENCY_UNCONFIRMED",
        "An earlier attempt with this key may already have saved. Check the records before entering it again.",
    )


def idempotent(route: str):
    """Decorate a route that takes ``claims`` and ``db``. Place it under the router decorator."""

    def wrap(endpoint):
        signature = inspect.signature(endpoint, eval_str=True)
        if "claims" not in signature.parameters or "db" not in signature.parameters:
            raise TypeError(f"{endpoint.__name__} needs `claims` and `db` to be idempotent")

        @functools.wraps(endpoint)
        async def guarded(**kwargs):
            key = kwargs.pop(PARAM, None)
            if not key:
                return await endpoint(**kwargs)
            db: AsyncSession = kwargs["db"]
            claims: dict = kwargs["claims"]
            tenant_id = claims["tenant_id"]
            user_id = claims["sub"]
            fingerprint = request_fingerprint(
                route, user_id, {k: v for k, v in kwargs.items() if k not in ("db", "claims")}
            )

            earlier = await _find(db, tenant_id, key)
            if earlier is not None:
                return _answer_from(earlier, fingerprint)

            db.add(
                m.IdempotencyRecord(
                    tenant_id=tenant_id, user_id=user_id, key=key, route=route,
                    request_hash=fingerprint, status=PENDING,
                )
            )
            try:
                # On Postgres a second request with the same key waits here until the first commits.
                await db.flush()
            except IntegrityError:
                await db.rollback()
                earlier = await _find(db, tenant_id, key)
                if earlier is None:
                    raise _conflict("IDEMPOTENCY_IN_PROGRESS", "The same request is already being saved.")
                return _answer_from(earlier, fingerprint)

            try:
                result = await endpoint(**kwargs)
            except Exception as exc:
                await db.rollback()
                # Still there after the rollback means something committed before the failure.
                row = await _find(db, tenant_id, key)
                if row is not None and row.status == PENDING:
                    row.status = UNCONFIRMED
                    row.error_status = getattr(exc, "status_code", 500)
                    await db.commit()
                raise

            stored = jsonable_encoder(result)
            row = await _find(db, tenant_id, key)
            if row is None:
                # The work rolled back and retried inside itself; record the finished result now.
                row = m.IdempotencyRecord(
                    tenant_id=tenant_id, user_id=user_id, key=key, route=route, request_hash=fingerprint,
                )
                db.add(row)
            row.status = DONE
            row.response = stored if isinstance(stored, dict) else {"data": stored}
            row.completed_at = datetime.utcnow()
            await db.commit()
            return result

        header = inspect.Parameter(
            PARAM,
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[ClientRequestIdValue | None, Header(alias=HEADER)],
        )
        params = [p.replace(kind=inspect.Parameter.KEYWORD_ONLY) for p in signature.parameters.values()]
        guarded.__signature__ = signature.replace(parameters=[*params, header])
        guarded.__idempotent_route__ = route
        return guarded

    return wrap


async def purge_old(db: AsyncSession, tenant_id: str, *, days: int = KEEP_DAYS) -> int:
    """Forget finished keys after the retry window. Unconfirmed ones stay for review."""
    result = await db.execute(
        delete(m.IdempotencyRecord).where(
            m.IdempotencyRecord.tenant_id == tenant_id,
            m.IdempotencyRecord.status == DONE,
            m.IdempotencyRecord.created_at < datetime.utcnow() - timedelta(days=days),
        )
    )
    return result.rowcount or 0
