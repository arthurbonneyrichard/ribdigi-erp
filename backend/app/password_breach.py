"""Breached-password check using the Have I Been Pwned range API (k-anonymity).

Only the first 5 characters of the password's SHA-1 are sent; the full password and its full hash
never leave the server, and the answer is matched locally. If the service cannot be reached the
check passes (fail open): a third party outage must never stop someone choosing a password.
"""

from __future__ import annotations

import hashlib
import logging
import time

import httpx

from app.config import settings

logger = logging.getLogger(__name__)
_URL = "https://api.pwnedpasswords.com/range/{prefix}"
_cache: dict[str, tuple[float, str]] = {}  # prefix -> (expires, response text)


def enabled() -> bool:
    mode = (settings.PASSWORD_BREACH_CHECK or "auto").lower()
    if mode == "auto":
        return settings.APP_ENV.lower() == "production"
    return mode in {"on", "true", "1", "yes"}


def _fetch(prefix: str) -> str | None:
    hit = _cache.get(prefix)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    try:
        r = httpx.get(_URL.format(prefix=prefix), headers={"Add-Padding": "true", "User-Agent": "ribdigi-erp"}, timeout=3.0)
        if r.status_code != 200:
            return None
        _cache[prefix] = (time.monotonic() + 3600, r.text)
        return r.text
    except Exception:
        logger.warning("breached-password lookup unavailable; check skipped")
        return None


def times_seen(password: str) -> int:
    digest = hashlib.sha1((password or "").encode("utf-8")).hexdigest().upper()  # noqa: S324 - API requirement
    body = _fetch(digest[:5])
    if not body:
        return 0
    for line in body.splitlines():
        suffix, _, count = line.partition(":")
        if suffix.strip() == digest[5:]:
            try:
                return int(count.strip() or 0)
            except ValueError:
                return 1
    return 0


def is_breached(password: str) -> bool:
    return enabled() and times_seen(password) > 0
