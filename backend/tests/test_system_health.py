"""A company's system health: who may see it, what it may reveal, and no invented statuses."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import health as health_svc
from app import models as m
from app import server_monitor, system_health
from tests.conftest import auth_headers

STATES = {"operational", "degraded", "unavailable", "unknown"}


@pytest.fixture(autouse=True)
def _fresh():
    system_health.forget_cached()
    yield
    system_health.forget_cached()


async def _health(api, email="admin@alpha.example.com"):
    return await api.get("/api/v1/system-health", headers=await auth_headers(api, email=email, tenant_slug="alpha"))


async def _by_key(api) -> dict:
    res = await _health(api)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    return {row["key"]: row for row in data["services"] + data["company"]}


@pytest.mark.asyncio
async def test_only_an_administrator_sees_it(client, seeded):
    api = client[0]
    assert (await _health(api, "cashier@alpha.example.com")).status_code == 403
    assert (await api.get("/api/v1/system-health")).status_code == 401


@pytest.mark.asyncio
async def test_an_empty_company_gets_unknown_rather_than_a_guess(client, seeded):
    rows = await _by_key(client[0])
    assert {row["status"] for row in rows.values()} <= STATES
    assert rows["api"]["status"] == rows["database"]["status"] == "operational"
    for key in ("backup", "tills", "printers"):
        assert rows[key]["status"] == "unknown", rows[key]


@pytest.mark.asyncio
async def test_a_dead_shared_service_shows_without_its_details(client, seeded, monkeypatch):
    async def redis():
        return {"status": "error", "error": "ConnectionError redis://:hunter2@10.0.0.9", "required": True}

    async def broker():
        return {"status": "skipped", "reason": "CELERY_ENABLED=false"}

    async def worker():
        return {"status": "error", "workers": 0}

    monkeypatch.setattr(health_svc, "check_redis", redis)
    monkeypatch.setattr(health_svc, "check_celery_broker", broker)
    monkeypatch.setattr(server_monitor, "_worker_stats", worker)
    rows = await _by_key(client[0])
    assert (rows["redis"]["status"], rows["queue"]["status"], rows["worker"]["status"]) == (
        "unavailable", "unknown", "unavailable",
    )
    assert "hunter2" not in str(rows) and "10.0.0.9" not in str(rows)


@pytest.mark.asyncio
async def test_backup_printers_and_tills_are_this_companys_own(client, seeded, db_session):
    mine, other = seeded["t1"].id, seeded["t2"].id
    now = datetime.utcnow()
    agent = m.PrintAgent(tenant_id=mine, label="Front", last_seen_at=now - timedelta(hours=2))
    db_session.add(agent)
    await db_session.flush()
    counter = m.Printer(tenant_id=mine, name="Counter", connection_type="print_agent", agent_id=agent.id)
    window = m.Printer(tenant_id=mine, name="Office", connection_type="browser_dialog")
    db_session.add_all([
        counter,
        window,
        m.Printer(tenant_id=other, name="Beta secret printer", connection_type="network"),
        m.BackupJob(tenant_id=mine, status="failed", created_at=now),
        m.BackupJob(tenant_id=other, status="completed", created_at=now),
        m.PosDevice(tenant_id=mine, device_id="till-1", selling_online=False, pending_queue_count=3, last_seen_at=now),
    ])
    await db_session.commit()
    rows = await _by_key(client[0])
    assert rows["backup"]["status"] == "unavailable"
    assert rows[f"printer:{counter.id}"]["status"] == "unavailable"
    assert rows[f"printer:{window.id}"]["status"] == "unknown"
    assert rows["tills"]["status"] == "degraded" and "3 sale(s)" in rows["tills"]["detail"]
    assert "Beta secret printer" not in str(rows)

    agent.last_seen_at = now
    db_session.add(m.PrintJob(
        tenant_id=mine, printer_id=counter.id, source_type="test", purpose="customer_receipt",
        status="printed", idempotency_key="k-1",
    ))
    await db_session.commit()
    assert (await _by_key(client[0]))[f"printer:{counter.id}"]["status"] == "operational"
