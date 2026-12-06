"""Tenant-scoped Redis read cache.

Rules this module enforces so callers cannot get them wrong:
* A tenant id is mandatory and always part of the key (``tenant_id`` is validated, never empty).
* Entries are JSON only (no pickle), so a poisoned entry cannot execute code.
* Redis being down, slow or misconfigured is never an error: reads miss, writes are skipped.
* Invalidation is per tenant + namespace by bumping a generation number, so one call drops every
  cached variant (all stores, all users) without scanning keys.
* Hits, misses and errors are counted per namespace for the metrics page.
Never cache stock balances, ledger balances or anything a till relies on to take money.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import defaultdict
from typing import Any, Awaitable, Callable

from app.config import settings

log = logging.getLogger("ribdigi.cache")

PREFIX = "ribdigi:cache:v1"
RETRY_SECONDS = 15.0
MAX_VALUE_BYTES = 512 * 1024

_client: Any = None
_retry_at = 0.0
stats: dict[str, dict[str, int]] = defaultdict(lambda: {"hit": 0, "miss": 0, "error": 0, "set": 0})


def _enabled() -> bool:
    return bool(getattr(settings, "CACHE_ENABLED", True)) and (settings.APP_ENV or "").lower() != "test"


def _get_client() -> Any:
    global _client, _retry_at
    if _client is not None:
        return _client
    if time.monotonic() < _retry_at:
        return None
    try:
        import redis.asyncio as redis_async

        _client = redis_async.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=0.25,
            socket_timeout=0.25,
            decode_responses=True,
        )
    except Exception:  # noqa: BLE001 - cache must never break a request
        _client = None
        _retry_at = time.monotonic() + RETRY_SECONDS
    return _client


def _drop_client() -> None:
    global _client, _retry_at
    _client = None
    _retry_at = time.monotonic() + RETRY_SECONDS


def _clean_part(value: Any) -> str:
    text = str(value if value is not None else "-")
    if not text or any(c in text for c in " \r\n:*?[]"):
        text = hashlib.sha256(text.encode()).hexdigest()[:24]
    return text


def make_key(tenant_id: str, namespace: str, generation: int, *parts: Any) -> str:
    tid = str(tenant_id or "").strip()
    if not tid:
        raise ValueError("cache key needs a tenant id")
    raw = "|".join(_clean_part(p) for p in parts)
    digest = hashlib.sha256(raw.encode()).hexdigest()[:32]
    return f"{PREFIX}:{_clean_part(tid)}:{_clean_part(namespace)}:g{generation}:{digest}"


def _gen_key(tenant_id: str, namespace: str) -> str:
    return f"{PREFIX}:gen:{_clean_part(tenant_id)}:{_clean_part(namespace)}"


async def _generation(client: Any, tenant_id: str, namespace: str) -> int:
    """Current generation. A missing key (first use, or evicted by Redis under memory pressure) is
    re-created from the clock, so a generation never falls back to a number old entries may carry."""
    gk = _gen_key(tenant_id, namespace)
    raw = await client.get(gk)
    if raw is None:
        await client.set(gk, str(time.time_ns() // 1_000_000), nx=True, ex=7 * 24 * 3600)
        raw = await client.get(gk)
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


async def get_or_set(
    tenant_id: str,
    namespace: str,
    parts: tuple,
    ttl_seconds: int,
    loader: Callable[[], Awaitable[Any]],
) -> Any:
    """Return the cached JSON value or run ``loader`` and cache its (JSON-safe) result."""
    st = stats[namespace]
    client = _get_client() if _enabled() else None
    if client is None:
        return await loader()
    key = None
    try:
        gen = await _generation(client, tenant_id, namespace)
        key = make_key(tenant_id, namespace, gen, *parts)
        raw = await client.get(key)
        if raw is not None:
            st["hit"] += 1
            return json.loads(raw)
        st["miss"] += 1
    except Exception:  # noqa: BLE001
        st["error"] += 1
        _drop_client()
        return await loader()
    value = await loader()
    try:
        blob = json.dumps(value, default=str, separators=(",", ":"))
        if key and len(blob) <= MAX_VALUE_BYTES:
            await client.set(key, blob, ex=max(1, int(ttl_seconds)))
            st["set"] += 1
    except Exception:  # noqa: BLE001
        st["error"] += 1
        _drop_client()
    return value


async def invalidate(tenant_id: str, *namespaces: str) -> None:
    """Drop every cached variant of these namespaces for one tenant. Safe to call when Redis is down."""
    client = _get_client() if _enabled() else None
    if client is None:
        return
    try:
        for ns in namespaces:
            gk = _gen_key(tenant_id, ns)
            await client.incr(gk)
            await client.expire(gk, 7 * 24 * 3600)
    except Exception:  # noqa: BLE001
        _drop_client()


def snapshot() -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for ns, s in stats.items():
        total = s["hit"] + s["miss"]
        out[ns] = {**s, "hit_ratio": round(s["hit"] / total, 4) if total else 0.0}
    return out
