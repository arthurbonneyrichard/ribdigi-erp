"""A sweep for files that do not exist is stopped early (seen live on 27 Dec 2026)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app import security_defense as defense
from app.rate_limit import rate_limiter

# The first requests of that sweep, in the order the server log shows them.
SWEEP = [
    "/api/settings", "/api/config", "/api/env", "/api/auth/providers", "/api/v1",
    "/api/v1/openapi.json", "/api/v1/config.js", "/api/v1/env.js", "/api/v1/swagger.json",
]


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    defense.reset_cache()
    rate_limiter.reset_for_tests()
    monkeypatch.setattr("app.security_defense.never_block", lambda ip: False)
    yield
    defense.reset_cache()


async def _blocks(db):
    return (await db.execute(select(m.IpBlock))).scalars().all()


@pytest.mark.asyncio
async def test_the_recorded_sweep_is_blocked_at_the_fifth_unknown_address(client, db_session):
    ac, _ = client
    codes = [(await ac.get(p)).status_code for p in SWEEP]
    assert codes == [404] * 5 + [403] * 4
    [block] = await _blocks(db_session)
    assert "do not exist" in block.reason
    [event] = (await db_session.execute(select(m.SecurityEvent).where(m.SecurityEvent.category == "api_abuse"))).scalars().all()
    assert "404" in event.response


@pytest.mark.asyncio
async def test_one_stale_address_asked_many_times_is_not_a_scan(client, db_session):
    ac, _ = client
    for _ in range(20):
        assert (await ac.get("/api/v1/removed-endpoint")).status_code == 404
    assert await _blocks(db_session) == []


@pytest.mark.asyncio
async def test_missing_records_are_not_counted(client, db_session):
    ac, _ = client
    for i in range(12):
        # A real route answering "not found" for a public link that does not exist.
        assert (await ac.get(f"/api/v1/public/restaurant-site/no-such-shop-{i}")).status_code == 404
    assert await _blocks(db_session) == []


@pytest.mark.asyncio
async def test_another_website_cannot_make_a_visitor_look_like_a_scanner(client, db_session):
    ac, _ = client
    for p in SWEEP:
        assert (await ac.get(p, headers={"Sec-Fetch-Site": "cross-site"})).status_code == 404
    assert await _blocks(db_session) == []


@pytest.mark.asyncio
async def test_signed_in_requests_are_not_counted(client, db_session):
    from tests.conftest import auth_headers

    ac, _ = client
    headers = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    for p in SWEEP:
        assert (await ac.get(p, headers=headers)).status_code == 404
    assert await _blocks(db_session) == []


@pytest.mark.asyncio
async def test_one_removed_address_with_many_record_ids_counts_once(client, db_session):
    ac, _ = client
    for i in range(12):
        await ac.get(f"/api/v1/removed/{i}/detail")
        await ac.get(f"/api/v1/removed/00000000-0000-4000-8000-{i:012d}")
    assert await _blocks(db_session) == []


@pytest.mark.asyncio
async def test_an_expired_sign_in_of_ours_is_not_a_scan_but_a_made_up_one_is(client, db_session):
    import jwt

    from app.config import settings

    ac, _ = client
    old = jwt.encode({"sub": "u", "exp": 1}, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    for p in SWEEP:
        await ac.get(p, headers={"Authorization": f"Bearer {old}"})
    assert await _blocks(db_session) == []
    for p in SWEEP:
        await ac.get(p, headers={"Authorization": "Bearer made.up.token"})
    assert len(await _blocks(db_session)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [{"X-API-Key": "rdk_old_integration"}, {"Authorization": "Bearer rdk_old_integration"}])
async def test_an_integration_with_an_api_key_is_not_counted(client, db_session, headers):
    ac, _ = client
    for p in SWEEP:
        await ac.get(p, headers=headers)
    assert await _blocks(db_session) == []
