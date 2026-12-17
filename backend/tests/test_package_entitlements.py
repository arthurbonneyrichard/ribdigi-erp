"""Packages and features: what each package refuses, on screens, direct API calls, public pages and jobs."""

from __future__ import annotations

from datetime import datetime

import pyotp
import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from sqlalchemy import select, update

from app import automation, backup, entitlements, features, report_schedules, webhooks
from app import models as m
from app.main import app
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio

PACKAGES = ("starter", "professional", "enterprise")
INDUSTRIES = ("retail", "restaurant", "pharmacy", "wholesale", "hotel", "fmcg", "bakery", "gym", "hrm")


def _templates() -> list[tuple[str, str]]:
    def walk(routes):
        for route in routes:
            if isinstance(route, APIRoute):
                yield route
            elif hasattr(route, "original_router"):
                yield from walk(route.original_router.routes)
            elif hasattr(route, "routes"):
                yield from walk(route.routes)

    return [(method, entitlements.normalise(r.path)) for r in walk(app.routes) for method in r.methods]


def test_every_rule_in_the_registry_matches_a_real_route():
    """A mistyped path would leave a paid feature open to everyone."""
    real = _templates()
    for feature in features.FEATURES.values():
        for kind, compiled in (("route", feature._routes), ("exempt", feature._exempt)):
            for rule in compiled:
                assert any(features._hit(rule, method, path) for method, path in real), (
                    feature.key, kind, rule[1].pattern,
                )


@pytest.mark.parametrize("industry", INDUSTRIES)
def test_packages_only_ever_add(industry):
    for key, feature in features.FEATURES.items():
        held = [entitlements.has_feature(code, industry, None, key) for code in PACKAGES]
        assert held == sorted(held), (industry, key, held)
        # Enterprise is the complete set for the business type; the trial shows all of it.
        assert held[-1] and entitlements.has_feature("trial", industry, None, key), (industry, key)


@pytest.mark.parametrize("industry", INDUSTRIES)
@pytest.mark.parametrize("package", PACKAGES)
def test_every_locked_route_is_refused(package, industry):
    claims = {"package_code": package, "industry": industry}
    for method, path in _templates():
        locked = [
            f.key for f in features.matching(method, path)
            if f.refuses(method) and not entitlements.has_feature(package, industry, None, f.key)
        ]
        try:
            entitlements.check_route(claims, method, path)
        except HTTPException as exc:
            assert exc.status_code == 403 and exc.detail["feature"] in locked, (method, path, exc.detail)
            assert exc.detail["upgrade_to"] in PACKAGES and exc.detail["message"]
        else:
            assert not locked, (package, industry, method, path, locked)


def test_an_unknown_package_gets_the_least():
    for key in features.FEATURES:
        assert entitlements.has_feature("made_up", "retail", None, key) == entitlements.has_feature(
            "starter", "retail", None, key
        )


async def _company(db, tenant, *, package, industry="retail", **extra):
    await db.execute(
        update(m.Tenant).where(m.Tenant.id == tenant.id).values(package_code=package, industry=industry, **extra)
    )
    await db.commit()


async def _admin(ac):
    return await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")


async def _owner(ac, seed):
    code = pyotp.TOTP(seed["super_totp_secret"]).now()
    return await auth_headers(ac, email="super@alpha.example.com", tenant_slug="alpha", totp_code=code)


DIRECT_CALLS = [
    ("retail", "starter", "get", "/api/v1/ai/status", "ai"),
    ("retail", "professional", "patch", "/api/v1/ecommerce/design", "online_store"),
    ("retail", "starter", "get", "/api/v1/reports/cash-flow", "advanced_reports"),
    ("retail", "starter", "get", "/api/v1/reports/export?report_type=sales_daily&format=pdf", "advanced_reports"),
    ("retail", "starter", "get", "/api/v1/audit-logs", "audit_trail"),
    ("retail", "professional", "post", "/api/v1/api-keys", "api_access"),
    ("retail", "professional", "post", "/api/v1/webhooks", "api_access"),
    ("retail", "starter", "post", "/api/v1/sales/coupons", "promotions"),
    ("retail", "starter", "post", "/api/v1/crm/leads", "crm"),
    ("retail", "professional", "post", "/api/v1/automation/rules", "automation"),
    ("retail", "starter", "post", "/api/v1/reports/schedules", "report_schedules"),
    ("restaurant", "professional", "put", "/api/v1/restaurant/online-orders", "restaurant_website"),
    ("restaurant", "professional", "get", "/api/v1/restaurant/menu", "digital_menu"),
]


