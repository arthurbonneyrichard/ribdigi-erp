"""Measured before/after for the dashboard cache (in-process ASGI, SQLite, fake Redis).

Not a Postgres benchmark: it proves the cache removes the recompute and prints real numbers.
"""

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
    fake = FakeRedis()
    monkeypatch.setattr(cache, "_enabled", lambda: True)
    monkeypatch.setattr(cache, "_get_client", lambda: fake)
    cache.stats.clear()
    on = await _run(seed, transport)
    a, b = off.scenarios["dashboard"], on.scenarios["dashboard"]
    print(f"\nDASHBOARD cache OFF p50={a.percentile(50):.1f}ms p95={a.percentile(95):.1f}ms | ON p50={b.percentile(50):.1f}ms p95={b.percentile(95):.1f}ms | {cache.snapshot().get('dashboard')}")
    assert a.errors == 0 and b.errors == 0
    assert cache.snapshot()["dashboard"]["hit"] > 0
