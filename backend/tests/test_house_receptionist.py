"""The AI receptionist on WhatsApp, with stand-ins for both Meta and Claude."""

from __future__ import annotations

import json

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import house_receptionist
from app import models as m
from tests.test_house_crm import CRM, _deliver, _inbound, _member, _only_conversation, data, meta, world  # noqa: F401

ASK = "233241234567"


class Claude:
    """A stand-in for the Claude API: records each request and answers in the agreed shape."""

    def __init__(self):
        self.requests: list[dict] = []
        self.answer: dict = {}
        self.stop_reason = "end_turn"
        self.status = 200
        self.during = None  # an async action that happens while the model is "thinking"

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        if self.during:
            action, self.during = self.during, None
            await action()
        if self.status != 200:
            return httpx2.Response(self.status, json={"type": "error", "error": {"type": "api_error", "message": "down"}})
        answer = {
            "reply": "Bronze is one package for one store.", "hand_over": False, "hand_over_reason": "",
            "person_name": "", "business_name": "", "wants_demo": False, "demo_notes": "", **self.answer,
        }
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
            "content": [{"type": "text", "text": json.dumps(answer)}], "stop_reason": self.stop_reason,
            "stop_sequence": None, "usage": {"input_tokens": 900, "output_tokens": 60},
        })


@pytest.fixture
def claude(monkeypatch, db_engine):
    fake = Claude()
    monkeypatch.setattr(house_receptionist, "transport", httpx2.MockTransport(fake))
    monkeypatch.setattr(house_receptionist, "SessionLocal", async_sessionmaker(db_engine, expire_on_commit=False))
    monkeypatch.setattr("app.config.settings.ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setattr("app.config.settings.RECEPTIONIST_DELAY_SECONDS", 0.0)
    return fake


async def _switch_on(ac, owner, **extra):
    body = {"enabled": True, "knowledge": "Ribdigi House is in Ghana. Office hours are 8 to 5.", **extra}
    return data(await ac.put(f"{CRM}/receptionist", headers=owner, json=body))


async def _thread(ac, owner) -> dict:
    conversation = await _only_conversation(ac, owner)
    return data(await ac.get(f"{CRM}/conversations/{conversation['id']}", headers=owner))


async def test_it_stays_silent_until_switched_on(world, claude):
    ac, _, _, owner, _, meta_api, _ = world
    assert data(await ac.get(f"{CRM}/receptionist", headers=owner))["enabled"] is False
    await _deliver(ac, _inbound(ASK))
    assert claude.requests == [] and meta_api.sent == []


async def test_it_answers_once_says_it_is_automated_and_keeps_the_details(world, claude):
    ac, db, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)
    claude.answer = {"person_name": "Ama", "business_name": "Ama Stores"}
    payload = _inbound(ASK, wa_id="wamid.one")
    await _deliver(ac, payload)
    await _deliver(ac, payload)  # Meta sends the same delivery again

    assert len(claude.requests) == 1 and len(meta_api.sent) == 1
    sent = meta_api.sent[0]["text"]["body"]
    assert sent.startswith(house_receptionist.DISCLOSURE) and "Bronze is one package" in sent
    request = claude.requests[0]
    assert request["messages"] == [{"role": "user", "content": "Hello, how much is the ERP?"}]
    assert "Office hours are 8 to 5." in request["system"] and request["fallbacks"] == "default"
    assert request["output_config"]["format"]["schema"]["additionalProperties"] is False

    thread = await _thread(ac, owner)
    assert thread["contact"]["business_name"] == "Ama Stores"
    assert [x["sent_by"] for x in thread["messages"] if x["direction"] == "out"] == ["AI receptionist"]
    # Staff reports and the "not answered yet" list still treat it as waiting for a person.
    assert thread["conversation"]["is_new"] is True and thread["conversation"]["unread_count"] == 1
    assert data(await ac.get(f"{CRM}/receptionist", headers=owner))["usage"]["input_tokens"] == 900

    claude.answer = {}
    await _deliver(ac, _inbound(ASK, "And for two shops?"))
    assert not meta_api.sent[-1]["text"]["body"].startswith(house_receptionist.DISCLOSURE)
    assert [turn["role"] for turn in claude.requests[-1]["messages"]] == ["user", "assistant", "user"]