@pytest.mark.parametrize("industry,package,method,url,feature", DIRECT_CALLS)
async def test_direct_calls_cannot_get_past_the_package(client, db_session, industry, package, method, url, feature):
    ac, seed = client
    await _company(db_session, seed["t1"], package=package, industry=industry)
    admin = await _admin(ac)
    kwargs = {} if method == "get" else {"json": {}}
    r = await getattr(ac, method)(url, headers=admin, **kwargs)
    if feature == "digital_menu" and method == "get":
        assert r.status_code == 200, r.text  # a company can still see what it made
        return
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "PACKAGE_UPGRADE_REQUIRED"
    assert r.json()["detail"]["feature"] == feature


async def test_starter_still_does_its_daily_work(client, db_session):
    ac, seed = client
    await _company(db_session, seed["t1"], package="starter")
    admin = await _admin(ac)
    for url in (
        "/api/v1/products", "/api/v1/customers", "/api/v1/sales/invoices", "/api/v1/purchasing/orders",
        "/api/v1/reports/sales/daily", "/api/v1/reports/export?report_type=sales_daily", "/api/v1/backup",
        "/api/v1/crm/leads", "/api/v1/stores",
    ):
        r = await ac.get(url, headers=admin)
        if url == "/api/v1/crm/leads":
            assert r.status_code == 200, r.text  # reading is kept
            continue
        assert r.status_code == 200, (url, r.text)
    r = await ac.post("/api/v1/backup", headers=admin, json={})
    assert r.status_code == 200, r.text


async def test_api_keys_stop_when_the_package_no_longer_has_them(client, db_session):
    ac, seed = client
    admin = await _admin(ac)
    made = await ac.post("/api/v1/api-keys", headers=admin, json={"name": "Till sync"})
    assert made.status_code == 200, made.text
    data = made.json()["data"]
    secret = data.get("api_key") or data.get("secret") or data.get("key")
    assert (await ac.get("/api/v1/products", headers={"X-API-Key": secret})).status_code == 200
    await _company(db_session, seed["t1"], package="professional")
    refused = await ac.get("/api/v1/products", headers={"X-API-Key": secret})
    assert refused.status_code == 403 and refused.json()["detail"]["feature"] == "api_access", refused.text


async def test_jobs_and_events_stop_without_the_feature(client, db_session):
    _ac, seed = client
    tid = seed["t1"].id
    await _company(db_session, seed["t1"], package="starter")
    entitlements.reset_cache()
    assert await webhooks.emit_event(db_session, tenant_id=tid, event="sale.created", data={}) == []
    assert (await automation.run_due_rules(db_session, tid))["skipped"] == "not_in_package"
    assert (await report_schedules.run_due_schedules_for_tenant(db_session, tid))["skipped"] == "not_in_package"
    assert (await backup.run_scheduled_backup_if_due(db_session, tenant_id=tid))["reason"] == "not_in_package"


async def test_public_pages_close_with_the_package(client, db_session):
    ac, seed = client
    await _company(db_session, seed["t1"], package="enterprise", industry="restaurant")
    admin = await _admin(ac)
    r = await ac.put("/api/v1/restaurant/online-orders", headers=admin, json={"open": True})
    assert r.status_code == 200, r.text
    token = (await ac.get("/api/v1/restaurant/menu", headers=admin)).json()["data"]["settings"]["public_token"]
    r = await ac.patch("/api/v1/restaurant/menu/settings", headers=admin, json={"is_published": True})
    assert r.status_code == 200, r.text
    assert (await ac.get(f"/api/v1/public/menu/{token}")).status_code == 200
    assert (await ac.get("/api/v1/public/restaurant-site/alpha")).status_code == 200

    await _company(db_session, seed["t1"], package="professional", industry="restaurant")
    assert (await ac.get(f"/api/v1/public/menu/{token}")).status_code == 404
    assert (await ac.get("/api/v1/public/restaurant-site/alpha")).status_code == 404


