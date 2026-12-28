"""Decoy endpoints (security phase 4).

Nothing real lives on these paths and no legitimate screen, till, printer agent or integration
calls them, so any visit is probing. A hit is recorded as a HIGH event (alert queued), the address
is blocked at once (expiring, like every automatic block), and the visitor gets a slow, generic
answer. Isolation: the handlers read and write nothing except the security event tables. They never
touch company data, settings or secrets, and the decoy sign-in never checks or stores the password
it is given (only the user name, which may be an attacker's guess). Never redirects off-site.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app import security_defense as defense
from app.config import settings
from app.db import get_db, on_desk

router = APIRouter(tags=["decoy"], include_in_schema=False)

DECOY_GET_PATHS = (
    "/admin",
    "/admin/config",
    "/admin/backup.sql",
    "/internal/debug",
    "/.env",
    "/.git/config",
    "/phpmyadmin",
    "/wp-login.php",
    "/wp-admin",
    "/actuator/env",
    "/server-status",
    "/db/dump",
    "/backup.zip",
)
DECOY_POST_PATHS = ("/admin/login", "/wp-login.php", "/phpmyadmin")


async def _trap(request: Request, db: AsyncSession, *, what: str, status: int) -> None:
    if not settings.SECURITY_HONEYPOT_ENABLED:
        return
    with on_desk(None):
        await defense.react(
            db, request, ("honeypot", "high", f"{what} (decoy {request.url.path})"),
            force_block=True, response=f"Decoy answered {status}; nothing real was served",
        )
    delay = min(max(float(settings.SECURITY_HONEYPOT_DELAY_SECONDS), 0.0), 5.0)
    if delay:
        await asyncio.sleep(delay)


def _decoy_get(path: str):
    async def handler(request: Request, db: AsyncSession = Depends(get_db)):
        await _trap(request, db, what="Probe of a hidden path", status=404)
        return JSONResponse({"detail": "Not found"}, status_code=404)

    return handler


def _decoy_post(path: str):
    async def handler(request: Request, db: AsyncSession = Depends(get_db)):
        # The body (user name and password guesses) is deliberately never read or stored.
        await _trap(request, db, what="Sign-in attempt on a decoy login", status=401)
        return JSONResponse({"detail": "Invalid credentials"}, status_code=401)

    return handler


for _p in DECOY_GET_PATHS:
    router.add_api_route(_p, _decoy_get(_p), methods=["GET", "HEAD"])
for _p in DECOY_POST_PATHS:
    router.add_api_route(_p, _decoy_post(_p), methods=["POST"])