async def test_a_demo_request_becomes_a_lead_and_a_follow_up(world, claude):
    ac, db, _, owner, _, _, _ = world
    await _switch_on(ac, owner)
    claude.answer = {"business_name": "Ama Stores", "wants_demo": True, "demo_notes": "Monday morning"}
    await _deliver(ac, _inbound(ASK, "Can someone show me on Monday?"))
    await _deliver(ac, _inbound(ASK, "Morning please"))
    assert [p.business_name for p in (await db.execute(select(m.MktProspect))).scalars()] == ["Ama Stores"]
    tasks = (await db.execute(select(m.MktTask))).scalars().all()
    assert len(tasks) == 1 and "Monday morning" in tasks[0].notes


async def test_handing_over_and_staff_replies_silence_it(world, claude):
    ac, _, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)
    claude.answer = {"hand_over": True, "hand_over_reason": "Wants a person", "reply": "A colleague will reply."}
    await _deliver(ac, _inbound(ASK, "Let me talk to a human"))
    conversation = await _only_conversation(ac, owner)
    assert conversation["ai_paused"] is True and conversation["ai_note"] == "Wants a person"
    await _deliver(ac, _inbound(ASK, "Hello?"))
    assert len(claude.requests) == 1 and len(meta_api.sent) == 1

    data(await ac.patch(f"{CRM}/conversations/{conversation['id']}", headers=owner, json={"ai_paused": False}))
    claude.answer = {}
    await _deliver(ac, _inbound(ASK, "What are your hours?"))
    assert len(meta_api.sent) == 2
    data(await ac.post(f"{CRM}/conversations/{conversation['id']}/messages", headers=owner, json={"client_ref": "staff-reply-1", "text": "Kofi here."}))
    await _deliver(ac, _inbound(ASK, "Thanks Kofi"))
    assert len(claude.requests) == 2


async def test_a_staff_reply_while_it_is_thinking_wins(world, claude):
    ac, _, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)

    async def staff_replies():
        conversation = await _only_conversation(ac, owner)
        data(await ac.post(f"{CRM}/conversations/{conversation['id']}/messages", headers=owner, json={"client_ref": "staff-reply-2", "text": "I have this."}))

    claude.during = staff_replies
    await _deliver(ac, _inbound(ASK))
    assert [x["text"]["body"] for x in meta_api.sent] == ["I have this."]


@pytest.mark.parametrize("problem", ["service down", "refused"])
async def test_when_the_model_fails_staff_get_the_chat_and_nothing_is_sent(world, claude, problem):
    ac, _, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)
    if problem == "service down":
        claude.status = 500
    else:
        claude.stop_reason = "refusal"
    await _deliver(ac, _inbound(ASK))
    assert meta_api.sent == []
    assert (await _only_conversation(ac, owner))["ai_paused"] is True


async def test_stop_files_and_the_daily_limit(world, claude):
    ac, _, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner, max_per_day=1)
    await _deliver(ac, _inbound(ASK, "STOP"))
    assert claude.requests == [] and meta_api.sent == []
    await _deliver(ac, _inbound("233200000001", None, type="image", image={"id": "media-in-1", "mime_type": "image/jpeg"}))
    assert claude.requests == [] and meta_api.sent[-1]["text"]["body"].endswith(house_receptionist.HOLDING)
    await _deliver(ac, _inbound("233200000002"))
    assert claude.requests == []  # the one allowed turn went on the picture


async def test_the_sweep_answers_what_the_webhook_missed(world, claude, monkeypatch):
    ac, db, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)

    async def lost(_ids):
        return None

    monkeypatch.setattr(house_receptionist, "answer_soon", lost)
    await _deliver(ac, _inbound(ASK))
    conversation = (await db.execute(select(m.HcConversation))).scalar_one()
    assert await house_receptionist.answer_conversation(db, conversation.id) == "sent"
    assert await house_receptionist.answer_conversation(db, conversation.id) == "skipped"
    assert await house_receptionist.run_due(db) == 0 and len(meta_api.sent) == 1


async def test_trying_it_out_sends_nothing_and_needs_the_right(world, claude):
    ac, _, _, owner, _, meta_api, _ = world
    body = {"knowledge": "We are open 8 to 5.", "messages": [{"who": "customer", "text": "Are you open?"}]}
    assert data(await ac.post(f"{CRM}/receptionist/try", headers=owner, json=body))["reply"]
    assert meta_api.sent == []


