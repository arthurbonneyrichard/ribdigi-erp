"""Fixes from the 27 Dec 2026 decoy alert investigation."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.requests import Request

from app import audit_middleware
from app import models as m
from app import security_defense as defense
from app.db import current_desk, on_desk
from app.rate_limit import rate_limiter
from app.request_logging import path_for_log


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    defense.reset_cache()
    rate_limiter.reset_for_tests()
    monkeypatch.setattr("app.security_defense.never_block", lambda ip: False)
    monkeypatch.setattr("app.security_honeypot.settings.SECURITY_HONEYPOT_DELAY_SECONDS", 0.0)
    yield
    defense.reset_cache()


async def _events(db, category):
    return (await db.execute(select(m.SecurityEvent).where(m.SecurityEvent.category == category))).scalars().all()


async def _blocks(db):
    return (await db.execute(select(m.IpBlock))).scalars().all()


# --- the alert must say what the visitor really got ---------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,status", [("GET", "/api/v1/.env", 404), ("POST", "/api/v1/admin/login", 401)])
async def test_decoy_event_records_the_status_that_was_sent(client, db_session, method, path, status):
    ac, _ = client
    r = await ac.request(method, path)
    assert r.status_code == status
    [event] = await _events(db_session, "honeypot")
    assert str(status) in event.response and "403" not in event.response
    alert = (await db_session.execute(select(m.SecurityAlert).where(m.SecurityAlert.event_id == event.id))).scalar_one()
    assert f"Automated response: {event.response}" in alert.body


@pytest.mark.asyncio
async def test_env_decoy_answers_404_first_and_403_only_once_blocked(client, db_session):
    ac, _ = client
    assert (await ac.get("/api/v1/.env")).status_code == 404
    defense.reset_cache()
    assert (await ac.get("/api/v1/.env")).status_code == 403
    assert len(await _events(db_session, "honeypot")) == 1


# --- another website must not be able to get its visitors blocked -------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("site", ["cross-site", "same-site"])
async def test_request_sent_by_another_web_page_is_recorded_but_not_blocked(client, db_session, site):
    ac, _ = client
    r = await ac.get("/api/v1/.env", headers={"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "no-cors"})
    assert r.status_code == 404
    [event] = await _events(db_session, "honeypot")
    assert "not blocked" in event.response.lower()
    assert await _blocks(db_session) == []
    defense.reset_cache()
    assert (await ac.get("/api/v1/health")).status_code == 200


@pytest.mark.asyncio
async def test_attack_patterns_from_another_web_page_are_refused_without_blocking(client, db_session):
    ac, _ = client
    for _ in range(4):
        r = await ac.get("/api/v1/health?q=<script>x</script>", headers={"Sec-Fetch-Site": "cross-site"})
        assert r.status_code == 403
    assert len(await _events(db_session, "xss")) == 4
    assert await _blocks(db_session) == []


@pytest.mark.asyncio
async def test_faked_cross_site_flood_cannot_fill_the_event_log(client, db_session):
    ac, _ = client
    for _ in range(defense.INDUCED_EVENTS_PER_MINUTE + 15):
        r = await ac.get("/api/v1/health?q=<script>x</script>", headers={"Sec-Fetch-Site": "cross-site"})
        assert r.status_code == 403
    assert len(await _events(db_session, "xss")) == defense.INDUCED_EVENTS_PER_MINUTE
    # A direct attack from the same address is still recorded and counts towards a block.
    await ac.get("/api/v1/.env")
    assert len(await _blocks(db_session)) == 1


@pytest.mark.asyncio
async def test_blocks_and_decoy_events_use_the_main_database(client, monkeypatch):
    ac, _ = client
    seen = []
    real_is_blocked, real_react = defense.is_blocked, defense.react

    async def is_blocked(db, ip):
        seen.append(current_desk())
        return await real_is_blocked(db, ip)

    async def react(*args, **kwargs):
        seen.append(current_desk())
        return await real_react(*args, **kwargs)

    monkeypatch.setattr(defense, "is_blocked", is_blocked)
    monkeypatch.setattr(defense, "react", react)
    with on_desk("retail"):
        await ac.get("/api/v1/.env")
    assert seen and set(seen) == {None}


@pytest.mark.asyncio
@pytest.mark.parametrize("site", ["none", "same-origin"])
async def test_typed_or_own_site_requests_are_still_blocked(client, db_session, site):
    ac, _ = client
    await ac.get("/api/v1/.env", headers={"Sec-Fetch-Site": site})
    assert len(await _blocks(db_session)) == 1


# --- audit log address cannot be chosen by the caller -------------------------------------------
def test_audit_ip_ignores_the_caller_written_end_of_x_forwarded_for():
    scope = {
        "type": "http",
        "headers": [(b"x-forwarded-for", b"1.2.3.4, 8.8.8.8")],
        "client": ("172.18.0.5", 40000),
    }
    assert audit_middleware.client_ip(Request(scope)) == "8.8.8.8"


# --- secrets must not reach the server's access log ---------------------------------------------
def _logged(path: str) -> str:
    from app import main  # noqa: F401  (installs the filter, as uvicorn's import of the app does)

    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("203.0.113.9:1", "GET", path, "1.1", 200), None,
    )
    for f in logging.getLogger("uvicorn.access").filters:
        f.filter(record)
    return record.getMessage()


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/storefront/bootstrap?preview_token=SECRETVALUE",
        "/api/v1/email/unsubscribe?e=SECRETVALUE&t=SECRETVALUE",
        "/api/v1/public/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=SECRETVALUE",
        "/api/v1/public/menu/SECRETVALUE",
        "/api/v1/public/menu/SECRETVALUE/logo",
        "/api/v1/hotel-calendar/SECRETVALUE.ics",
        "/api/v1/storefront/cart/SECRETVALUE/items",
        "/api/v1/storefront/orders/SECRETVALUE/return",
        "/api/v1/public/restaurant-site/shop/table/SECRETVALUE",
    ],
)
def test_access_log_hides_secret_links(path):
    line = _logged(path)
    assert "SECRETVALUE" not in line
    assert "203.0.113.9" in line and "/api/v1/" in line


def test_access_log_keeps_ordinary_requests_readable():
    assert '"GET /api/v1/.env HTTP/1.1" 200' in _logged("/api/v1/.env")
    assert "/api/v1/products?q=rice&limit=10" in _logged("/api/v1/products?q=rice&limit=10")


@pytest.mark.asyncio
async def test_failed_query_logs_neither_the_secret_link_nor_the_values(client, caplog, monkeypatch):
    from sqlalchemy.exc import OperationalError

    ac, _ = client

    async def boom(*args, **kwargs):
        raise OperationalError("select 1 where token = ?", ("SECRETVALUE",), Exception("down"), hide_parameters=True)

    monkeypatch.setattr("sqlalchemy.ext.asyncio.AsyncSession.execute", boom)
    with caplog.at_level(logging.ERROR, logger="ribdigi.http"):
        r = await ac.get("/api/v1/public/menu/SECRETVALUE")
    assert r.status_code == 500
    assert any(rec.name == "ribdigi.http" for rec in caplog.records)
    assert not any("SECRETVALUE" in rec.getMessage() for rec in caplog.records)


def test_database_engine_hides_query_values_in_errors():
    from app import db

    assert db.engine.sync_engine.hide_parameters is True
    for url in ("sqlite+aiosqlite:///x.db", "postgresql+asyncpg://u:p@h/d"):
        assert db._engine_kwargs(url)["hide_parameters"] is True


def test_refused_requests_and_events_hide_secret_links_too():
    path = "/api/v1/public/menu/SECRETVALUE"
    assert "SECRETVALUE" not in path_for_log({}, path)


@pytest.mark.asyncio
async def test_security_event_hides_secrets_in_the_address_and_query(client, db_session):
    ac, _ = client
    await ac.get("/api/v1/public/menu/SECRETVALUE?preview_token=SECRETVALUE&q=<script>x</script>")
    [event] = await _events(db_session, "xss")
    assert "SECRETVALUE" not in f"{event.endpoint} {event.details}"


# --- clone credentials must not be copied into the image ----------------------------------------
def test_backend_image_context_leaves_out_git_config():
    lines = (Path(__file__).resolve().parents[2] / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert ".git/config" in lines
    for needed_by_build_stamp in (".git", ".git/HEAD", ".git/refs", ".git/packed-refs"):
        assert needed_by_build_stamp not in lines


def test_pdf_reader_has_the_memory_exhaustion_fix():
    """CVE-2026-150312: fixed in pypdf 7.2.0. Uploaded receipts are read with it."""
    import pypdf

    assert tuple(int(x) for x in pypdf.__version__.split(".")[:2]) >= (7, 2)
