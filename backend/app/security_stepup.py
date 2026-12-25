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
from app import webauthn_svc as webauthn
from app.config import settings
from app.db import get_db
from app.security import current_claims, hash_token, issue_one_time_token, verify_password  # noqa: F401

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


async def _consume_email_code(db: AsyncSession, user: m.User, code: str) -> bool:
    row = (await db.execute(
        select(m.AuthToken).where(
            m.AuthToken.user_id == user.id, m.AuthToken.purpose == "step_up",
            m.AuthToken.token_hash == hash_token(f"{user.id}:{(code or '').strip()}"),
            m.AuthToken.used_at.is_(None), m.AuthToken.expires_at > datetime.utcnow(),
        )
    )).scalar_one_or_none()
    if row is None:
        return False
    row.used_at = datetime.utcnow()
    return True


@router.post("/auth/step-up/email-code")
async def step_up_email_code(
    request: Request,
    db: AsyncSession = Depends(get_db),
    claims: dict = Depends(current_claims),
    _ip: None = Depends(auth_guard.ip_limit("otp_request")),
):
    """Send a 6-digit code to the person's own email (for people with a passkey but no app)."""
    import secrets

    from app import emailer

    user = await db.get(m.User, claims["sub"])
    if user is None or not user.is_active:
        raise auth_guard.reject_generic()
    code = f"{secrets.randbelow(10**6):06d}"
    db.add(m.AuthToken(
        tenant_id=user.tenant_id, user_id=user.id, purpose="step_up",
        token_hash=hash_token(f"{user.id}:{code}"), expires_at=datetime.utcnow() + timedelta(minutes=10),
    ))
    await db.commit()
    try:
        await emailer.send_email(
            to=user.email, subject="Your Ribdigi confirmation code",
            text_body=f"Your confirmation code is {code}. It works once and expires in 10 minutes. "
                      "If you did not ask for it, change your password.",
        )
    except Exception:
        pass  # the answer is the same either way; no hint about mail trouble
    return {"success": True, "data": None, "message": "If the email can be sent, a code is on its way."}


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
    elif ok and await webauthn.user_has_webauthn(db, user.id):
        # Passkey but no authenticator app: the second proof is a one-time code sent to their email.
        ok = bool(body.code) and await _consume_email_code(db, user, body.code)
    if not ok:
        await auth_guard.register_failure(db, user, request=request, reason="step_up")
        raise auth_guard.reject_generic()
    await db.commit()  # keeps a used email code or backup code used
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


def _network(ip: str | None) -> str | None:
    """The wider network an address belongs to (IPv4 /16, IPv6 /48). Not a physical location."""
    import ipaddress

    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return None
    return str(ipaddress.ip_network(f"{addr}/{16 if addr.version == 4 else 48}", strict=False))


async def _mail_new_sign_in(user: m.User, *, why: str, ip: str | None, agent: str | None) -> None:
    from app import emailer

    try:
        await emailer.send_email(
            to=user.email, subject="New sign-in to your Ribdigi account",
            text_body=f"We noticed {why}.\nTime: {datetime.utcnow().isoformat(timespec='minutes')} UTC\n"
                      f"Address: {ip or 'unknown'}\nBrowser: {(agent or 'unknown')[:120]}\n\n"
                      "If this was you, nothing more is needed. If not, change your password at once "
                      "and use Sign out everywhere under Security.",
        )
    except Exception:
        pass


async def note_sign_in(db: AsyncSession, user: m.User, session: m.AuthSession, request: Request | None) -> None:
    """Notice a browser or network this account has not used before: record it and email the person.

    A first ever sign-in is not unusual. Network means the wider address block, not a location.
    """
    try:
        earlier = (await db.execute(
            select(m.AuthSession.user_agent, m.AuthSession.ip_address).where(
                m.AuthSession.user_id == user.id, m.AuthSession.id != session.id)
        )).all()
        if not earlier:
            return
        new_device = (session.user_agent or "") not in {(a or "") for a, _ in earlier}
        net = _network(session.ip_address)
        new_network = bool(net) and net not in {_network(i) for _, i in earlier}
        if not (new_device or new_network):
            return
        from app.rbac import is_platform_role

        platform = is_platform_role(user.role)
        why = "a sign-in from a browser you have not used before" if new_device else "a sign-in from a new network"
        await events.record(
            db, category="new_device" if new_device else "new_network",
            severity="medium" if (platform and new_network) else "low",
            request=request, user_id=user.id, tenant_id=user.tenant_id,
            reason=why.capitalize().replace("A sign-in", "Sign-in", 1), response="Allowed, person emailed",
            details={"role": user.role, "network": net}, alert=bool(platform and new_network),
        )
        import asyncio

        asyncio.get_running_loop().create_task(
            _mail_new_sign_in(user, why=why, ip=session.ip_address, agent=session.user_agent)
        )
    except Exception:
        pass