async def test_it_cannot_be_switched_on_without_a_key_or_facts(world, claude, monkeypatch):
    ac, _, _, owner, _, _, _ = world
    on = {"enabled": True, "knowledge": "Facts"}
    assert (await ac.put(f"{CRM}/receptionist", headers=owner, json={**on, "knowledge": ""})).status_code == 422
    monkeypatch.setattr("app.config.settings.ANTHROPIC_API_KEY", "")
    assert (await ac.put(f"{CRM}/receptionist", headers=owner, json=on)).status_code == 409


async def test_a_quick_burst_gets_one_reply_to_all_of_it(world, claude, monkeypatch):
    ac, db, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)
    real, waiting = house_receptionist.answer_soon, []

    async def later(ids):
        waiting.append(ids)

    monkeypatch.setattr(house_receptionist, "answer_soon", later)
    for text in ("Hi", "I have a shop", "How much?"):
        await _deliver(ac, _inbound(ASK, text))
    for ids in waiting:
        await real(ids)
    assert [r["messages"][-1]["content"] for r in claude.requests] == ["Hi\nI have a shop\nHow much?"]
    assert len(meta_api.sent) == 1


async def test_a_new_message_while_it_is_thinking_replaces_the_answer(world, claude):
    ac, _, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)

    async def writes_again():
        claude.answer = {"reply": "Newer answer."}
        await _deliver(ac, _inbound(ASK, "Actually, for a restaurant"))

    claude.during = writes_again
    claude.answer = {"reply": "Newer answer."}
    await _deliver(ac, _inbound(ASK))
    assert len(claude.requests) == 2 and len(meta_api.sent) == 1


async def test_the_given_name_is_noted_and_an_owned_customer_is_left_alone(world, claude):
    ac, db, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)
    claude.answer = {"person_name": "Akosua Boateng"}
    await _deliver(ac, _inbound(ASK))
    thread = await _thread(ac, owner)
    assert thread["contact"]["name"] == "Ama Mensah"
    assert any(x["body"] == "They gave their name as Akosua Boateng" for x in thread["messages"])

    staff = (await db.execute(select(m.User).where(m.User.email == "owner@ribdigi.example.com"))).scalar_one()
    db.add(m.HcContact(tenant_id=staff.tenant_id, name="Kofi", phone="+233200000009", phone_key="233200000009", sales_owner_id=staff.id))
    await db.commit()
    await _deliver(ac, _inbound("233200000009"))
    assert len(meta_api.sent) == 1 and len(claude.requests) == 1


async def test_a_duplicate_lead_does_not_stop_the_reply(world, claude):
    ac, db, _, owner, _, meta_api, _ = world
    await _switch_on(ac, owner)
    claude.answer = {"business_name": "Ama Stores", "wants_demo": True}
    await _deliver(ac, _inbound(ASK, "Show me please"))
    claude.answer = {"business_name": "Ama Stores", "wants_demo": True}
    await _deliver(ac, _inbound("233200000010", "Show me too"))
    notes = (await db.execute(select(m.HcMessage.body).where(m.HcMessage.body.like("Demo requested%")))).scalars().all()
    assert len(meta_api.sent) == 2 and any("please add one" in note for note in notes)


async def test_merging_two_chats_keeps_the_ai_records(world, claude):
    ac, db, _, owner, _, _, _ = world
    await _switch_on(ac, owner)
    await _deliver(ac, _inbound(ASK))
    await _deliver(ac, _inbound("233200000011"))
    first, second = (await db.execute(select(m.HcContact).where(m.HcContact.phone_key.in_((ASK, "233200000011"))).order_by(m.HcContact.phone_key.desc()))).scalars().all()
    data(await ac.post(f"{CRM}/contacts/{second.id}/merge", headers=owner, json={"into_id": first.id}))
    kept = (await db.execute(select(m.HcConversation.id))).scalars().all()
    turns = (await db.execute(select(m.HcAiTurn.conversation_id))).scalars().all()
    assert len(kept) == 1 and turns == [kept[0]] * 2


async def test_only_settings_rights_open_it(world, claude):
    ac, _, _, owner, _, _, _ = world
    _, agent = await _member(ac, owner, "efua", "crm_support")
    assert (await ac.get(f"{CRM}/receptionist", headers=agent)).status_code == 403
    assert (await ac.put(f"{CRM}/receptionist", headers=agent, json={"enabled": False, "knowledge": "x"})).status_code == 403