async def test_extra_warehouses_need_the_package(client, db_session):
    ac, seed = client
    await _company(db_session, seed["t1"], package="starter", max_stores_override=None)
    admin = await _admin(ac)
    first = await ac.post("/api/v1/warehouses", headers=admin, json={"name": "Main", "code": "MAIN"})
    assert first.status_code == 200, first.text
    second = await ac.post("/api/v1/warehouses", headers=admin, json={"name": "Back", "code": "BACK"})
    assert second.status_code == 403 and second.json()["detail"]["feature"] == "multi_warehouse", second.text

    # Switching one off, adding another and switching the first back on is the same extra warehouse.
    first_url = f"/api/v1/warehouses/{first.json()['data']['id']}"
    assert (await ac.patch(first_url, headers=admin, json={"is_active": False})).status_code == 200
    other = await ac.post("/api/v1/warehouses", headers=admin, json={"name": "Back", "code": "BACK"})
    assert other.status_code == 200, other.text
    again = await ac.patch(first_url, headers=admin, json={"is_active": True})
    assert again.status_code == 403 and again.json()["detail"]["feature"] == "multi_warehouse", again.text


async def test_a_credit_limit_cannot_be_set_through_the_customer_form(client, db_session):
    ac, seed = client
    await _company(db_session, seed["t1"], package="starter")
    admin = await _admin(ac)
    refused = await ac.post("/api/v1/customers", headers=admin, json={"name": "Ama Stores", "credit_limit": 500})
    assert refused.status_code == 403 and refused.json()["detail"]["feature"] == "customer_credit", refused.text
    made = await ac.post("/api/v1/customers", headers=admin, json={"name": "Ama Stores", "credit_limit": 0})
    assert made.status_code == 200, made.text
    url = f"/api/v1/customers/{made.json()['data']['id']}"
    refused = await ac.patch(url, headers=admin, json={"credit_limit": 500})
    assert refused.status_code == 403 and refused.json()["detail"]["feature"] == "customer_credit", refused.text

    # A limit set on a higher package stays, and the customer can still be edited or the limit cleared.
    await db_session.execute(
        update(m.Party).where(m.Party.id == made.json()["data"]["id"]).values(credit_limit=300)
    )
    await db_session.commit()
    kept = await ac.patch(url, headers=admin, json={"name": "Ama Shop", "credit_limit": 300})
    assert kept.status_code == 200, kept.text
    assert (await ac.patch(url, headers=admin, json={"credit_limit": 0})).status_code == 200


async def test_one_companys_override_does_not_reach_another(client, db_session):
    ac, seed = client
    await _company(db_session, seed["t1"], package="starter")
    await _company(db_session, seed["t2"], package="starter")
    owner = await _owner(ac, seed)
    r = await ac.put("/api/v1/platform/tenants/alpha/features/ai", headers=owner, json={"effect": "grant"})
    assert r.status_code == 200, r.text
    assert (await ac.get("/api/v1/ai/status", headers=await _admin(ac))).status_code == 200
    rows = (await db_session.execute(select(m.Tenant).execution_options(populate_existing=True))).scalars().all()
    held = {t.slug: entitlements.tenant_has(t, "ai") for t in rows}
    assert held["alpha"] is True and held["beta"] is False


async def test_a_company_admin_cannot_change_packages(client):
    ac, _seed = client
    admin = await _admin(ac)
    for method, url, body in (
        ("get", "/api/v1/platform/package-catalog", None),
        ("post", "/api/v1/platform/package-catalog/packages", {"name": "Free forever", "base_code": "enterprise"}),
        ("put", "/api/v1/platform/package-catalog/packages/starter/features", {"feature": "ai", "enabled": True}),
        ("put", "/api/v1/platform/tenants/alpha/features/ai", {"effect": "grant"}),
    ):
        r = await getattr(ac, method)(url, headers=admin, **({"json": body} if body else {}))
        assert r.status_code == 403, (url, r.text)


