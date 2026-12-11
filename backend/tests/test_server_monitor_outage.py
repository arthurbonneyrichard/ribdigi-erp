"""The monitor must see an outage, and must not cry wolf over one missed reading."""

from __future__ import annotations

import httpx
import pytest

from app import server_monitor as svc

SITE = "https://erp.example.com"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setenv("RIBDIGI_MONITOR_NO_REDIS", "1")
    monkeypatch.setattr("app.server_monitor.settings.MONITOR_PUBLIC_URL", SITE)
    monkeypatch.setattr(svc, "WEB_RETRY_SECONDS", 0)
    svc.reset_for_tests()
    yield
    svc.reset_for_tests()


def _serve(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )


def _web(result):
    return next(c for c in svc.build_checks({"web": result}) if c["key"] == "web")


@pytest.mark.asyncio
async def test_healthy_site_and_api_are_ok(monkeypatch):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200)

    _serve(monkeypatch, handler)
    result = await svc._web_check()
    assert result["status"] == "ok"
    assert sorted(seen) == [SITE, f"{SITE}/api/v1/health"]
    assert _web(result)["status"] == "ok"


@pytest.mark.asyncio
async def test_proxy_404_means_the_site_is_down(monkeypatch):
    # What Traefik's catch-all answers while the app containers are missing.
    _serve(monkeypatch, lambda request: httpx.Response(404))
    result = await svc._web_check()
    check = _web(result)
    assert check["status"] == "critical" and check["value"] == "HTTP 404"
    point = svc.compact({"web": result, "checks": [check]})
    assert point["web"] is None and point["web_error"] == 404 and point["up"] is False


@pytest.mark.asyncio
async def test_api_down_is_caught_while_the_website_answers(monkeypatch):
    _serve(
        monkeypatch,
        lambda request: httpx.Response(502 if request.url.path.startswith("/api/") else 200),
    )
    result = await svc._web_check()
    assert result["status"] == "error"
    assert result["url"] == f"{SITE}/api/v1/health"


@pytest.mark.asyncio
async def test_one_failed_try_is_not_an_outage(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) <= 2:  # the whole first try (site and API) fails
            raise httpx.ConnectTimeout("slow", request=request)
        return httpx.Response(200)

    _serve(monkeypatch, handler)
    assert (await svc._web_check())["status"] == "ok"


@pytest.mark.asyncio
async def test_a_real_failure_says_why(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    _serve(monkeypatch, handler)
    result = await svc._web_check()
    assert _web(result)["value"] == "unreachable (ConnectError)"
    assert svc.compact({"web": result})["web_error"] == "ConnectError"


@pytest.mark.asyncio
async def test_workers_alert_needs_two_readings_in_a_row():
    assert await svc._failed_last_reading("workers") is False
    assert await svc._failed_last_reading("workers") is True
    await svc._forget_failure("workers")
    assert await svc._failed_last_reading("workers") is False


@pytest.mark.asyncio
async def test_one_missed_worker_ping_sends_nothing(client):
    from app import db as db_mod

    def reading(status):
        check = svc._check("workers", "Background workers", status, "not answering")
        return {"at": "2026-12-10T00:00:00+00:00", "source": "worker", "checks": [check]}

    async with db_mod.SessionLocal() as db:
        assert await svc.evaluate_alerts(db, reading("critical")) == []
        assert await svc.evaluate_alerts(db, reading("ok")) == []
        assert await svc.evaluate_alerts(db, reading("critical")) == []  # not in a row
        fired = await svc.evaluate_alerts(db, reading("critical"))
    assert [(e["kind"], e["key"]) for e in fired] == [("alert", "workers")]
