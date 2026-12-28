"""CRM: lead pipeline, interactions, follow-ups, conversion, scope, isolation, automation trigger."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
import pytest_asyncio

from app import automation as automation_svc
from app import models as m
from app.security import hash_password, permissions_for_role
from tests.conftest import auth_headers, set_tenant_industry

L = "/api/v1/crm/leads"


@pytest_asyncio.fixture(autouse=True)
async def _wholesale_companies(db_session, seeded):
    """Leads and follow-ups belong to wholesale (businesses that sell by quotation). The test companies are wholesalers."""
    for key in ("t1", "t2"):
        await set_tenant_industry(db_session, seeded[key], "wholesale")


async def _admin(ac):
    return await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")


async def _lead(ac, h, name="Ama Traders", **extra):
    r = await ac.post(L, headers=h, json={"name": name, "phone": "+233241234567", "expected_value": 1500, **extra})
    assert r.status_code == 200, r.text
    return r.json()["data"]


@pytest.mark.asyncio
async def test_lead_validation_and_permissions(client):
    ac, seed = client
    h = await _admin(ac)
    assert (await ac.post(L, headers=h, json={"name": "!!!"})).status_code == 400
    assert (await ac.post(L, headers=h, json={"name": "Ok", "phone": "123"})).status_code == 422
    assert (await ac.post(L, headers=h, json={"name": "Ok", "email": "nope"})).status_code == 422
    assert (await ac.post(L, headers=h, json={"name": "Ok", "expected_value": -1})).status_code == 422
    assert (await ac.post(L, headers=h, json={"name": "Ok", "source": "x"})).status_code == 422
    assert (await ac.post(L, headers=h, json={"name": "Ok", "status": "won"})).status_code == 422  # not settable on create
    assert (await ac.post(L, headers=h, json={"name": "Ok", "owner_id": "00000000-0000-4000-8000-000000000000"})).status_code == 404
    assert (await ac.post(L, headers=h, json={"name": "Ok", "next_follow_up": "01/02/2024"})).status_code == 422
    assert (await ac.get(f"{L}/not-a-uuid", headers=h)).status_code == 422
    good = await _lead(ac, h)
    assert good["status"] == "new" and good["owner_id"] == seed["admin1"].id


@pytest.mark.asyncio
async def test_pipeline_interactions_and_follow_ups(client):
    ac, seed = client
    h = await _admin(ac)
    lead = await _lead(ac, h)
    lid = lead["id"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    # A real contact moves it to contacted and can set the next follow-up.
    log = await ac.post("/api/v1/crm/interactions", headers=h,
                        json={"lead_id": lid, "kind": "call", "summary": "Asked for wholesale prices", "follow_up_date": yesterday})
    assert log.status_code == 200, log.text
    got = (await ac.get(f"{L}/{lid}", headers=h)).json()["data"]
    assert got["status"] == "contacted" and got["next_follow_up"] == yesterday and got["follow_up_overdue"] is True
    due = (await ac.get("/api/v1/crm/follow-ups", headers=h)).json()["data"]
    assert due["overdue"] == 1 and due["items"][0]["id"] == lid
    hist = (await ac.get(f"/api/v1/crm/interactions?lead_id={lid}", headers=h)).json()["data"]
    assert [x["kind"] for x in hist] == ["call"]
    # Bad interaction bodies.
    bad = {"kind": "call", "summary": "Fine summary"}
    assert (await ac.post("/api/v1/crm/interactions", headers=h, json=bad)).status_code == 422          # neither id
    assert (await ac.post("/api/v1/crm/interactions", headers=h, json={**bad, "lead_id": lid, "customer_id": seed["party1"].id})).status_code == 422
    assert (await ac.post("/api/v1/crm/interactions", headers=h, json={"lead_id": lid, "kind": "call", "summary": "!!"})).status_code == 400
    assert (await ac.post("/api/v1/crm/interactions", headers=h, json={"lead_id": lid, "kind": "fax", "summary": "Fine summary"})).status_code == 422

    # Stages, lost needs a reason, reopening clears it.
    assert (await ac.patch(f"{L}/{lid}", headers=h, json={"status": "qualified"})).json()["data"]["status"] == "qualified"
    assert (await ac.patch(f"{L}/{lid}", headers=h, json={"status": "lost"})).status_code == 422
    lost = await ac.patch(f"{L}/{lid}", headers=h, json={"status": "lost", "lost_reason": "Went with a competitor"})
    assert lost.json()["data"]["lost_reason"] == "Went with a competitor" and lost.json()["data"]["next_follow_up"] is None
    assert (await ac.post(f"{L}/{lid}/convert", headers=h)).status_code == 409  # reopen first
    assert (await ac.patch(f"{L}/{lid}", headers=h, json={"status": "proposal"})).json()["data"]["lost_reason"] is None

    # Convert creates a real customer, links it, and locks the lead.
    conv = await ac.post(f"{L}/{lid}/convert", headers=h)
    assert conv.status_code == 200, conv.text
    cid = conv.json()["data"]["customer_id"]
    cust = await ac.get(f"/api/v1/customers/{cid}", headers=h)
    assert cust.status_code == 200 and cust.json()["data"]["name"] == "Ama Traders"
    assert (await ac.post(f"{L}/{lid}/convert", headers=h)).status_code == 409
    assert (await ac.patch(f"{L}/{lid}", headers=h, json={"notes": "late edit"})).status_code == 409
    # Contacts can now be logged against the customer, but follow-up dates are for leads.
    ok = await ac.post("/api/v1/crm/interactions", headers=h, json={"customer_id": cid, "kind": "visit", "summary": "Delivered samples"})
    assert ok.status_code == 200, ok.text
    assert (await ac.post("/api/v1/crm/interactions", headers=h, json={"customer_id": cid, "kind": "call", "summary": "Check in", "follow_up_date": yesterday})).status_code == 422
    assert len((await ac.get(f"/api/v1/crm/interactions?customer_id={cid}", headers=h)).json()["data"]) == 1

    # A second lead + the pipeline roll-up.
    await _lead(ac, h, name="Kofi Stores", expected_value=500)
    pipe = (await ac.get("/api/v1/crm/pipeline", headers=h)).json()["data"]
    by = {s["status"]: s for s in pipe["stages"]}
    assert by["won"]["count"] == 1 and by["new"]["count"] == 1 and by["new"]["value"] == 500
    assert pipe["open_count"] == 1 and pipe["open_value"] == 500 and pipe["win_rate_pct"] == 100.0
    assert [x["name"] for x in (await ac.get(f"{L}?status=open&q=kofi", headers=h)).json()["data"]] == ["Kofi Stores"]


@pytest.mark.asyncio
async def test_scope_and_company_isolation(client, db_session):
    ac, seed = client
    h = await _admin(ac)
    lead = await _lead(ac, h)
    # A cashier (own-record scope) cannot see or touch the admin's lead.
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(L, headers=cashier)).json()["data"] == []
    assert (await ac.get(f"{L}/{lead['id']}", headers=cashier)).status_code == 404
    assert (await ac.patch(f"{L}/{lead['id']}", headers=cashier, json={"notes": "mine now"})).status_code == 403  # no sales write
    db_session.add(m.User(tenant_id=seed["t1"].id, email="officer@alpha.example.com", full_name="Sales Officer",
                          password_hash=hash_password("SecurePass123!"), role="sales_officer", email_verified=True,
                          permissions=permissions_for_role("sales_officer"), totp_enabled=False))
    await db_session.commit()
    officer = await auth_headers(ac, email="officer@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(L, headers=officer)).json()["data"] == []
    assert (await ac.patch(f"{L}/{lead['id']}", headers=officer, json={"notes": "mine now"})).status_code == 404
    assert (await ac.post("/api/v1/crm/interactions", headers=officer, json={"lead_id": lead["id"], "kind": "note", "summary": "snoop"})).status_code == 404
    own = await _lead(ac, officer, name="Officer Lead")
    assert [x["id"] for x in (await ac.get(L, headers=officer)).json()["data"]] == [own["id"]]
    # Another company sees nothing.
    db_session.add(m.User(tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
                          password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
                          permissions=permissions_for_role("company_admin"), totp_enabled=False))
    await db_session.commit()
    other = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")
    assert (await ac.get(L, headers=other)).json()["data"] == []
    assert (await ac.get(f"{L}/{lead['id']}", headers=other)).status_code == 404
    assert (await ac.post(f"{L}/{lead['id']}/convert", headers=other)).status_code == 404
    assert (await ac.get(f"/api/v1/crm/interactions?customer_id={seed['party1'].id}", headers=other)).status_code == 404
    assert (await ac.get("/api/v1/crm/pipeline", headers=other)).json()["data"]["open_count"] == 0


@pytest.mark.asyncio
async def test_follow_up_automation_rule(client, db_session):
    ac, seed = client
    h = await _admin(ac)
    await _lead(ac, h, next_follow_up=(date.today() - timedelta(days=2)).isoformat())
    await _lead(ac, h, name="Later Co", next_follow_up=(date.today() + timedelta(days=9)).isoformat())
    rule = await ac.post("/api/v1/automation/rules", headers=h,
                         json={"name": "Follow up leads", "trigger": "crm_followups_due", "recipient_roles": ["company_admin"]})
    assert rule.status_code == 200, rule.text
    res = (await ac.post(f"/api/v1/automation/rules/{rule.json()['data']['id']}/run", headers=h)).json()["data"]
    assert res["status"] == "notified" and res["matched_count"] == 1 and "Ama Traders" in res["summary"]
    assert "crm_followups_due" in automation_svc.TRIGGERS


@pytest.mark.asyncio
@pytest.mark.parametrize("industry", ["retail", "pharmacy", "restaurant", "hotel", "bakery", "fmcg", "gym", "hrm"])
async def test_other_business_types_cannot_use_leads(client, db_session, industry):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], industry)
    h = await _admin(ac)
    for call in (ac.get(L, headers=h), ac.get("/api/v1/crm/follow-ups", headers=h), ac.post(L, headers=h, json={"name": "Ama Traders"})):
        r = await call
        assert r.status_code == 403 and r.json()["detail"]["code"] == "FEATURE_NOT_FOR_INDUSTRY", (industry, r.text)
