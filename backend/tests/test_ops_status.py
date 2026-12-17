"""Job outcomes and failing connections on the platform health page: counts only."""

from __future__ import annotations

from datetime import datetime

import pytest

from app import jobs as jobs_svc
from app import models as m
from app import ops_status
from app import server_monitor
from tests.conftest import auth_headers, platform_owner_headers


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setenv("RIBDIGI_MONITOR_NO_REDIS", "1")
    monkeypatch.setattr("app.server_monitor.settings.MONITOR_PUBLIC_URL", "")
    monkeypatch.setattr("app.server_monitor.settings.FRONTEND_URL", "")
    server_monitor.reset_for_tests()
    yield
    server_monitor.reset_for_tests()


def test_every_job_records_its_outcome():
    for name, handler in jobs_svc.JOB_HANDLERS.items():
        assert handler.__tracked_job__ == name
        # The Celery tasks call the module attribute, so that must be the recording one too.
        assert getattr(jobs_svc, handler.__name__) is handler


@pytest.mark.asyncio
async def test_failures_are_counted_and_cleared_by_a_good_run():
    outcomes = [
        {"results": [{"tenant_id": "a", "ok": True}, {"tenant_id": "secret-tenant", "ok": False}]},
        {"ok": False, "error": "job_failed"},
        RuntimeError("password=hunter2"),
    ]

    async def job():
        item = outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    run = ops_status.tracked("demo_job", job)
    await run()
    [row] = await ops_status.job_report()
    assert row["failures_in_a_row"] == 1 and row["failed_companies"] == 1
    assert ops_status.checks([row], None)[0][2] == "warn"
    await run()
    with pytest.raises(RuntimeError):
        await run()
    [row] = await ops_status.job_report()
    assert row["failures_in_a_row"] == 3
    assert ops_status.checks([row], None)[0][2] == "critical"
    assert "hunter2" not in str(row) and "secret-tenant" not in str(row)

    outcomes.append({"results": [{"tenant_id": "a", "ok": True}]})
    await run()
    [row] = await ops_status.job_report()
    assert row["failures_in_a_row"] == 0 and row["last_failure_at"]


@pytest.mark.asyncio
async def test_owner_sees_connection_counts_without_addresses_or_errors(client, db_session):
    ac, seed = client
    tenant_id = seed["t1"].id
    endpoint = m.WebhookEndpoint(tenant_id=tenant_id, url="https://hooks.example.com/private-path",
                                 events=[], secret_enc="sealed-secret")
    db_session.add(endpoint)
    await db_session.flush()
    for status in ("failed", "pending_retry", "delivered"):
        db_session.add(m.WebhookDelivery(
            tenant_id=tenant_id, webhook_id=endpoint.id, event="sale.created", payload={"amount": 98765},
            status=status, error="token=abc123", created_at=datetime.utcnow()))
    account = m.Account(tenant_id=tenant_id, code="1099", name="Feed", account_type="asset")
    db_session.add(account)
    await db_session.flush()
    db_session.add(m.BankAccountConnection(
        tenant_id=tenant_id, account_id=account.id, provider="http_json",
        feed_url="https://bank.example.com/feed", last_sync_status="error", last_sync_error="token=abc123"))
    await db_session.commit()
    await ops_status.record_job("sync_bank_feeds", failed=True, companies=1)

    owner = await platform_owner_headers(ac, seed)
    res = await ac.get("/api/v1/platform/monitor", headers=owner)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    counts = {i["key"]: (i["count"], i["companies"]) for i in data["connections"]["items"]}
    assert counts["webhooks"] == (2, 1) and counts["bank_feeds"] == (1, 1), counts
    assert data["jobs"][0]["name"] == "sync_bank_feeds"
    by_key = {c["key"]: c["status"] for c in data["checks"]}
    assert by_key["connections"] == "warn" and by_key["jobs"] == "warn"
    for secret in ("private-path", "bank.example.com", "abc123", "sealed-secret", "98765", tenant_id):
        assert secret not in res.text, secret

    tenant = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/platform/monitor", headers=tenant)).status_code == 403
