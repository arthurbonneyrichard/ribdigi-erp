"""Credit-customer portal: a storefront shopper sees one customer's statement only after staff link them."""

from __future__ import annotations

import pyotp
from sqlalchemy import select
import pytest

from app import models as m
from tests.conftest import auth_headers
from tests.test_ecommerce_r1 import _seed_storefront

pytestmark = pytest.mark.asyncio


async def _admin(ac, seed):
    code = pyotp.TOTP(seed["super_totp_secret"]).now()
    return await auth_headers(ac, email="super@alpha.example.com", tenant_slug="alpha", totp_code=code)


async def _customer_with_invoice(ac, headers, product_id, name, qty):
    c = await ac.post("/api/v1/customers", headers=headers, json={"name": name, "credit_limit": 100000})
    assert c.status_code == 200, c.text
    cid = c.json()["data"]["id"]
    inv = await ac.post("/api/v1/sales/invoices", headers=headers, json={
        "customer_id": cid, "items": [{"product_id": product_id, "quantity": qty, "unit_price": 10}]})
    assert inv.status_code == 200, inv.text
    iid = inv.json()["data"]["id"]
    assert (await ac.post(f"/api/v1/sales/invoices/{iid}/post", headers=headers)).status_code == 200
    return cid


async def test_portal_needs_staff_link_and_shows_only_that_customer(client, db_session):
    ac, seed = client
    storefront, _wh, _store = await _seed_storefront(db_session, seed, stock=50)
    preview = storefront.preview_token
    admin = await _admin(ac, seed)
    pid = seed["p1"].id
    mine = await _customer_with_invoice(ac, admin, pid, "Portal Mine", 3)
    other = await _customer_with_invoice(ac, admin, pid, "Portal Other", 7)

    reg = await ac.post(f"/api/v1/storefront/account/register?preview_token={preview}",
                        json={"name": "Kofi Buyer", "email": "kofi@example.com", "password": "Shopper1!"})
    assert reg.status_code == 200, reg.text
    token = reg.json()["data"]["session_token"]
    shopper_id = reg.json()["data"]["id"]
    sh = {"X-Storefront-Shopper": token}
    url = f"/api/v1/storefront/account/statement?preview_token={preview}"

    assert (await ac.get(url)).status_code == 401
    assert (await ac.get(url, headers=sh)).status_code == 403  # signed in, not linked

    # an email-matched party_id (set at checkout) must not open account data
    s = await db_session.get(m.EcommerceShopper, shopper_id)
    s.party_id = other
    await db_session.commit()
    assert (await ac.get(url, headers=sh)).status_code == 403

    grant = await ac.post(f"/api/v1/ecommerce/shoppers/{shopper_id}/portal-access", headers=admin,
                          json={"customer_id": mine})
    assert grant.status_code == 200, grant.text
    ok = await ac.get(url, headers=sh)
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["customer"]["name"] == "Portal Mine"
    assert abs(float(data["outstanding_balance"]) - 30) < 0.01
    assert "Portal Other" not in ok.text

    gone = await ac.delete(f"/api/v1/ecommerce/shoppers/{shopper_id}/portal-access", headers=admin)
    assert gone.status_code == 200, gone.text
    assert (await ac.get(url, headers=sh)).status_code == 403


async def test_other_company_cannot_link_a_shopper(client, db_session):
    ac, seed = client
    storefront, _wh, _store = await _seed_storefront(db_session, seed, stock=5)
    preview = storefront.preview_token
    reg = await ac.post(f"/api/v1/storefront/account/register?preview_token={preview}",
                        json={"name": "Esi", "email": "esi@example.com", "password": "Shopper1!"})
    shopper_id = reg.json()["data"]["id"]
    beta = await auth_headers(ac, email="cashier@beta.example.com", tenant_slug="beta")
    r = await ac.post(f"/api/v1/ecommerce/shoppers/{shopper_id}/portal-access", headers=beta,
                      json={"customer_id": seed["p1"].id})
    assert r.status_code in (403, 404), r.text
    s = await db_session.get(m.EcommerceShopper, shopper_id)
    await db_session.refresh(s)
    assert s.portal_party_id is None


async def test_staff_lists_shoppers_with_portal_link_company_only(client, db_session):
    ac, seed = client
    storefront, _wh, _store = await _seed_storefront(db_session, seed, stock=5)
    preview = storefront.preview_token
    admin = await _admin(ac, seed)
    cid = await _customer_with_invoice(ac, admin, seed["p1"].id, "Listed Co", 1)
    reg = await ac.post(f"/api/v1/storefront/account/register?preview_token={preview}",
                        json={"name": "Yaw", "email": "yaw@example.com", "password": "Shopper1!"})
    sid = reg.json()["data"]["id"]
    await ac.post(f"/api/v1/ecommerce/shoppers/{sid}/portal-access", headers=admin, json={"customer_id": cid})
    rows = (await ac.get("/api/v1/ecommerce/shoppers", headers=admin)).json()["data"]
    mine = [r for r in rows if r["id"] == sid]
    assert mine and mine[0]["portal_customer_name"] == "Listed Co"
    assert "password" not in str(rows) and "session_token" not in str(rows)
    beta = await auth_headers(ac, email="cashier@beta.example.com", tenant_slug="beta")
    other = await ac.get("/api/v1/ecommerce/shoppers", headers=beta)
    assert other.status_code in (403, 404) or all(r["id"] != sid for r in other.json().get("data", []))


import hashlib  # noqa: E402
import hmac  # noqa: E402
import json  # noqa: E402


