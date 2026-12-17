"""Field marketer management: the full working day, isolation, access limits and location privacy."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import backup, field_jobs
from app import models as m
from app.rbac import VALID_ROLES, permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers

API = "/api/v1"
OWNER = f"{API}/platform/field-marketing"
FIELD = f"{API}/field"
PASSWORD = "SecurePass123!"
ACCRA = {"latitude": 5.6037, "longitude": -0.1870, "accuracy_m": 12}
KUMASI = {"latitude": 6.6885, "longitude": -1.6244, "accuracy_m": 15}


def now_iso(**delta) -> str:
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def data(response, status: int = 200):
    assert response.status_code == status, f"{response.request.method} {response.request.url.path}: {response.status_code} {response.text}"
    return response.json()["data"]


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _house(db) -> m.Tenant:
    house = m.Tenant(slug="platform", company_name="Ribdigi House", status="active", industry="retail", package_code="enterprise")
    db.add(house)
    await db.flush()
    db.add(
        m.User(
            tenant_id=house.id,
            email="owner@ribdigi.example.com",
            full_name="Software Owner",
            password_hash=hash_password(PASSWORD),
            role="platform_owner",
            permissions=permissions_for_role("platform_owner"),
            email_verified=True,
        )
    )
    await db.commit()
    return house


async def _staff_login(ac, username: str, password: str = PASSWORD):
    return await ac.post(f"{API}/auth/staff-login", json={"login": username, "password": password})


async def _marketer(ac, owner, username: str, name: str, **extra) -> tuple[dict, dict]:
    made = data(
        await ac.post(f"{OWNER}/marketers", headers=owner, json={"full_name": name, "email": f"{username}@ribdigi.example.com", "username": username, "password": PASSWORD, **extra})
    )
    body = data(await _staff_login(ac, username))
    return made, {"Authorization": f"Bearer {body['access_token']}", "X-Tenant-ID": body["user"]["tenant_id"]}


async def _open_all_hours(ac, owner):
    current = data(await ac.get(f"{OWNER}/settings", headers=owner))
    current.update(timezone="UTC", work_start="00:00", work_end="23:59", work_days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"], short_visit_minutes=0)
    allowed = ("timezone", "work_start", "work_end", "work_days", "tracking_enabled", "far_distance_m", "rough_accuracy_m", "short_visit_minutes", "ping_retention_days", "location_retention_days", "report_required_before_check_in")
    data(await ac.put(f"{OWNER}/settings", headers=owner, json={k: current[k] for k in allowed}))


@pytest.fixture
async def world(client, db_session):
    ac, seed = client
    house = await _house(db_session)
    owner = await auth_headers(ac, email="owner@ribdigi.example.com", tenant_slug="platform")
    await _open_all_hours(ac, owner)
    return ac, seed, house, owner


SHOP = {
    "business_name": "Adom Supermarket",
    "category": "Supermarket",
    "industry": "retail",
    "business_size": "medium",
    "location": "Osu",
    "digital_address": "GA-183-9022",
    "physical_address": "14 Oxford Street, Osu",
    "region": "Greater Accra",
    "district": "Korle Klottey",
    "contact_name": "Ama Mensah",
    "contact_position": "Manager",
    "phone": "0244123456",
    "whatsapp": "0244123456",
    "email": "ama@adom.example.com",
    "website": "https://adom.example.com",
    "erp_interest": "retail",
    "interested_in": "Point of sale and stock",
    "branch_count": 2,
    "current_software": "Exercise books",
    "challenges": "Stock goes missing",
    "requirements": "Two tills",
    "potential": "high",
    "potential_value": 4500,
    "source": "field_visit",
    "priority": "high",
}


@pytest.mark.asyncio
async def test_full_field_day_from_account_to_attributed_customer(world, db_session):
    ac, seed, house, owner = world

    # 1-3: the owner creates a marketer, who signs in with their own credentials.
    territory = data(await ac.post(f"{OWNER}/territories", headers=owner, json={"name": "Accra East", "regions": ["Greater Accra"], "districts": ["Korle Klottey"]}))
    kofi, me = await _marketer(ac, owner, "kofi.field", "Kofi Boateng", phone="0200000001", territory_ids=[territory["id"]])
    assert kofi["code"] == "FM-001" and kofi["territories"] == ["Accra East"]
    assert data(await ac.get(f"{API}/me", headers=me))["role"] == "field_marketer"
    data(await ac.post(f"{OWNER}/targets", headers=owner, json={"user_ids": [kofi["user_id"]], "metric": "visits", "period": "daily", "value": 4}))
    data(await ac.post(f"{OWNER}/targets", headers=owner, json={"user_ids": [kofi["user_id"]], "metric": "conversions", "period": "monthly", "value": 2}))

    # 4-5: no work check-in before the location notice is accepted.
    refused = await ac.post(f"{FIELD}/attendance/check-in", headers=me, json={"location": ACCRA})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "NOTICE_REQUIRED"
    state = data(await ac.post(f"{FIELD}/notice", headers=me, json=None))
    assert state["notice_accepted"] and not state["consented"] and not state["active"]
    off_duty = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso()}]}))
    assert off_duty["accepted"] == 0
    data(await ac.post(f"{FIELD}/sharing", headers=me, json={"enabled": True}))
    still_off = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso()}]}))
    assert still_off["accepted"] == 0 and "check in" in still_off["reason"]
    shift = data(await ac.post(f"{FIELD}/attendance/check-in", headers=me, json={"location": ACCRA}))
    assert shift["flags"] == [] and shift["in_location"]["accuracy_m"] == 12

    # 6-8: register a business during a visit, with position and time recorded.
    lead = data(await ac.post(f"{FIELD}/prospects", headers=me, json={**SHOP, "coordinates": ACCRA}))
    assert lead["reference"].startswith("LD-") and lead["phone"] == "+233244123456"
    assert lead["assigned_to"] == kofi["user_id"] and lead["territory"] == "Accra East"
    visit = data(await ac.post(f"{FIELD}/visits/check-in", headers=me, json={"prospect_id": lead["id"], "location": ACCRA}))
    assert visit["distance_m"] == 0 and not visit["needs_review"] and visit["checked_in_at"]
    blocked = await ac.post(f"{FIELD}/attendance/check-out", headers=me, json={})
    assert blocked.status_code == 409
    live = data(await ac.get(f"{OWNER}/live", headers=owner))
    person = live["people"][0]
    assert person["attendance"] == "on_duty" and person["sharing"] and person["at_business"] == "Adom Supermarket"
    assert person["location"]["latitude"] == pytest.approx(ACCRA["latitude"])
    shared = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso()}]}))
    assert shared["accepted"] == 1 and shared["sharing"]

    # 9-10: check out with an outcome and a follow-up.
    done = data(
        await ac.post(
            f"{FIELD}/visits/{visit['id']}/check-out",
            headers=me,
            json={"location": ACCRA, "outcome": "follow_up_required", "notes": "Wants a price for two tills", "follow_up_at": now_iso(days=2), "follow_up_note": "Bring a quotation"},
        )
    )
    assert done["outcome"] == "follow_up_required" and done["duration_minutes"] == 0
    detail = data(await ac.get(f"{FIELD}/prospects/{lead['id']}", headers=me))
    assert detail["status"] == "follow_up" and detail["next_follow_up_at"]
    assert detail["tasks"][0]["notes"] == "Bring a quotation"
    demo = data(await ac.post(f"{FIELD}/tasks", headers=me, json={"prospect_id": lead["id"], "kind": "demo", "due_at": now_iso(days=1)}))
    data(await ac.post(f"{FIELD}/tasks/{demo['id']}/done", headers=me, json={"note": "Showed the till; they liked it"}))
    data(await ac.post(f"{FIELD}/prospects/{lead['id']}/interactions", headers=me, json={"kind": "objection", "body": "Price is high", "important": True}))

    # 11: the daily report, counted by the server.
    shift = data(await ac.post(f"{FIELD}/attendance/check-out", headers=me, json={"location": ACCRA}))
    assert shift["closed_by"] == "self" and shift["report_needed"]
    after = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso()}]}))
    assert after["accepted"] == 0
    assert data(await ac.get(f"{OWNER}/live", headers=owner))["people"][0]["location"] is None
    report = data(
        await ac.post(f"{FIELD}/reports", headers=me, json={"challenges": "Traffic", "feedback": "Interested in stock control", "observations": "Many shops use books", "next_day_plan": "Visit Labone"})
    )
    totals = report["totals"]
    assert totals["businesses_visited"] == 1 and totals["new_businesses"] == 1 and totals["demos_conducted"] == 1
    twice = await ac.post(f"{FIELD}/reports", headers=me, json={"challenges": "x", "feedback": "x", "observations": "x", "next_day_plan": "x"})
    assert twice.status_code == 409
    uploaded = data(
        await ac.post(
            f"{FIELD}/attachments",
            headers=me,
            data={"owner_type": "report", "owner_id": report["id"], "kind": "document"},
            files={"file": ("notes.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        )
    )
    unconfirmed = await ac.post(
        f"{FIELD}/attachments",
        headers=me,
        data={"owner_type": "report", "owner_id": report["id"], "kind": "photo"},
        files={"file": ("shop.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
    )
    assert unconfirmed.status_code == 422
    fetched = await ac.get(f"{OWNER}/attachments/{uploaded['id']}", headers=owner)
    assert fetched.status_code == 200 and fetched.headers["content-disposition"].startswith("attachment")

    # 12: the owner asks for a correction, then approves.
    assert (await ac.post(f"{OWNER}/reports/{report['id']}/review", headers=owner, json={"decision": "request_changes"})).status_code == 422
    data(await ac.post(f"{OWNER}/reports/{report['id']}/review", headers=owner, json={"decision": "request_changes", "note": "Say which shops"}))
    again = data(await ac.post(f"{FIELD}/reports", headers=me, json={"challenges": "Traffic", "feedback": "Adom wants stock control", "observations": "Many shops use books", "next_day_plan": "Visit Labone"}))
    assert again["version"] == 2
    approved = data(await ac.post(f"{OWNER}/reports/{report['id']}/review", headers=owner, json={"decision": "approve"}))
    assert approved["status"] == "approved"
    assert [h["action"] for h in approved["history"]] == ["submitted", "changes_requested", "resubmitted", "approved"]
    assert approved["history"][0]["snapshot"]["feedback"] == "Interested in stock control"
    assert (await ac.delete(f"{FIELD}/attachments/{uploaded['id']}", headers=me)).status_code == 409

    # 13-15: performance, then conversion credited to a second marketer, linked to the real company.
    yaw, _them = await _marketer(ac, owner, "yaw.closer", "Yaw Closer")
    assert yaw["code"] == "FM-002"
    claim = await ac.post(f"{FIELD}/prospects/{lead['id']}/status", headers=me, json={"status": "converted"})
    assert claim.status_code == 422
    data(await ac.post(f"{FIELD}/prospects/{lead['id']}/won", headers=me, json={"note": "They paid the deposit"}))
    companies = data(await ac.get(f"{OWNER}/companies?q=alpha", headers=owner))
    assert [c["slug"] for c in companies] == ["alpha"]
    package_before = (await db_session.execute(select(m.Tenant.package_code).where(m.Tenant.slug == "alpha"))).scalar_one()
    converted = data(
        await ac.post(
            f"{OWNER}/prospects/{lead['id']}/convert",
            headers=owner,
            json={"converted_by": yaw["user_id"], "industry": "retail", "package_code": "professional", "billing_interval": "year", "value": 3600, "customer_ref": "alpha"},
        )
    )
    assert converted["status"] == "converted"
    assert converted["conversion"]["registered_by"] == kofi["user_id"]
    assert converted["conversion"]["converted_by"] == yaw["user_id"]
    assert converted["conversion"]["customer_slug"] == "alpha"
    seen = data(await ac.get(f"{FIELD}/prospects/{lead['id']}", headers=me))["conversion"]
    assert "value" not in seen and "customer_slug" not in seen
    company = (await db_session.execute(select(m.Tenant).where(m.Tenant.slug == "alpha"))).scalar_one()
    await db_session.refresh(company)
    assert company.package_code == package_before, "recording a conversion must not touch the subscription"

    performance = data(await ac.get(f"{OWNER}/performance", headers=owner))
    rows = {r["name"]: r for r in performance["rows"]}
    assert rows["Kofi Boateng"]["verified_visits"] == 1 and rows["Kofi Boateng"]["registrations"] == 1
    assert rows["Kofi Boateng"]["conversion_rate"] == 100.0 and rows["Kofi Boateng"]["conversions"] == 0
    assert rows["Yaw Closer"]["conversions"] == 1 and rows["Yaw Closer"]["revenue"] == 3600
    assert rows["Yaw Closer"]["rank"] == 1, "a conversion outranks activity"
    export = await ac.get(f"{OWNER}/performance/export", headers=owner)
    assert export.status_code == 200 and "Yaw Closer" in export.content.decode("utf-8-sig")
    overview = data(await ac.get(f"{OWNER}/overview", headers=owner))
    assert overview["active_marketers"] == 2 and overview["conversions_total"] == 1
    mine = data(await ac.get(f"{FIELD}/dashboard", headers=me))
    assert mine["stats"]["completed_today"] == 1 and mine["stats"]["demos_completed"] == 1
    assert {t["metric"] for t in mine["targets"]} == {"visits", "conversions"}

    notes = data(await ac.get(f"{API}/notifications", headers=me))
    titles = {n["title"] for n in (notes if isinstance(notes, list) else notes["items"])}
    assert {"New daily target", "Report needs corrections", "Report approved", "A lead you registered converted"} <= titles
    assert "Marketer checked in" not in titles

    trail = data(await ac.get(f"{OWNER}/marketers/{kofi['user_id']}/trail", headers=owner))
    assert len(trail["points"]) == 1 and len(trail["visits"]) == 1
    actions = set((await db_session.execute(select(m.AuditLog.action).where(m.AuditLog.tenant_id == house.id))).scalars())
    assert {"marketer_created", "location_trail_viewed", "prospect_converted", "report_approved", "attendance_check_in"} <= actions


@pytest.mark.asyncio
async def test_marketers_cannot_see_each_other_or_anything_else(world):
    ac, seed, house, owner = world
    _a, kofi = await _marketer(ac, owner, "kofi.field", "Kofi Boateng")
    efua_row, efua = await _marketer(ac, owner, "efua.field", "Efua Owusu")
    lead = data(await ac.post(f"{FIELD}/prospects", headers=kofi, json=SHOP))
    task = data(await ac.post(f"{FIELD}/tasks", headers=kofi, json={"prospect_id": lead["id"], "due_at": now_iso(days=1)}))
    data(await ac.post(f"{FIELD}/notice", headers=kofi))
    data(await ac.post(f"{FIELD}/attendance/check-in", headers=kofi, json={"location": ACCRA}))
    visit = data(await ac.post(f"{FIELD}/visits/check-in", headers=kofi, json={"prospect_id": lead["id"], "location": ACCRA}))
    report = data(await ac.post(f"{FIELD}/reports", headers=kofi, json={"challenges": "a1", "feedback": "b1", "observations": "c1", "next_day_plan": "d1"}))
    data(await ac.post(f"{FIELD}/notice", headers=efua))
    data(await ac.post(f"{FIELD}/attendance/check-in", headers=efua, json={}))

    assert data(await ac.get(f"{FIELD}/prospects", headers=efua))["total"] == 0
    assert data(await ac.get(f"{FIELD}/visits", headers=efua)) == []
    assert data(await ac.get(f"{FIELD}/reports", headers=efua)) == []
    assert data(await ac.get(f"{FIELD}/tasks", headers=efua)) == []
    for method, path, body in (
        ("GET", f"{FIELD}/prospects/{lead['id']}", None),
        ("PATCH", f"{FIELD}/prospects/{lead['id']}", {"contact_name": "Me"}),
        ("POST", f"{FIELD}/prospects/{lead['id']}/status", {"status": "interested"}),
        ("POST", f"{FIELD}/tasks/{task['id']}/done", {"note": "done"}),
        ("POST", f"{FIELD}/visits/check-in", {"prospect_id": lead["id"]}),
        ("POST", f"{FIELD}/visits/{visit['id']}/check-out", {"outcome": "other"}),
        ("GET", f"{FIELD}/reports/{report['id']}", None),
    ):
        response = await ac.request(method, path, headers=efua, json=body)
        assert response.status_code == 404, f"{method} {path}: {response.status_code} {response.text}"
    steal = await ac.post(f"{FIELD}/plan", headers=efua, json={"visit_date": datetime.now(timezone.utc).date().isoformat(), "prospect_ids": [lead["id"]]})
    assert steal.status_code == 404

    # Registering the same business says only that it exists.
    duplicate = await ac.post(f"{FIELD}/prospects", headers=efua, json={"business_name": "Another Name", "phone": "+233 24 412 3456"})
    assert duplicate.status_code == 409
    detail = duplicate.json()["detail"]
    assert detail["code"] == "DUPLICATE_PROSPECT" and detail["matches"] == []
    assert "Kofi" not in duplicate.text and "Adom" not in duplicate.text
    by_name = await ac.post(f"{FIELD}/prospects", headers=efua, json={"business_name": "ADOM supermarket", "district": "Korle Klottey"})
    assert by_name.json()["detail"]["code"] == "POSSIBLE_DUPLICATE"
    data(await ac.post(f"{FIELD}/prospects", headers=efua, json={"business_name": "ADOM supermarket", "district": "Korle Klottey", "confirm_not_duplicate": True}))

    # Nothing outside the field screens: tenant business, platform money, staff, other owner tools.
    for method, path in (
        ("GET", "/platform/monitor"),
        ("GET", "/platform/email/status"),
        ("GET", "/jobs"),
        ("POST", "/tenants"),
        ("GET", "/roles"),
        ("GET", "/tenants"),
        ("GET", "/tenants/me"),
        ("GET", "/platform/billing/plans"),
        ("GET", "/platform/staff"),
        ("GET", "/platform/reports"),
        ("GET", "/platform/field-marketing/overview"),
        ("GET", "/platform/field-marketing/live"),
        ("GET", "/platform/field-marketing/prospects"),
        ("GET", "/users"),
        ("GET", "/products"),
        ("GET", "/customers"),
        ("GET", "/sales/invoices"),
        ("GET", "/audit-logs"),
        ("GET", "/backup"),
        ("GET", "/hrm/employees"),
        ("GET", "/dashboard"),
        ("POST", "/ai/chat"),
    ):
        response = await ac.request(method, f"{API}{path}", headers=kofi)
        assert response.status_code == 403, f"{method} {path}: {response.status_code}"

    # Customer companies cannot reach the module or mint the role.
    company_admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    for path in (f"{OWNER}/overview", f"{FIELD}/dashboard"):
        assert (await ac.get(path, headers=company_admin)).status_code == 403
    assert "field_marketer" in VALID_ROLES
    made = await ac.post(f"{API}/users", headers=company_admin, json={"email": "x@alpha.example.com", "full_name": "Sneaky", "password": PASSWORD, "role": "field_marketer"})
    assert made.status_code in (400, 403, 422), made.text
    catalog = (await ac.get(f"{API}/roles", headers=company_admin)).text
    assert "field_marketer" not in catalog
    assert (await ac.get(f"{FIELD}/dashboard", headers=owner)).status_code == 403

    # The generic user screens cannot edit a marketer around the field module's rules.
    around = await ac.patch(f"{API}/users/{efua_row['user_id']}", headers=owner, json={"role": "platform_admin"})
    assert around.status_code in (403, 404, 409), around.text


@pytest.mark.asyncio
async def test_owner_controls_accounts_assignment_and_announcements(world):
    ac, seed, house, owner = world
    kofi_row, kofi = await _marketer(ac, owner, "kofi.field", "Kofi Boateng")
    efua_row, efua = await _marketer(ac, owner, "efua.field", "Efua Owusu")
    taken = await ac.post(f"{OWNER}/marketers", headers=owner, json={"full_name": "Copy", "email": "copy@ribdigi.example.com", "username": "kofi.field", "password": PASSWORD})
    assert taken.status_code == 409

    lead = data(await ac.post(f"{OWNER}/prospects", headers=owner, json={"business_name": "Unity Pharmacy", "industry": "pharmacy", "assigned_to": kofi_row["user_id"]}))
    task = data(await ac.post(f"{FIELD}/tasks", headers=kofi, json={"prospect_id": lead["id"], "due_at": now_iso(days=1)}))
    today = datetime.now(timezone.utc).date().isoformat()
    data(await ac.post(f"{OWNER}/plan", headers=owner, json={"user_id": kofi_row["user_id"], "visit_date": today, "prospect_ids": [lead["id"]]}))
    clash = await ac.post(f"{OWNER}/plan", headers=owner, json={"user_id": efua_row["user_id"], "visit_date": today, "prospect_ids": [lead["id"]]})
    assert clash.status_code == 409, "a lead held by one marketer is not allocated to another without reassigning"

    moved = data(await ac.post(f"{OWNER}/prospects/assign", headers=owner, json={"prospect_ids": [lead["id"]], "to_user_id": efua_row["user_id"], "reason": "Kofi is on leave"}))
    assert moved["moved"] == 1
    assert (await ac.get(f"{FIELD}/prospects/{lead['id']}", headers=kofi)).status_code == 404
    history = data(await ac.get(f"{FIELD}/prospects/{lead['id']}", headers=efua))
    assert any(e["kind"] == "assignment" and e["body"] == "Kofi is on leave" for e in history["events"])
    assert [t["id"] for t in data(await ac.get(f"{FIELD}/tasks", headers=efua))] == [task["id"]]
    assert data(await ac.get(f"{FIELD}/plan", headers=kofi)) == []

    data(await ac.post(f"{OWNER}/announcements", headers=owner, json={"title": "Monday meeting", "message": "Nine o'clock sharp"}))
    assert "Monday meeting" in (await ac.get(f"{API}/notifications", headers=efua)).text

    data(await ac.post(f"{OWNER}/marketers/{kofi_row['user_id']}/password", headers=owner, json={"password": "NewSecret456!"}))
    assert (await ac.get(f"{FIELD}/dashboard", headers=kofi)).status_code == 401
    assert (await _staff_login(ac, "kofi.field")).status_code == 401
    assert (await _staff_login(ac, "kofi.field", "NewSecret456!")).status_code == 200

    data(await ac.post(f"{OWNER}/marketers/{efua_row['user_id']}/active", headers=owner, json={"is_active": False}))
    assert (await ac.get(f"{FIELD}/dashboard", headers=efua)).status_code in (401, 403)
    assert (await _staff_login(ac, "efua.field")).status_code in (401, 403)
    updated = data(await ac.patch(f"{OWNER}/marketers/{kofi_row['user_id']}", headers=owner, json={"full_name": "Kofi A. Boateng", "region": "Ashanti"}))
    assert updated["full_name"] == "Kofi A. Boateng" and updated["region"] == "Ashanti"


@pytest.mark.asyncio
async def test_doubtful_locations_are_flagged_not_trusted(world):
    ac, seed, house, owner = world
    _row, me = await _marketer(ac, owner, "kofi.field", "Kofi Boateng")
    lead = data(await ac.post(f"{FIELD}/prospects", headers=me, json={**SHOP, "coordinates": ACCRA}))
    data(await ac.post(f"{FIELD}/notice", headers=me))
    shift = data(await ac.post(f"{FIELD}/attendance/check-in", headers=me, json={"location_denied": True}))
    assert {"no_location", "permission_denied"} <= set(shift["flags"])
    # 200 km from the shop: recorded, and marked for review.
    far = data(await ac.post(f"{FIELD}/visits/check-in", headers=me, json={"prospect_id": lead["id"], "location": KUMASI}))
    assert far["distance_m"] > 150_000 and "far_from_business" in far["flags"] and far["needs_review"]
    data(await ac.post(f"{FIELD}/visits/{far['id']}/check-out", headers=me, json={"outcome": "interested", "location": KUMASI}))
    jump = data(await ac.post(f"{FIELD}/visits/check-in", headers=me, json={"prospect_id": lead["id"], "location": ACCRA}))
    assert "impossible_travel" in jump["flags"]
    data(await ac.post(f"{FIELD}/visits/{jump['id']}/check-out", headers=me, json={"outcome": "other"}))
    fake = data(await ac.post(f"{FIELD}/visits/check-in", headers=me, json={"prospect_id": lead["id"], "location": {**ACCRA, "accuracy_m": 0.1}}))
    assert "suspect_accuracy" in fake["flags"]
    data(await ac.post(f"{FIELD}/visits/{fake['id']}/check-out", headers=me, json={"outcome": "other"}))
    flagged = data(await ac.get(f"{OWNER}/visits?flagged=true", headers=owner))
    assert len(flagged) == 3
    figures = data(await ac.get(f"{FIELD}/performance", headers=me))["figures"]
    assert figures["visits"] == 3 and figures["verified_visits"] == 0
    moved = await ac.patch(f"{FIELD}/prospects/{lead['id']}", headers=me, json={"coordinates": KUMASI})
    assert moved.status_code == 403
    bad = await ac.post(f"{FIELD}/visits/check-in", headers=me, json={"prospect_id": lead["id"], "location": {"latitude": 200, "longitude": 0}})
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_location_is_refused_off_duty_and_deleted_on_schedule(world, db_session):
    ac, seed, house, owner = world
    row, me = await _marketer(ac, owner, "kofi.field", "Kofi Boateng")
    data(await ac.post(f"{FIELD}/notice", headers=me))
    data(await ac.post(f"{FIELD}/sharing", headers=me, json={"enabled": True}))
    data(await ac.post(f"{FIELD}/attendance/check-in", headers=me, json={"location": ACCRA}))
    old = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso(hours=-5)}, {**ACCRA, "captured_at": now_iso(minutes=10)}]}))
    assert old["accepted"] == 0 and old["refused"] == 2
    stamp = now_iso()
    first = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": stamp}]}))
    repeat = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": stamp}]}))
    assert first["accepted"] == 1 and repeat["accepted"] == 0

    # Switching sharing off hides the position and stops collection at once.
    data(await ac.post(f"{FIELD}/sharing", headers=me, json={"enabled": False}))
    assert data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso()}]}))["accepted"] == 0
    assert data(await ac.get(f"{OWNER}/live", headers=owner))["people"][0]["location"] is None

    # Outside working days nothing is collected, even on duty with consent.
    data(await ac.post(f"{FIELD}/sharing", headers=me, json={"enabled": True}))
    current = data(await ac.get(f"{OWNER}/settings", headers=owner))
    body = {k: v for k, v in current.items() if k in ("timezone", "work_start", "work_end", "work_days", "tracking_enabled", "far_distance_m", "rough_accuracy_m", "short_visit_minutes", "ping_retention_days", "location_retention_days", "report_required_before_check_in")}
    tomorrow = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][(datetime.now(timezone.utc).weekday() + 1) % 7]
    data(await ac.put(f"{OWNER}/settings", headers=owner, json={**body, "work_days": [tomorrow]}))
    closed_day = data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso()}]}))
    assert closed_day["accepted"] == 0 and "Outside working hours" in closed_day["reason"]
    data(await ac.put(f"{OWNER}/settings", headers=owner, json={**body, "tracking_enabled": False}))
    assert data(await ac.post(f"{FIELD}/pings", headers=me, json={"points": [{**ACCRA, "captured_at": now_iso()}]}))["accepted"] == 0
    data(await ac.put(f"{OWNER}/settings", headers=owner, json=body))

    # Positions are never copied into the audit trail.
    logged = (await db_session.execute(select(m.AuditLog).where(m.AuditLog.tenant_id == house.id))).scalars().all()
    assert not any("pings" in str(r.details) or "pings" in str(r.action) for r in logged)

    # The scheduled job closes a forgotten day and deletes old positions.
    later = datetime.utcnow() + timedelta(days=45)
    result = await field_jobs.scan_workspace(db_session, house.id, now=later)
    await db_session.commit()
    assert result["auto_closed"] == 1 and result["positions_deleted"] == 1 and result["report_notices"] == 0
    assert (await db_session.execute(select(m.MktPing))).scalars().all() == []
    duty = (await db_session.execute(select(m.MktAttendance))).scalar_one()
    await db_session.refresh(duty)
    assert duty.closed_by == "system" and duty.in_latitude is not None, "visit records keep coordinates until their own retention"
    far_later = datetime.utcnow() + timedelta(days=800)
    await field_jobs.scan_workspace(db_session, house.id, now=far_later)
    await db_session.commit()
    await db_session.refresh(duty)
    assert duty.in_latitude is None and duty.checked_in_at is not None

    erased = data(await ac.post(f"{OWNER}/marketers/{row['user_id']}/erase-locations", headers=owner, json={"before": (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat(), "reason": "Asked by the marketer"}))
    assert erased["positions_deleted"] == 0


@pytest.mark.asyncio
async def test_reminders_go_once_and_reports_can_gate_the_next_day(world, db_session):
    ac, seed, house, owner = world
    row, me = await _marketer(ac, owner, "kofi.field", "Kofi Boateng")
    lead = data(await ac.post(f"{FIELD}/prospects", headers=me, json=SHOP))
    data(await ac.post(f"{FIELD}/tasks", headers=me, json={"prospect_id": lead["id"], "kind": "meeting", "due_at": now_iso(hours=1)}))
    first = await field_jobs.scan_workspace(db_session, house.id)
    second = await field_jobs.scan_workspace(db_session, house.id)
    overdue = await field_jobs.scan_workspace(db_session, house.id, now=datetime.utcnow() + timedelta(hours=3))
    await db_session.commit()
    assert (first["reminders"], second["reminders"], overdue["reminders"]) == (1, 0, 1)
    titles = (await ac.get(f"{API}/notifications", headers=me)).text
    assert "Meeting coming up" in titles and "Meeting overdue" in titles
    assert "Missed appointments" in (await ac.get(f"{API}/notifications", headers=owner)).text

    yesterday = datetime.utcnow() - timedelta(days=1)
    db_session.add(m.MktAttendance(tenant_id=house.id, user_id=row["user_id"], work_date=yesterday.date(), checked_in_at=yesterday, checked_out_at=yesterday + timedelta(hours=1), closed_by="self", flags=[]))
    await db_session.commit()
    data(await ac.post(f"{FIELD}/notice", headers=me))
    current = data(await ac.get(f"{OWNER}/settings", headers=owner))
    keys = ("timezone", "work_start", "work_end", "work_days", "tracking_enabled", "far_distance_m", "rough_accuracy_m", "short_visit_minutes", "ping_retention_days", "location_retention_days", "report_required_before_check_in")
    data(await ac.put(f"{OWNER}/settings", headers=owner, json={**{k: current[k] for k in keys}, "report_required_before_check_in": True}))
    gated = await ac.post(f"{FIELD}/attendance/check-in", headers=me, json={})
    assert gated.status_code == 409 and gated.json()["detail"]["code"] == "REPORT_DUE"
    data(await ac.post(f"{FIELD}/reports", headers=me, json={"report_date": yesterday.date().isoformat(), "challenges": "a1", "feedback": "b1", "observations": "c1", "next_day_plan": "d1"}))
    data(await ac.post(f"{FIELD}/attendance/check-in", headers=me, json={}))


def test_every_field_table_is_backed_up_or_deliberately_left_out():
    tables = {t.name for t in m.Base.metadata.sorted_tables if t.name.startswith("mkt_")}
    assert len(tables) == 17
    covered = {spec[1].__tablename__ for spec in backup.DATASET_SPECS if hasattr(spec[1], "__tablename__")}
    left_out = {"mkt_pings", "mkt_notice_log"}
    assert tables - covered == left_out
