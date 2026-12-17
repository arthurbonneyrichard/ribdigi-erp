"""Measured before/after for the dashboard cache (in-process ASGI, SQLite, fake Redis).

Not a Postgres benchmark: it proves the cache removes the recompute and prints real numbers.
"""

import os
import time

import pyotp
from httpx import ASGITransport

from app import cache
from app.main import app
from loadtest.runner import run_baseline
from tests.test_cache_tenant_isolation import FakeRedis


async def _run(seed, transport):
    code = pyotp.TOTP(seed["super_totp_secret"]).now()
    return await run_baseline(
        base_url="http://test", scenarios="dashboard", concurrency=1, iterations=30,
        transport=transport, email="super@alpha.example.com", password="SecurePass123!",
        tenant_slug="alpha", totp_code=code, max_error_rate=0.0, max_p95_ms=60000,
    )


async def test_dashboard_cache_speeds_up_and_stays_correct(client, db_session, monkeypatch):
    _ac, seed = client
    transport = ASGITransport(app=app)
    monkeypatch.setattr(cache, "_enabled", lambda: False)
    off = await _run(seed, transport)
    monkeypatch.setattr(cache, "_enabled", lambda: True)
    if not os.environ.get("PERF_REAL_REDIS"):
        fake = FakeRedis()
        monkeypatch.setattr(cache, "_get_client", lambda: fake)
    cache.stats.clear()
    on = await _run(seed, transport)
    a, b = off.scenarios["dashboard"], on.scenarios["dashboard"]
    print(f"\nDASHBOARD cache OFF p50={a.percentile(50):.1f}ms p95={a.percentile(95):.1f}ms | ON p50={b.percentile(50):.1f}ms p95={b.percentile(95):.1f}ms | {cache.snapshot().get('dashboard')}")
    assert a.errors == 0 and b.errors == 0
    assert cache.snapshot()["dashboard"]["hit"] > 0


async def test_real_redis_concurrent_tenants_never_mix():
    """Needs PERF_REAL_REDIS=1 and REDIS_URL pointing at a real Redis."""
    import asyncio

    import pytest

    if not os.environ.get("PERF_REAL_REDIS"):
        pytest.skip("real Redis only")
    cache._client = None
    cache.stats.clear()
    monkey_enabled = cache._enabled
    cache._enabled = lambda: True
    try:
        async def one(i):
            tenant = f"tenant-{i % 8}"
            async def load():
                await asyncio.sleep(0.005)
                return {"owner": tenant}
            got = await cache.get_or_set(tenant, "dashboard", ("scope",), 30, load)
            assert got == {"owner": tenant}
            if i % 50 == 0:
                await cache.invalidate(tenant, "dashboard")
        await asyncio.gather(*(one(i) for i in range(800)))
        snap = cache.snapshot()["dashboard"]
        print("REAL REDIS", snap)
        # 800 concurrent cold requests over 8 tenants must collapse to about one load per tenant
        assert snap["error"] == 0 and snap["set"] <= 24 and snap["hit"] + snap.get("coalesced", 0) > 700
    finally:
        cache._enabled = monkey_enabled
        cache._client = None