async def test_owner_moves_a_feature_and_nobody_loses_it_without_a_choice(client, db_session):
    ac, seed = client
    await _company(
        db_session, seed["t1"], package="professional", subscription_ends_at=datetime(2030, 1, 1)
    )
    owner = await _owner(ac, seed)
    url = "/api/v1/platform/package-catalog/packages/professional/features"
    body = {"industry": "retail", "feature": "crm", "enabled": False}
    r = await ac.put(url, headers=owner, json=body)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "EXISTING_COMPANIES_CHOICE_REQUIRED", r.text
    r = await ac.put(url, headers=owner, json={**body, "existing": "remove_at_renewal"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["companies_protected"] >= 1
    tenant = (
        await db_session.execute(select(m.Tenant).where(m.Tenant.slug == "alpha").execution_options(populate_existing=True))
    ).scalar_one()
    assert tenant.feature_overrides["crm"]["expires_at"].startswith("2030-01-01")
    assert entitlements.tenant_has(tenant, "crm")
    assert not entitlements.package_has("professional", "retail", "crm")
    # Restaurants were not touched by a retail change.
    assert entitlements.package_has("professional", "restaurant", "crm")
    # Adding it back needs no choice.
    r = await ac.put(url, headers=owner, json={**body, "enabled": True})
    assert r.status_code == 200, r.text
    assert entitlements.package_has("professional", "retail", "crm")


async def test_owner_adds_a_package_prices_it_and_assigns_it(client, db_session):
    ac, seed = client
    owner = await _owner(ac, seed)
    made = await ac.post(
        "/api/v1/platform/package-catalog/packages", headers=owner, json={"name": "Shop Plus", "base_code": "professional"}
    )
    assert made.status_code == 200, made.text
    assert any(p["code"] == "pkg_shop_plus" for p in made.json()["data"]["packages"])
    plan = await ac.post(
        "/api/v1/platform/billing/plans",
        headers=owner,
        json={
            "code": "shop-plus-month", "package_code": "pkg_shop_plus", "name": "Shop Plus monthly",
            "interval": "month", "amount": "40.00", "currency": "USD", "industry": "retail",
        },
    )
    assert plan.status_code == 200, plan.text
    r = await ac.put(
        "/api/v1/platform/package-catalog/packages/pkg_shop_plus/features",
        headers=owner,
        json={"feature": "online_store", "enabled": True},
    )
    assert r.status_code == 200, r.text
    # A cedi-billed company is never priced from the dollar list.
    assign = {"package_code": "pkg_shop_plus", "term_value": 1, "amount": 40, "billing_currency": "GHS"}
    r = await ac.post("/api/v1/tenants/alpha/subscription", headers=owner, json=assign)
    assert r.status_code == 422 and "GHS" in r.text, r.text
    r = await ac.post("/api/v1/tenants/alpha/subscription", headers=owner, json={**assign, "billing_currency": "USD"})
    assert r.status_code == 200, r.text
    admin = await _admin(ac)
    me = (await ac.get("/api/v1/me", headers=admin)).json()["data"]
    assert me["package_name"] == "Shop Plus"
    locked = {x["key"] for x in me["package_locked_features"]}
    assert "online_store" not in locked and "ai" in locked
    account = (await ac.get("/api/v1/billing/account", headers=admin)).json()["data"]
    assert account["plan"]["currency"] == "USD", account


async def test_company_sees_offers_and_asks_to_upgrade(client, db_session):
    ac, seed = client
    await _company(db_session, seed["t1"], package="starter")
    admin = await _admin(ac)
    offers = await ac.get("/api/v1/billing/packages", headers=admin)
    assert offers.status_code == 200, offers.text
    data = offers.json()["data"]
    assert data["currency"] == "GHS" and data["package_code"] == "starter"
    assert [p["code"] for p in data["packages"]] == list(PACKAGES)
    assert all(p["prices"]["month"]["currency"] == "GHS" for p in data["packages"])
    sent = await ac.post(
        "/api/v1/billing/upgrade-request", headers=admin, json={"package_code": "enterprise", "feature": "online_store"}
    )
    assert sent.status_code == 200, sent.text
    ticket = (await db_session.execute(select(m.SupportTicket))).scalars().one()
    assert ticket.subject == "Upgrade request: Gold" and ticket.tenant_id == seed["t1"].id
    # Asking changes nothing by itself.
    me = (await ac.get("/api/v1/me", headers=admin)).json()["data"]
    assert me["package_code"] == "starter"


def test_every_locked_route_goes_through_the_package_check():
    """A route with its own sign-in would skip every check."""
    from fastapi.routing import APIRoute as Route

    def calls(dependant):
        for sub in dependant.dependencies:
            yield getattr(sub.call, "__qualname__", "")
            yield from calls(sub)

    def walk(routes):
        for route in routes:
            if isinstance(route, Route):
                yield route
            elif hasattr(route, "original_router"):
                yield from walk(route.original_router.routes)
            elif hasattr(route, "routes"):
                yield from walk(route.routes)

    open_routes = []
    for route in walk(app.routes):
        path = entitlements.normalise(route.path)
        for method in route.methods:
            if not any(f.refuses(method) for f in features.matching(method, path)):
                continue
            if "current_claims" not in set(calls(route.dependant)):
                open_routes.append((method, path))
    # The card reader has its own token; hrm_rfid.punch checks the package itself (tested below).
    assert open_routes == [("POST", "/hrm/rfid/punch")]


def test_every_locked_screen_exists():
    from pathlib import Path

    pages = Path(__file__).resolve().parents[2] / "frontend/app/(dashboard)"
    for feature in features.FEATURES.values():
        for entry in feature.nav:
            assert (pages / entry.split("?")[0].strip("/") / "page.tsx").is_file(), (feature.key, entry)


async def test_owner_sees_what_a_downgrade_takes_away(client, db_session):
    ac, seed = client
    db_session.add(m.ApiKey(tenant_id=seed["t1"].id, name="k", key_prefix="rdk_z", key_hash="h9"))
    await db_session.commit()
    owner = await _owner(ac, seed)
    r = await ac.get("/api/v1/platform/tenants/alpha/package-preview?package_code=starter", headers=owner)
    assert r.status_code == 200, r.text
    lost = {x["key"]: x for x in r.json()["data"]["loses"]}
    assert lost["api_access"]["in_use"] is True and lost["ai"]["in_use"] is False
    assert r.json()["data"]["gains"] == []
    tenant = (
        await db_session.execute(select(m.Tenant).where(m.Tenant.slug == "alpha").execution_options(populate_existing=True))
    ).scalar_one()
    assert tenant.package_code == "enterprise"  # a preview changes nothing


async def test_a_kept_schedule_cannot_send_a_report_the_package_lacks(client, db_session):
    _ac, seed = client
    await _company(db_session, seed["t1"], package="starter")
    entitlements.reset_cache()
    row = m.ReportSchedule(
        tenant_id=seed["t1"].id, name="Weekly sheet", report_type="balance_sheet", format="pdf",
        frequency="weekly", recipients=["a@example.com"], enabled=True,
    )
    db_session.add(row)
    await db_session.flush()
    out = await report_schedules.run_schedule(db_session, tenant_id=seed["t1"].id, schedule=row, force=True)
    assert out["reason"] == "not_in_package", out


async def test_the_loss_report_reads_only_and_names_what_goes(db_engine, db_session):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "loss_report", Path(__file__).resolve().parents[1] / "scripts/package_change_report.py"
    )
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)
    row = m.Tenant(slug="small", company_name="Small", status="active", industry="retail", package_code="starter")
    db_session.add(row)
    await db_session.commit()
    async with db_engine.connect() as conn:
        out = await conn.run_sync(report.losses)
    lost = next(x for x in out if x["slug"] == "small")["loses"]
    assert "Detailed reports and Excel or PDF export" in lost
    assert "Online store" not in lost and "Gift cards and loyalty points" not in lost


