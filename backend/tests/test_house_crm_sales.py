"""CRM quotations and helping ERP companies."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app import models as m
from tests.conftest import auth_headers
from tests.test_house_crm import API, CRM, PASSWORD, _deliver, _inbound, _member, _only_conversation, _user, data, meta, world  # noqa: F401


async def test_a_quotation_is_made_by_the_erp_sent_on_whatsapp_and_becomes_an_order(world):
    ac, db, house, owner, _number, meta_, _seed = world
    _, sales = await _member(ac, owner, "sales1", "crm_sales")
    data(await _deliver(ac, _inbound("233241112222")))
    thread = await _only_conversation(ac, owner)
    item = data(await ac.post(f"{CRM}/quote-items", headers=sales, json={"name": "Website development", "price": 2500}))
    assert (await ac.post(f"{CRM}/quote-items", headers=sales, json={"name": "website development", "price": 1})).status_code == 409
    body = {
        "contact_id": thread["contact_id"], "conversation_id": thread["id"], "valid_days": 14, "payment_terms": "Half before work starts",
        "lines": [{"product_id": item["id"], "quantity": 2, "unit_price": 2000, "tax_rate": 15, "discount": 100}],
    }
    quote = data(await ac.post(f"{CRM}/quotations", headers=sales, json=body))
    assert quote["status"] == "draft" and quote["number"] and quote["total"] == 4485.0
    assert "Half before work starts" in quote["notes"]
    # Every amount says which currency it is in, the one the PDF prints.
    assert quote["currency"] == (house.currency or "GHS")
    assert data(await ac.get(f"{CRM}/quotations", headers=sales))["items"][0]["currency"] == quote["currency"]
    assert data(await ac.get(f"{CRM}/quote-items", headers=sales))[0]["currency"] == quote["currency"]
    assert data(await ac.get(f"{CRM}/reports", headers=owner))["currency"] == quote["currency"]
    # It is an ordinary ERP quotation of Ribdigi House.
    erp = await db.get(m.SalesQuotation, quote["quotation_id"])
    assert erp.tenant_id == house.id

    pdf = await ac.get(f"{CRM}/quotations/{quote['id']}/pdf", headers=sales)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    sent = data(await ac.post(f"{CRM}/quotations/{quote['id']}/send", headers=sales, json={"client_ref": "quote-send-0001"}))
    assert sent["sent"] is True
    assert meta_.sent[-1]["type"] == "document" and meta_.sent[-1]["document"]["filename"].endswith(".pdf")
    # Pressing send twice does not message the customer twice.
    count = len(meta_.sent)
    data(await ac.post(f"{CRM}/quotations/{quote['id']}/send", headers=sales, json={"client_ref": "quote-send-0001"}))
    assert len(meta_.sent) == count
    assert data(await ac.get(f"{CRM}/quotations?status=sent", headers=sales))["items"][0]["delivery"] == "sent"

    assert (await ac.post(f"{CRM}/quotations/{quote['id']}/order", headers=sales)).status_code == 409
    accepted = data(await ac.post(f"{CRM}/quotations/{quote['id']}/decision", headers=sales, json={"accept": True}))
    assert accepted["status"] == "accepted"
    order = data(await ac.post(f"{CRM}/quotations/{quote['id']}/order", headers=sales))
    row = await db.get(m.SalesOrder, order["order_id"])
    assert row.tenant_id == house.id and row.status == "draft"
    # A service has no stock, so it is never reported as running out or suggested for purchase.
    from app import notifications, purchase_suggestions

    assert await notifications.scan_low_stock(db, house.id) == 0
    assert (await purchase_suggestions.list_low_stock_suggestions(db, house.id))["lines"] == []
    # Another salesperson does not see it; a manager does.
    _, other = await _member(ac, owner, "sales2", "crm_sales")
    assert data(await ac.get(f"{CRM}/quotations", headers=other))["total"] == 0
    assert (await ac.get(f"{CRM}/quotations/{quote['id']}/pdf", headers=other)).status_code == 404
    _, manager = await _member(ac, owner, "boss1", "crm_manager")
    assert data(await ac.get(f"{CRM}/quotations?status=accepted", headers=manager))["total"] == 1
    _, agent = await _member(ac, owner, "agent1", "crm_support")
    assert (await ac.get(f"{CRM}/quotations", headers=agent)).status_code == 403


async def test_after_the_window_a_quotation_goes_with_a_document_template(world):
    ac, db, house, owner, _number, meta_, _seed = world
    contact = data(await ac.post(f"{CRM}/contacts", headers=owner, json={"name": "Yaw Darko", "phone": "0244000111"}))
    item = data(await ac.post(f"{CRM}/quote-items", headers=owner, json={"name": "CCTV installation", "price": 900}))
    quote = data(await ac.post(f"{CRM}/quotations", headers=owner, json={"contact_id": contact["id"], "lines": [{"product_id": item["id"], "quantity": 1}]}))
    refused = await ac.post(f"{CRM}/quotations/{quote['id']}/send", headers=owner, json={"client_ref": "quote-send-0002"})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "WINDOW_CLOSED"
    meta_.templates.append({"name": "quote_ready", "language": "en", "status": "APPROVED", "category": "UTILITY", "components": [{"type": "HEADER", "format": "DOCUMENT"}, {"type": "BODY", "text": "Your quotation {{1}} is attached."}]})
    done = data(await ac.post(f"{CRM}/quotations/{quote['id']}/send", headers=owner, json={"client_ref": "quote-send-0003", "template_name": "quote_ready", "template_language": "en", "template_params": [quote["number"]]}))
    assert done["sent"] is True
    components = meta_.sent[-1]["template"]["components"]
    assert components[0]["type"] == "header" and components[0]["parameters"][0]["document"]["id"] == "media-up-1"


async def test_company_lookup_shows_support_facts_and_no_secrets_or_money(world):
    ac, db, house, owner, *_ = world
    _, agent = await _member(ac, owner, "agent1", "crm_support")
    alpha = (await db.execute(select(m.Tenant).where(m.Tenant.slug == "alpha"))).scalar_one()
    found = data(await ac.get(f"{CRM}/companies?q=alpha", headers=agent))
    assert alpha.id in [c["id"] for c in found]
    assert (await ac.get(f"{CRM}/companies?q=a", headers=agent)).status_code == 422
    assert house.id not in [c["id"] for c in data(await ac.get(f"{CRM}/companies?q=ribdigi", headers=agent))]
    by_admin = data(await ac.get(f"{CRM}/companies?q=admin@alpha", headers=agent))
    assert [c["id"] for c in by_admin] == [alpha.id]
    response = await ac.get(f"{CRM}/companies/{alpha.id}", headers=agent)
    facts = data(response)
    assert facts["company_name"] == alpha.company_name and facts["administrators"]
    text = response.text.lower()
    for forbidden in ("password", "hash", "secret", "totp_secret", "balance", "revenue", "credit_limit", "email_settings", "sms_settings", "token"):
        assert forbidden not in text, forbidden
    assert (await ac.get(f"{CRM}/companies/{house.id}", headers=agent)).status_code == 404
    # A support agent can look, but not ask for deeper access.
    assert (await ac.post(f"{CRM}/companies/{alpha.id}/support-access", headers=agent, json={"reason": "Cashier cannot sign in", "minutes": 30})).status_code == 403


async def test_elevated_access_needs_a_second_person_expires_and_is_recorded(world):
    ac, db, house, owner, *_ = world
    _, tech = await _member(ac, owner, "tech1", "crm_engineer")
    _, boss = await _member(ac, owner, "lead1", "crm_supervisor")
    alpha = (await db.execute(select(m.Tenant).where(m.Tenant.slug == "alpha"))).scalar_one()
    beta = (await db.execute(select(m.Tenant).where(m.Tenant.slug == "beta"))).scalar_one()
    db.add(_user(alpha.id, "stuck@alpha.example.com", "cashier", username="stuck", failed_login_attempts=5))
    await db.commit()
    stuck = (await db.execute(select(m.User).where(m.User.email == "stuck@alpha.example.com"))).scalar_one()

    assert (await ac.post(f"{CRM}/companies/{alpha.id}/support-access", headers=tech, json={"reason": "short", "minutes": 30})).status_code == 422
    assert (await ac.post(f"{CRM}/companies/{alpha.id}/support-access", headers=tech, json={"reason": "Cashier cannot sign in", "minutes": 600})).status_code == 422
    asked = data(await ac.post(f"{CRM}/companies/{alpha.id}/support-access", headers=tech, json={"reason": "Cashier cannot sign in", "minutes": 30}))
    assert asked["status"] == "pending"
    assert (await ac.get(f"{CRM}/support-access/{asked['id']}/users", headers=tech)).status_code == 403
    # An engineer cannot approve, and a supervisor cannot approve their own.
    assert (await ac.post(f"{CRM}/support-access/{asked['id']}/decision", headers=tech, json={"approve": True})).status_code == 403
    mine = data(await ac.post(f"{CRM}/companies/{beta.id}/support-access", headers=boss, json={"reason": "Printer set-up question", "minutes": 15}))
    assert (await ac.post(f"{CRM}/support-access/{mine['id']}/decision", headers=boss, json={"approve": True})).status_code == 403

    granted = data(await ac.post(f"{CRM}/support-access/{asked['id']}/decision", headers=boss, json={"approve": True}))
    assert granted["status"] == "active" and granted["expires_at"]
    users = data(await ac.get(f"{CRM}/support-access/{asked['id']}/users", headers=tech))
    assert stuck.id in [u["id"] for u in users]
    assert all(not any("password" in key or "hash" in key or "secret" in key for key in u) for u in users)
    setup = data(await ac.get(f"{CRM}/support-access/{asked['id']}/setup", headers=tech))
    assert "inventory" in setup["modules"]
    data(await ac.get(f"{CRM}/support-access/{asked['id']}/users/{stuck.id}/sign-ins", headers=tech))
    data(await ac.post(f"{CRM}/support-access/{asked['id']}/users/{stuck.id}/unlock", headers=tech))
    await db.refresh(stuck)
    assert stuck.failed_login_attempts == 0
    # The grant is for one company, and for the person who asked.
    beta_admin = (await db.execute(select(m.User).where(m.User.tenant_id == beta.id))).scalars().first()
    assert (await ac.post(f"{CRM}/support-access/{asked['id']}/users/{beta_admin.id}/unlock", headers=tech)).status_code == 404
    _, tech2 = await _member(ac, owner, "tech2", "crm_engineer")
    assert (await ac.get(f"{CRM}/support-access/{asked['id']}/users", headers=tech2)).status_code == 403

    record = next(g for g in data(await ac.get(f"{CRM}/support-access", headers=boss)) if g["id"] == asked["id"])
    assert [a["action"] for a in record["actions"]] == ["viewed_users", "viewed_setup", "viewed_sign_ins", "unlocked_user"]
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    log = (await ac.get(f"{API}/audit-logs?module=house_crm", headers=admin)).text
    for action in ("support_access_started", "support_viewed_users", "support_unlocked_user"):
        assert action in log
    told = (await ac.get(f"{API}/notifications", headers=admin)).text
    assert "Ribdigi House support has access" in told

    grant = await db.get(m.HcSupportAccess, asked["id"])
    grant.expires_at = grant.expires_at - timedelta(hours=2)
    await db.commit()
    late = await ac.get(f"{CRM}/support-access/{asked['id']}/users", headers=tech)
    assert late.status_code == 403 and late.json()["detail"]["code"] == "NO_SUPPORT_ACCESS"
    from app import house_crm_erp

    assert await house_crm_erp.close_expired(db) == 1
    closed = next(g for g in data(await ac.get(f"{CRM}/support-access", headers=boss)) if g["id"] == asked["id"])
    assert closed["status"] == "expired" and closed["ended_at"]
    assert "support_access_ended" in (await ac.get(f"{API}/audit-logs?module=house_crm", headers=admin)).text
    ended = data(await ac.post(f"{CRM}/support-access/{mine['id']}/end", headers=boss))
    assert ended["status"] == "ended"
