"""CRM templates, campaigns and automation."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import house_crm_automation as automation
from app import house_crm_campaigns as campaigns
from app import models as m
from app.house_crm_contacts import utcnow
from tests.conftest import needs_postgres
from tests.test_house_crm import CRM, _deliver, _inbound, _member, _only_conversation, data, meta, world  # noqa: F401


def _promo(meta_):
    return next(t for t in meta_.templates if t["name"] == "promo")


async def _contact(ac, owner, name, phone, **extra):
    return data(await ac.post(f"{CRM}/contacts", headers=owner, json={"name": name, "phone": phone, **extra}))


async def _campaign(ac, headers, number, **extra):
    body = {"name": "December offer", "category": "special_offer", "number_id": number["id"], "template_name": "promo", "template_language": "en", **extra}
    return data(await ac.post(f"{CRM}/campaigns", headers=headers, json=body))


def _params(meta_):
    text = next(c["text"] for c in _promo(meta_)["components"] if c["type"] == "BODY")
    return ["{first_name}"] * text.count("{{")


async def test_a_template_is_drafted_submitted_and_follows_what_meta_says(world):
    ac, db, house, owner, number, meta_, _seed = world
    draft = {"number_id": number["id"], "name": "order_ready", "category": "UTILITY", "body": "Hello {{1}}, your order {{2}} is ready.", "examples": ["Ama", "A-12"]}
    assert (await ac.post(f"{CRM}/templates", headers=owner, json={**draft, "examples": ["Ama"]})).status_code == 422
    assert (await ac.post(f"{CRM}/templates", headers=owner, json={**draft, "name": "Order Ready"})).status_code == 422
    assert (await ac.post(f"{CRM}/templates", headers=owner, json={**draft, "body": "Hello {{2}}", "examples": ["Ama"]})).status_code == 422
    row = data(await ac.post(f"{CRM}/templates", headers=owner, json=draft))
    assert row["status"] == "DRAFT" and row["editable"]
    assert (await ac.post(f"{CRM}/templates", headers=owner, json=draft)).status_code == 409
    sent = data(await ac.post(f"{CRM}/templates/{row['id']}/submit", headers=owner, json={"number_id": number["id"]}))
    assert sent["status"] == "PENDING" and not sent["editable"]
    assert (await ac.put(f"{CRM}/templates/{row['id']}", headers=owner, json=draft)).status_code == 409
    waba = (await db.get(m.HcWhatsappNumber, number["id"])).waba_id
    update = {"object": "whatsapp_business_account", "entry": [{"id": waba, "changes": [{"field": "message_template_status_update", "value": {"event": "REJECTED", "message_template_name": "order_ready", "message_template_language": "en", "reason": "INVALID_FORMAT"}}]}]}
    data(await _deliver(ac, update))
    after = next(t for t in data(await ac.get(f"{CRM}/templates", headers=owner)) if t["name"] == "order_ready")
    assert after["status"] == "REJECTED" and after["reason"] == "INVALID_FORMAT" and after["editable"]
    synced = data(await ac.post(f"{CRM}/templates/sync", headers=owner, json={"number_id": number["id"]}))
    assert {"promo", "ticket_update"} <= {t["name"] for t in synced["items"]}


async def test_a_campaign_needs_a_second_person_and_never_reaches_anyone_who_opted_out(world):
    ac, db, house, owner, number, meta_, _seed = world
    _, marketer = await _member(ac, owner, "mark1", "crm_marketing")
    _, manager = await _member(ac, owner, "boss1", "crm_manager")
    yes = await _contact(ac, owner, "Ama Mensah", "0244000001", marketing_consent=True)
    stopped = await _contact(ac, owner, "Kofi Stop", "0244000002", marketing_consent=True)
    await _contact(ac, owner, "No Consent", "0244000003")
    later = await _contact(ac, owner, "Yaw Later", "0244000004", marketing_consent=True)
    row = await db.get(m.HcContact, stopped["id"])
    row.opted_out_at = utcnow()
    await db.commit()

    campaign = await _campaign(ac, marketer, number, params=_params(meta_), unit_cost=0.05)
    shown = data(await ac.get(f"{CRM}/campaigns/{campaign['id']}/preview", headers=marketer))
    assert shown["recipients"] == 2 and shown["left_out"] == {"no_phone": 0, "opted_out": 1, "no_consent": 1}
    data(await ac.post(f"{CRM}/campaigns/{campaign['id']}/submit", headers=marketer))
    # The writer cannot approve, and nothing goes out before approval.
    assert (await ac.post(f"{CRM}/campaigns/{campaign['id']}/decision", headers=marketer, json={"approve": True})).status_code == 403
    count = len(meta_.sent)
    assert await campaigns.run_due(db) == 0 and len(meta_.sent) == count
    approved = data(await ac.post(f"{CRM}/campaigns/{campaign['id']}/decision", headers=manager, json={"approve": True}))
    assert approved["status"] == "scheduled" and approved["recipients"] == 2

    # Someone opts out between approval and sending: they are not messaged.
    gone = await db.get(m.HcContact, later["id"])
    gone.opted_out_at, gone.marketing_consent = utcnow(), False
    await db.commit()
    assert await campaigns.run_due(db) == 1
    assert await campaigns.run_due(db) == 0
    assert len(meta_.sent) == count + 1 and meta_.sent[-1]["to"].endswith("244000001")

    done = data(await ac.get(f"{CRM}/campaigns/{campaign['id']}", headers=marketer))
    assert done["status"] == "done"
    assert (done["results"]["sent"], done["results"]["skipped"], done["results"]["failed"]) == (1, 1, 0)

    message = (await db.execute(select(m.HcMessage).where(m.HcMessage.client_ref.like("c-%")))).scalar_one()
    status = {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {"metadata": {"phone_number_id": "1055551234"}, "statuses": []}}]}]}
    number_row = await db.get(m.HcWhatsappNumber, number["id"])
    status["entry"][0]["changes"][0]["value"] = {
        "metadata": {"phone_number_id": number_row.phone_number_id},
        "statuses": [{"id": message.wa_message_id, "status": "read", "pricing": {"billable": True, "category": "marketing"}}],
    }
    data(await _deliver(ac, status))
    data(await _deliver(ac, _inbound("233244000001", wa_id="wamid.reply1", text="Interested")))
    results = data(await ac.get(f"{CRM}/campaigns/{campaign['id']}", headers=marketer))["results"]
    assert (results["delivered"], results["read"], results["replies"], results["billable"], results["cost"]) == (1, 1, 1, 1, 0.05)
    assert yes["id"]


async def test_campaign_pauses_cancels_and_obeys_meta_limits(world, monkeypatch):
    ac, db, house, owner, number, meta_, _seed = world
    for n in range(3):
        await _contact(ac, owner, f"Person {n}", f"024400010{n}", marketing_consent=True)

    async def start():
        row = await _campaign(ac, owner, number, params=_params(meta_))
        data(await ac.post(f"{CRM}/campaigns/{row['id']}/submit", headers=owner))
        data(await ac.post(f"{CRM}/campaigns/{row['id']}/decision", headers=owner, json={"approve": True}))
        return row["id"]

    first = await start()
    data(await ac.post(f"{CRM}/campaigns/{first}/control?action=pause", headers=owner))
    count = len(meta_.sent)
    assert await campaigns.run_due(db) == 0 and len(meta_.sent) == count
    assert data(await ac.post(f"{CRM}/campaigns/{first}/control?action=cancel", headers=owner))["queue"] == {"skipped": 3}
    assert (await ac.post(f"{CRM}/campaigns/{first}/control?action=resume", headers=owner)).status_code == 409

    from app import house_whatsapp as wa

    real = wa.send_message
    codes: list[int] = [130429]

    async def refusing(*args, **kwargs):
        if codes:
            raise wa.WhatsAppError("Meta says slow down", codes.pop(0))
        return await real(*args, **kwargs)

    monkeypatch.setattr(wa, "send_message", refusing)
    second = await start()
    assert await campaigns.run_due(db) == 0
    queue = data(await ac.get(f"{CRM}/campaigns/{second}", headers=owner))
    assert queue["status"] == "running" and queue["queue"] == {"queued": 3}
    # The one that was refused waits five minutes; the others go now. One of them has stopped marketing.
    codes.append(131050)
    assert await campaigns.run_due(db) == 1
    state = data(await ac.get(f"{CRM}/campaigns/{second}", headers=owner))
    assert state["queue"] == {"queued": 1, "sent": 1, "failed": 1}
    opted = (await db.execute(select(m.HcContact).where(m.HcContact.opted_out_at.is_not(None)))).scalars().all()
    assert len(opted) == 1
    held = (await db.execute(select(m.HcCampaignRecipient).where(m.HcCampaignRecipient.campaign_id == second, m.HcCampaignRecipient.status == "queued"))).scalar_one()
    held.next_try_at = utcnow() - timedelta(seconds=1)
    await db.commit()
    codes.append(131048)
    await campaigns.run_due(db)
    assert data(await ac.get(f"{CRM}/campaigns/{second}", headers=owner))["status"] == "paused"


async def test_a_campaign_with_a_picture_uploads_it_once(world):
    ac, db, house, owner, number, meta_, _seed = world
    meta_.templates.append({"name": "launch", "language": "en", "status": "APPROVED", "category": "MARKETING", "components": [{"type": "HEADER", "format": "IMAGE"}, {"type": "BODY", "text": "We have opened."}]})
    for n in range(2):
        await _contact(ac, owner, f"Guest {n}", f"024400020{n}", marketing_consent=True)
    row = await _campaign(ac, owner, number, template_name="launch")
    refused = await ac.get(f"{CRM}/campaigns/{row['id']}/preview", headers=owner)
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "TEMPLATE_FILE"
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    data(await ac.post(f"{CRM}/campaigns/{row['id']}/media", headers=owner, files={"file": ("shop.png", png, "image/png")}))
    data(await ac.post(f"{CRM}/campaigns/{row['id']}/submit", headers=owner))
    data(await ac.post(f"{CRM}/campaigns/{row['id']}/decision", headers=owner, json={"approve": True}))
    assert await campaigns.run_due(db) == 2
    assert [s["template"]["components"][0]["parameters"][0]["type"] for s in meta_.sent[-2:]] == ["image", "image"]


async def test_automation_acts_once_on_new_events_and_never_on_its_own_records(world):
    ac, db, house, owner, number, meta_, _seed = world
    _, manager = await _member(ac, owner, "boss1", "crm_manager")
    agent_id, agent = await _member(ac, owner, "agent1", "crm_support")
    old = await _contact(ac, owner, "Before Rule", "0244000300")
    rule = data(await ac.post(f"{CRM}/automations", headers=manager, json={
        "name": "Welcome", "trigger": "new_customer", "conditions": {"consent": True},
        "actions": [{"type": "create_lead"}, {"type": "create_followup", "days": 2, "notes": "Say hello"}, {"type": "send_template", "template_name": "promo", "language": "en", "params": _params(meta_)}],
    }))
    assert rule["enabled"] is False
    assert await automation.run_due(db) == 0
    # The writer cannot switch on a rule that messages customers.
    assert (await ac.post(f"{CRM}/automations/{rule['id']}/switch", headers=manager, json={"enabled": True})).status_code == 403
    on = data(await ac.post(f"{CRM}/automations/{rule['id']}/switch", headers=owner, json={"enabled": True}))
    assert on["enabled"] is True
    # A rule that opens a lead-triggered follow on must not fire for leads rules made.
    chain = data(await ac.post(f"{CRM}/automations", headers=manager, json={"name": "Lead alert", "trigger": "new_lead", "actions": [{"type": "notify", "message": "New lead"}]}))
    data(await ac.post(f"{CRM}/automations/{chain['id']}/switch", headers=manager, json={"enabled": True}))

    await _contact(ac, owner, "Efua New", "0244000301", marketing_consent=True)
    await _contact(ac, owner, "No Consent", "0244000302")
    count = len(meta_.sent)
    assert await automation.run_due(db) == 1
    assert await automation.run_due(db) == 0
    runs = data(await ac.get(f"{CRM}/automations/{rule['id']}/runs", headers=manager))
    assert [r["status"] for r in runs] == ["done"] and len(runs[0]["log"]) == 3
    assert len(meta_.sent) == count + 1
    assert data(await ac.get(f"{CRM}/automations/{chain['id']}/runs", headers=manager)) == []
    assert old["id"]
    # Changing a rule switches it off.
    changed = data(await ac.put(f"{CRM}/automations/{rule['id']}", headers=manager, json={"name": "Welcome", "trigger": "new_customer", "actions": [{"type": "notify", "message": "Hi"}]}))
    assert changed["enabled"] is False
    assert (await ac.get(f"{CRM}/automations", headers=agent)).status_code == 403


async def test_automation_retries_then_reports_and_checks_the_author_still_may(world):
    ac, db, house, owner, number, meta_, _seed = world
    manager_id, manager = await _member(ac, owner, "boss1", "crm_manager")
    rule = data(await ac.post(f"{CRM}/automations", headers=manager, json={"name": "Escalate", "trigger": "new_message", "actions": [{"type": "escalate_ticket", "reason": "Customer wrote"}]}))
    data(await ac.post(f"{CRM}/automations/{rule['id']}/switch", headers=manager, json={"enabled": True}))
    data(await _deliver(ac, _inbound("233241119999", wa_id="wamid.auto1")))
    for _ in range(4):
        await automation.run_due(db)
    run = data(await ac.get(f"{CRM}/automations/{rule['id']}/runs", headers=manager))[0]
    assert run["status"] == "failed" and run["attempts"] == 3 and "ticket" in run["error"]

    other = data(await ac.post(f"{CRM}/automations", headers=manager, json={"name": "Assign", "trigger": "new_message", "actions": [{"type": "assign", "user_id": manager_id}]}))
    data(await ac.post(f"{CRM}/automations/{other['id']}/switch", headers=owner, json={"enabled": True}))
    user = await db.get(m.User, manager_id)
    user.role = "crm_support"
    await db.commit()
    data(await _deliver(ac, _inbound("233241118888", wa_id="wamid.auto2")))
    await automation.run_due(db)
    blocked = data(await ac.get(f"{CRM}/automations/{other['id']}/runs", headers=owner))[0]
    assert blocked["status"] in {"pending", "failed"} and "may no longer" in blocked["error"]


async def test_the_sweep_job_runs_campaigns_and_rules(world):
    from app.jobs import job_house_crm_sweep

    result = await job_house_crm_sweep()
    assert result["ok"] is True and result["campaign_sent"] == 0 and result["automation_runs"] == 0


@needs_postgres
async def test_two_workers_never_send_the_same_message_twice(world, db_engine, monkeypatch):
    ac, db, house, owner, number, meta_, _seed = world
    people = 150
    for n in range(people):
        await _contact(ac, owner, f"Bulk {n:03d}", f"0244{n:06d}", marketing_consent=True)
    row = await _campaign(ac, owner, number, params=_params(meta_))
    data(await ac.post(f"{CRM}/campaigns/{row['id']}/submit", headers=owner))
    data(await ac.post(f"{CRM}/campaigns/{row['id']}/decision", headers=owner, json={"approve": True}))
    rule = data(await ac.post(f"{CRM}/automations", headers=owner, json={"name": "Hi", "trigger": "new_customer", "actions": [{"type": "notify", "message": "New"}]}))
    data(await ac.post(f"{CRM}/automations/{rule['id']}/switch", headers=owner, json={"enabled": True}))
    await _contact(ac, owner, "After rule", "0277000000")

    from app import house_whatsapp as wa

    real = wa.send_message

    async def slow(*args, **kwargs):
        await asyncio.sleep(0.01)  # keep both workers in the middle of sending at once
        return await real(*args, **kwargs)

    monkeypatch.setattr(wa, "send_message", slow)
    sessions = async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)

    async def sweep():
        async with sessions() as session:
            sent = await campaigns.run_due(session)
        async with sessions() as session:
            await automation.run_due(session)
        return sent

    before = len(meta_.sent)
    totals = []
    for _ in range(4):
        totals += await asyncio.gather(sweep(), sweep(), sweep())
    to = [message["to"] for message in meta_.sent[before:]]
    assert len(to) == people and len(set(to)) == people and sum(totals) == people
    runs = data(await ac.get(f"{CRM}/automations/{rule['id']}/runs", headers=owner))
    assert [r["status"] for r in runs] == ["done"]