async def test_attendance_devices_check_the_package_themselves(client, db_session):
    from app import hrm_biometric

    _ac, seed = client
    await _company(db_session, seed["t1"], package="professional")
    entitlements.reset_cache()
    with pytest.raises(HTTPException) as refused:
        await hrm_biometric.require_devices(db_session, seed["t1"].id)
    assert refused.value.detail["feature"] == "hr_advanced"
    await _company(db_session, seed["t1"], package="enterprise")
    await hrm_biometric.require_devices(db_session, seed["t1"].id)


async def test_a_shop_the_package_lost_stays_readable_but_stops_selling(client, db_session):
    ac, seed = client
    admin = await _admin(ac)
    assert (await ac.get("/api/v1/ecommerce", headers=admin)).status_code == 200
    from app import ecommerce

    storefront = await ecommerce.require_storefront(db_session, seed["t1"].id)
    storefront.is_enabled = True
    preview = storefront.preview_token
    await db_session.commit()
    assert (await ac.get(f"/api/v1/storefront/bootstrap?preview_token={preview}")).status_code == 200
    await _company(db_session, seed["t1"], package="professional")
    admin = await _admin(ac)
    assert (await ac.get("/api/v1/ecommerce", headers=admin)).status_code == 200
    assert (await ac.get("/api/v1/ecommerce/orders", headers=admin)).status_code == 200
    closed = await ac.get(f"/api/v1/storefront/bootstrap?preview_token={preview}")
    assert closed.status_code == 403 and closed.json()["detail"]["feature"] == "online_store", closed.text
    # A shopper who already bought can still sign in to follow the order.
    shopper = await ac.post(
        f"/api/v1/storefront/account/login?preview_token={preview}",
        json={"email": "nobody@example.com", "password": "SecurePass123!"},
    )
    assert shopper.status_code == 401, shopper.text
    # But nobody new can join or buy.
    joined = await ac.post(
        f"/api/v1/storefront/account/register?preview_token={preview}",
        json={"email": "new@example.com", "password": "SecurePass123!", "name": "New Shopper"},
    )
    assert joined.status_code == 403 and joined.json()["detail"]["feature"] == "online_store", joined.text