async def _setup_paying_shopper(ac, db_session, seed, qty=3):
    storefront, _wh, _store = await _seed_storefront(db_session, seed, stock=50)
    preview = storefront.preview_token
    admin = await _admin(ac, seed)
    saved = await ac.patch("/api/v1/ecommerce/gateway", headers=admin, json={
        "provider": "mock", "mode": "test", "secret": "sk_portal", "webhook_secret": "hook_portal"})
    assert saved.status_code == 200, saved.text
    cid = await _customer_with_invoice(ac, admin, seed["p1"].id, "Pays Online", qty)
    reg = await ac.post(f"/api/v1/storefront/account/register?preview_token={preview}",
                        json={"name": "Pay Shopper", "email": "payer@example.com", "password": "Shopper1!"})
    sid, token = reg.json()["data"]["id"], reg.json()["data"]["session_token"]
    await ac.post(f"/api/v1/ecommerce/shoppers/{sid}/portal-access", headers=admin, json={"customer_id": cid})
    sh = {"X-Storefront-Shopper": token}
    st = await ac.get(f"/api/v1/storefront/account/statement?preview_token={preview}", headers=sh)
    inv = st.json()["data"]["open_invoices"][0]
    return preview, admin, sh, cid, inv


def _hook(preview, ref, amount, event_id):
    body = json.dumps({"event_id": event_id, "reference": ref, "amount": amount, "currency": "GHS"}).encode()
    sig = hmac.new(b"hook_portal", body, hashlib.sha512).hexdigest()
    return f"/api/v1/storefront/payments/webhook/mock?preview_token={preview}", body, {
        "X-Ribdigi-Signature": sig, "Content-Type": "application/json"}


async def test_invoice_paid_only_by_signed_webhook_once(client, db_session):
    ac, seed = client
    preview, admin, sh, cid, inv = await _setup_paying_shopper(ac, db_session, seed)
    start = await ac.post(f"/api/v1/storefront/account/invoices/{inv['id']}/pay?preview_token={preview}", headers=sh)
    assert start.status_code == 200, start.text
    ref = start.json()["data"]["reference"]
    assert abs(start.json()["data"]["amount"] - 30) < 0.01 and start.json()["data"]["paid"] is False
    # starting a payment books nothing
    still = (await ac.get(f"/api/v1/sales/invoices/{inv['id']}", headers=admin)).json()["data"]
    assert abs(float(still["balance_due"]) - 30) < 0.01

    url, body, hdr = _hook(preview, ref, 30, "evt_p1")
    bad = await ac.post(url, content=body, headers={**hdr, "X-Ribdigi-Signature": "0" * 128})
    assert bad.status_code == 401
    short_url, short_body, short_hdr = _hook(preview, ref, 10, "evt_short")
    assert (await ac.post(short_url, content=short_body, headers=short_hdr)).status_code == 400
    ok = await ac.post(url, content=body, headers=hdr)
    assert ok.status_code == 200 and ok.json()["data"]["paid"] is True, ok.text
    replay = await ac.post(url, content=body, headers=hdr)
    assert replay.json()["data"]["idempotent"] is True
    after = (await ac.get(f"/api/v1/sales/invoices/{inv['id']}", headers=admin)).json()["data"]
    assert abs(float(after["balance_due"])) < 0.01
    n = (await db_session.execute(select(m.CustomerPayment).where(
        m.CustomerPayment.tenant_id == seed["t1"].id, m.CustomerPayment.reference == ref))).scalars().all()
    assert len(n) == 1


async def test_shopper_cannot_pay_someone_elses_invoice(client, db_session):
    ac, seed = client
    preview, admin, sh, cid, inv = await _setup_paying_shopper(ac, db_session, seed)
    other = await _customer_with_invoice(ac, admin, seed["p1"].id, "Not Mine", 2)
    row = (await db_session.execute(select(m.SalesInvoice).where(
        m.SalesInvoice.customer_id == other))).scalars().first()
    r = await ac.post(f"/api/v1/storefront/account/invoices/{row.id}/pay?preview_token={preview}", headers=sh)
    assert r.status_code == 404
    unlinked = await ac.post(f"/api/v1/storefront/account/invoices/{inv['id']}/pay?preview_token={preview}")
    assert unlinked.status_code == 401


async def test_invoice_settled_elsewhere_voids_the_charge_and_alerts_staff(client, db_session):
    ac, seed = client
    preview, admin, sh, cid, inv = await _setup_paying_shopper(ac, db_session, seed)
    start = await ac.post(f"/api/v1/storefront/account/invoices/{inv['id']}/pay?preview_token={preview}", headers=sh)
    ref = start.json()["data"]["reference"]
    paid_at_desk = await ac.post(f"/api/v1/customers/{cid}/payments", headers=admin, json={
        "customer_id": cid, "amount": 30, "payment_method": "cash", "sales_invoice_id": inv["id"]})
    assert paid_at_desk.status_code == 200, paid_at_desk.text
    url, body, hdr = _hook(preview, ref, 30, "evt_late")
    late = await ac.post(url, content=body, headers=hdr)
    assert late.status_code == 200 and late.json()["data"]["needs_refund"] is True, late.text
    again_url, again_body, again_hdr = _hook(preview, ref, 30, "evt_late_2")
    again = await ac.post(again_url, content=again_body, headers=again_hdr)
    assert again.json()["data"]["idempotent"] is True and again.json()["data"]["paid"] is False
    await db_session.rollback()
    notes = (await db_session.execute(select(m.Notification).where(
        m.Notification.tenant_id == seed["t1"].id,
        m.Notification.title == "Refund needed: online invoice payment"))).scalars().all()
    assert notes and all(ref in n.message for n in notes)
    assert len({n.user_id for n in notes}) == len(notes)  # one alert per person, not one per delivery
