"""Fresh-authentication ("step-up") for critical security actions, plus session containment.

POST /auth/step-up checks the signed-in person's password again (and their authenticator code when
they have one) and returns a token that lasts 5 minutes and is tied to this one session. Critical
routes (block or unblock an IP, send a test alert, suspend an account, revoke someone's sessions)
require it in the ``X-Step-Up`` header. Wrong answers count toward the normal account lockout, so
this cannot be used to guess a password.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth_guard
from app import models as m
from app import security_events as events
from app import totp as totp_svc
from app.config import settings
from app.db import get_db
from app.security import current_claims, verify_password

router = APIRouter(tags=["auth"])
STEP_UP_MINUTES = 5


class StepUpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=128)
    code: str | None = Field(None, max_length=64)


def _issue(claims: dict) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"type": "stepup", "sub": claims["sub"], "jti": claims.get("jti"), "iat": int(now.timestamp()),
         "exp": now + timedelta(minutes=STEP_UP_MINUTES)},
        settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM,
    )


@router.post("/auth/step-up")
async def step_up(
    body: StepUpIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(current_claims),
    _ip: None = Depends(auth_guard.ip_limit("otp_verify")),
):
    user = await db.get(m.User, claims["sub"])
    if user is None or not user.is_active or auth_guard.is_locked(user):
        raise auth_guard.reject_generic()
    ok = verify_password(body.password, user.password_hash)
    if ok and user.totp_enabled:
        ok = bool(body.code) and await totp_svc.verify_user_second_factor(db, user, body.code)
    if not ok:
        await auth_guard.register_failure(db, user, request=request, reason="step_up")
        raise auth_guard.reject_generic()
    return {"success": True, "data": {"step_up_token": _issue(claims), "expires_in": STEP_UP_MINUTES * 60},
            "message": "Confirmed"}


async def require_step_up(request: Request, claims: dict = Depends(current_claims)) -> dict:
    raw = (request.headers.get("x-step-up") or "").strip()
    try:
        data = jwt.decode(raw, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        valid = data.get("type") == "stepup" and data.get("sub") == claims["sub"] and data.get("jti") == claims.get("jti")
    except Exception:
        valid = False
    if not valid:
        raise HTTPException(status_code=403, detail={"code": "STEP_UP_REQUIRED",
                                                    "message": "Confirm your password again to do this."})
    return claims


async def revoke_sessions(db: AsyncSession, user_id: str, *, except_jti: str | None = None) -> int:
    now = datetime.utcnow()
    rows = (await db.execute(
        select(m.AuthSession).where(m.AuthSession.user_id == user_id, m.AuthSession.revoked_at.is_(None))
    )).scalars().all()
    n = 0
    for s in rows:
        if s.jti != except_jti:
            s.revoked_at = now
            n += 1
    return n


@router.post("/auth/sessions/revoke-all")
async def revoke_all_my_sessions(db: AsyncSession = Depends(get_db), claims: dict = Depends(current_claims)):
    """Sign out everywhere, this device included."""
    n = await revoke_sessions(db, claims["sub"])
    await events.record(db, category="sessions_revoked", severity="low", user_id=claims["sub"],
                        tenant_id=claims["tenant_id"], reason="User signed out everywhere", alert=False)
    await db.commit()
    return {"success": True, "data": {"revoked": n}, "message": "Signed out everywhere"}


async def note_sign_in(db: AsyncSession, user: m.User, session: m.AuthSession, request: Request | None) -> None:
    """Record a LOW event when an account signs in from a browser it has not used before."""
    try:
        earlier = (await db.execute(
            select(m.AuthSession.user_agent).where(m.AuthSession.user_id == user.id, m.AuthSession.id != session.id)
        )).scalars().all()
        if not earlier or (session.user_agent or "") in {(a or "") for a in earlier}:
            return  # first ever sign-in, or a browser we have seen
        await events.record(
            db, category="new_device", severity="low", request=request, user_id=user.id, tenant_id=user.tenant_id,
            reason="Sign-in from a browser this account has not used before", response="Allowed",
            details={"role": user.role}, alert=False,
        )
    except Exception:
        pass
