"""The company error log: who may add to it, who may read it, and what ends up in it."""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app import error_log
from app import models as m
from app.main import app
from app.pos_lock import till_only_path_allowed
from tests.conftest import auth_headers


@pytest_asyncio.fixture
async def api(client):
    return client[0]


def _report(**extra) -> dict:
    return {
        "kind": "network",
        "severity": "critical",
        "title": "SERVER UNREACHABLE",
        "message": "The server did not respond.",
        **extra,
    }


async def _admin(client):
    return await auth_headers(client, email="admin@alpha.example.com", tenant_slug="alpha")


async def _cashier(client):
    return await auth_headers(client, email="cashier@alpha.example.com", tenant_slug="alpha")


async def _add(client, headers, *reports):
    return await client.post("/api/v1/error-reports", headers=headers, json={"reports": list(reports)})


async def _listed(client, headers, query=""):
    res = await client.get(f"/api/v1/error-reports{query}", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["data"]


@pytest.mark.asyncio
async def test_a_cashier_adds_and_only_an_administrator_reads(api, seeded):
    cashier = await _cashier(api)
    assert (await _add(api, cashier, _report())).status_code == 200
    assert (await api.get("/api/v1/error-reports", headers=cashier)).status_code == 403
    assert (await api.get("/api/v1/error-reports/stats", headers=cashier)).status_code == 403
    rows = await _listed(api, await _admin(api))
    assert [(r["category"], r["occurrences"], r["user_name"]) for r in rows] == [("network", 1, "Alpha Cashier")]


@pytest.mark.asyncio
async def test_repeats_count_on_one_row_and_paths_keep_no_ids_or_queries(api, seeded):
    cashier = await _cashier(api)
    first = _report(
        kind="request", severity="error", title="CHECK THE DETAILS", method="POST", status_code=422,
        path="/sales/invoices/5f0c1c2e-1111-2222-3333-444455556666/post?token=secret",
    )
    second = {**first, "path": "/sales/invoices/9a0c1c2e-1111-2222-3333-444455556666/post"}
    await _add(api, cashier, first)
    await _add(api, cashier, second, second)
    (row,) = await _listed(api, await _admin(api))
    assert row["occurrences"] == 3
    assert row["path"] == "/sales/invoices/:id/post"
    assert row["module"] == "Sales"
    assert row["category"] == "validation"


@pytest.mark.asyncio
async def test_resolve_reopen_filters_and_a_new_row_after_resolution(api, seeded):
    cashier, admin = await _cashier(api), await _admin(api)
    await _add(api, cashier, _report(kind="printer", severity="error", title="PRINTING FAILED"))
    (row,) = await _listed(api, admin, "?category=printer")
    done = await api.post(f"/api/v1/error-reports/{row['id']}/resolve", headers=admin, json={"note": "New cable"})
    assert done.status_code == 200, done.text
    assert await _listed(api, admin) == []
    (closed,) = await _listed(api, admin, "?state=resolved")
    assert closed["resolution_note"] == "New cable" and closed["resolved_by_name"] == "Alpha Admin"
    await _add(api, cashier, _report(kind="printer", severity="error", title="PRINTING FAILED"))
    assert len(await _listed(api, admin, "?state=all")) == 2
    assert (await api.post(f"/api/v1/error-reports/{row['id']}/reopen", headers=admin)).status_code == 200
    assert len(await _listed(api, admin)) == 2
    stats = (await api.get("/api/v1/error-reports/stats", headers=admin)).json()["data"]
    assert stats["open"] == 2 and stats["open_by_category"] == {"printer": 2}


@pytest.mark.asyncio
async def test_another_company_sees_and_touches_nothing(api, seeded, db_session):
    other = m.ErrorReport(
        tenant_id=seeded["t2"].id, fingerprint="x" * 64, source="device", category="network",
        severity="error", title="BETA ONLY", reference="beta-ref-1",
    )
    db_session.add(other)
    await db_session.commit()
    admin = await _admin(api)
    assert await _listed(api, admin, "?state=all") == []
    assert await _listed(api, admin, "?reference=beta-ref-1") == []
    for action, body in (("resolve", {}), ("reopen", None)):
        res = await api.post(f"/api/v1/error-reports/{other.id}/{action}", headers=admin, json=body)
        assert res.status_code == 404, res.text


@pytest.mark.asyncio
async def test_bad_input_is_refused_and_the_body_cannot_choose_the_company(api, seeded):
    cashier, admin = await _cashier(api), await _admin(api)
    assert (await _add(api, cashier, _report(tenant_id=seeded["t2"].id))).status_code == 422
    assert (await _add(api, cashier, _report(message="x" * 601))).status_code == 422
    assert (await _add(api, cashier, *[_report()] * 21)).status_code == 422
    assert (await api.post("/api/v1/error-reports", json={"reports": [_report()]})).status_code == 401
    for query in ("?state=nope", "?category=!!!", "?severity=", "?limit=0", "?reference=a%20b"):
        assert (await api.get(f"/api/v1/error-reports{query}", headers=admin)).status_code == 422, query
    assert (await api.post("/api/v1/error-reports/not-a-uuid/reopen", headers=admin)).status_code == 422


@pytest.mark.asyncio
async def test_reporting_is_not_written_to_the_audit_trail(api, seeded, db_session):
    await _add(api, await _cashier(api), _report())
    paths = [
        (row.details or {}).get("path")
        for row in (await db_session.execute(select(m.AuditLog))).scalars()
    ]
    assert "/api/v1/error-reports" not in paths


@pytest.mark.asyncio
async def test_a_database_failure_is_logged_without_its_details_and_counted_once(api, seeded, monkeypatch):
    cashier, admin = await _cashier(api), await _admin(api)

    async def broken(*_args, **_kwargs):
        raise OperationalError("SELECT secret_column FROM somewhere", {}, Exception("password=hunter2"))

    monkeypatch.setattr(error_log, "list_reports", broken)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as quiet:
        failed = await quiet.get("/api/v1/error-reports", headers=admin)
    assert failed.status_code == 500
    reference = failed.json()["request_id"]
    monkeypatch.undo()
    # The device that saw it reports the same reference.
    await _add(api, cashier, _report(
        kind="request", severity="error", title="SERVER PROBLEM", method="GET",
        path="/error-reports", status_code=500, reference=reference, device_id="till-1",
    ))
    (row,) = await _listed(api, admin, f"?reference={reference}")
    assert (row["source"], row["category"], row["diagnostic"]) == ("server", "database", "OperationalError")
    assert row["occurrences"] == 1 and row["device_id"] == "till-1"
    assert "hunter2" not in str(row) and "secret_column" not in str(row)


@pytest.mark.asyncio
async def test_a_failure_to_log_never_changes_the_answer(api, seeded, monkeypatch):
    admin = await _admin(api)

    async def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(error_log, "list_reports", broken)
    monkeypatch.setattr(error_log, "record", broken)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as quiet:
        failed = await quiet.get("/api/v1/error-reports", headers=admin)
    assert failed.status_code == 500
    assert failed.json()["detail"] == "The server could not complete this request."


@pytest.mark.asyncio
async def test_the_open_list_has_a_ceiling_but_still_counts_repeats(api, seeded, monkeypatch):
    monkeypatch.setattr(error_log, "OPEN_LIMIT", 1)
    cashier = await _cashier(api)
    await _add(api, cashier, _report())
    second = await _add(api, cashier, _report(kind="printer", title="PRINTING FAILED"), _report())
    assert second.json()["data"]["accepted"] == 1
    (row,) = await _listed(api, await _admin(api))
    assert row["occurrences"] == 2


def test_a_till_only_sign_in_may_add_but_not_read():
    assert till_only_path_allowed("POST", "/api/v1/error-reports")
    assert not till_only_path_allowed("GET", "/api/v1/error-reports")
    assert not till_only_path_allowed("POST", "/api/v1/error-reports/abc/resolve")
