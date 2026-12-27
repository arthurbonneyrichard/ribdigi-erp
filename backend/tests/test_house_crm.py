"""Ribdigi House CRM: who gets in, WhatsApp in and out, contacts, tickets and leads."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
import uuid
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app import house_crm_inbox, house_crm_tickets, house_whatsapp
from app import models as m
from app.rbac import permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers

API = "/api/v1"
CRM = f"{API}/platform/crm"
HOOK = f"{API}/public/whatsapp/webhook"
PASSWORD = "SecurePass123!"
SECRET = "test-app-secret"
TOKEN = "EAAG" + "x" * 40
PHONE_ID = "100200300"


def data(response, status: int = 200):
    assert response.status_code == status, f"{response.request.method} {response.request.url.path}: {response.status_code} {response.text}"
    return response.json()["data"]


class Meta:
    """A stand-in for graph.facebook.com that records what was sent."""

    def __init__(self):
        self.sent: list[dict] = []
        self.fail_send = False
        self.templates = [
            {"name": "ticket_update", "language": "en", "status": "APPROVED", "category": "UTILITY", "components": [{"type": "BODY", "text": "Hello {{1}}, your ticket moved."}]},
            {"name": "promo", "language": "en", "status": "APPROVED", "category": "MARKETING", "components": [{"type": "BODY", "text": "Offer"}]},
            {"name": "draft", "language": "en", "status": "REJECTED", "category": "UTILITY", "components": []},
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "lookaside.fbsbx.com":
            return httpx.Response(200, content=b"%PDF-1.4 quote", headers={"content-type": "application/pdf"})
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if path.endswith("/message_templates"):
            return httpx.Response(200, json={"data": self.templates})
        if path.endswith("/subscribed_apps"):
            return httpx.Response(200, json={"success": True})
        if path.endswith("/messages"):
            if self.fail_send:
                return httpx.Response(400, json={"error": {"message": "Recipient not allowed"}})
            self.sent.append(json.loads(request.content))
            return httpx.Response(200, json={"messages": [{"id": f"wamid.out{len(self.sent)}"}]})
        if path.endswith("/media"):
            return httpx.Response(200, json={"id": "media-up-1"})
        if path.endswith("/media-in-1"):
            return httpx.Response(200, json={"url": "https://lookaside.fbsbx.com/file/1", "mime_type": "application/pdf", "file_size": 14})
        if path.endswith(f"/{PHONE_ID}"):
            return httpx.Response(200, json={"display_phone_number": "+233 53 053 7307", "verified_name": "Ribdigi House", "quality_rating": "GREEN"})
        return httpx.Response(404, json={"error": {"message": "unknown"}})


@pytest.fixture
def meta(monkeypatch):
    fake = Meta()
    monkeypatch.setattr(house_whatsapp, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr("app.config.settings.WHATSAPP_APP_SECRET", SECRET)
    monkeypatch.setattr("app.config.settings.WHATSAPP_VERIFY_TOKEN", "verify-me")
    return fake


def _user(tenant_id: str, email: str, role: str, **extra) -> m.User:
    return m.User(
        tenant_id=tenant_id, email=email, full_name=email.split("@")[0].title(), password_hash=hash_password(PASSWORD),
        role=role, permissions=permissions_for_role(role), email_verified=True, **extra,
    )


async def _login(ac, username: str) -> dict:
    body = data(await ac.post(f"{API}/auth/staff-login", json={"login": username, "password": PASSWORD}))
    return {"Authorization": f"Bearer {body['access_token']}", "X-Tenant-ID": body["user"]["tenant_id"]}


async def _member(ac, owner, username: str, role: str) -> tuple[str, dict]:
    made = data(
        await ac.post(f"{CRM}/team", headers=owner, json={"full_name": username.title(), "email": f"{username}@ribdigi.example.com", "username": username, "password": PASSWORD, "role": role})
    )
    return made["id"], await _login(ac, username)


@pytest.fixture
async def world(client, db_session, meta):
    ac, seed = client
    house = m.Tenant(slug="platform", company_name="Ribdigi House", status="active", industry="retail", package_code="enterprise")
    db_session.add(house)
    await db_session.flush()
    db_session.add(_user(house.id, "owner@ribdigi.example.com", "platform_owner"))
    db_session.add(_user(house.id, "finance@ribdigi.example.com", "platform_finance"))
    await db_session.commit()
    owner = await auth_headers(ac, email="owner@ribdigi.example.com", tenant_slug="platform")
    number = data(
        await ac.post(f"{CRM}/whatsapp/numbers", headers=owner, json={"label": "Main", "waba_id": "999888777", "phone_number_id": PHONE_ID, "access_token": TOKEN})
    )
    return ac, db_session, house, owner, number, meta, seed


def _signed(payload: dict) -> tuple[bytes, dict]:
    raw = json.dumps(payload).encode()
    return raw, {"X-Hub-Signature-256": "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest(), "Content-Type": "application/json"}


def _value(**parts) -> dict:
    return {"object": "whatsapp_business_account", "entry": [{"id": "999888777", "changes": [{"field": "messages", "value": {"metadata": {"phone_number_id": PHONE_ID}, **parts}}]}]}


def _inbound(wa_from: str, text: str | None = "Hello, how much is the ERP?", *, wa_id: str | None = None, at: float | None = None, **message) -> dict:
    body = {"from": wa_from, "id": wa_id or f"wamid.{uuid.uuid4().hex}", "timestamp": str(int(at or time.time())), "type": "text", "text": {"body": text}}
    body.update(message)
    return _value(contacts=[{"wa_id": wa_from, "profile": {"name": "Ama Mensah"}}], messages=[body])


async def _deliver(ac, payload: dict):
    raw, headers = _signed(payload)
    return await ac.post(HOOK, content=raw, headers=headers)


async def _only_conversation(ac, headers) -> dict:
    items = data(await ac.get(f"{CRM}/conversations", headers=headers))["items"]
    assert len(items) == 1, items
    return items[0]


def _crm_routes():
    from app.main import app

    for path, operations in app.openapi()["paths"].items():
        if path.startswith(f"{CRM}/"):
            for method in operations:
                yield method.upper(), re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)


async def test_no_company_account_reaches_any_crm_route(world):
    ac, db, *_ = world
    routes = list(_crm_routes())
    assert len(routes) >= 88
    outsiders = [
        await auth_headers(ac, email=email, tenant_slug="alpha") for email in ("admin@alpha.example.com", "super@alpha.example.com", "cashier@alpha.example.com")
    ]
    finance = await auth_headers(ac, email="finance@ribdigi.example.com", tenant_slug="platform")
    for headers in [*outsiders, finance]:
        for method, path in routes:
            response = await ac.request(method, path, headers=headers, json={} if method in {"POST", "PATCH", "PUT"} else None)
            # 422 would mean the body was read before the person was refused.
            assert response.status_code in {403, 422}, (method, path, response.status_code)
            if method in {"GET", "DELETE"}:
                assert response.status_code == 403, (method, path)
    for method, path in routes:
        assert (await ac.request(method, path)).status_code in {401, 422}, (method, path)


async def test_crm_staff_are_limited_to_the_crm_and_cannot_be_made_by_companies(world):
    ac, db, house, owner, *_ = world
    _, agent = await _member(ac, owner, "support1", "crm_support")
    assert data(await ac.get(f"{CRM}/me", headers=agent))["capabilities"] == ["contacts", "erp_support", "inbox", "tickets"]
    for path in ("/users", "/products", "/customers", "/sales/invoices", "/tenants", "/platform/staff", "/audit-logs", "/support/desk/tickets", "/field/me"):
        assert (await ac.get(f"{API}{path}", headers=agent)).status_code in {403, 404}, path
    assert (await ac.get(f"{CRM}/team", headers=agent)).status_code == 403
    assert (await ac.get(f"{CRM}/whatsapp", headers=agent)).status_code == 403
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    made = await ac.post(f"{API}/users", headers=admin, json={"full_name": "Sneaky", "email": "s@alpha.example.com", "password": PASSWORD, "role": "crm_manager"})
    assert made.status_code in {400, 403, 422}, made.text
    # Nor by editing a user, copying the role into a custom one, or finding it in the role list.
    cashier = data(await ac.post(f"{API}/users", headers=admin, json={"full_name": "Till Person", "email": "till@alpha.example.com", "password": PASSWORD, "role": "cashier"}))
    changed = await ac.patch(f"{API}/users/{cashier['id']}", headers=admin, json={"role": "crm_manager"})
    assert changed.status_code in {400, 403, 422}, changed.text
    cloned = await ac.post(f"{API}/roles", headers=admin, json={"key": "borrowed", "label": "Borrowed", "base_role": "crm_manager"})
    assert cloned.status_code in {400, 403, 404, 422}, cloned.text
    assert "crm_" not in (await ac.get(f"{API}/roles", headers=admin)).text
    sheet = "full_name,email,role,temporary_password\nSneaky Two,s2@alpha.example.com,crm_manager,SecurePass123!\n"
    checked = await ac.post(f"{API}/users/import?dry_run=false", headers=admin, files={"file": ("u.csv", sheet.encode(), "text/csv")})
    assert "s2@alpha.example.com" not in (await ac.get(f"{API}/users", headers=admin)).text, checked.text
    # The same role copied onto another company's workspace still gets nothing.
    alpha = (await db.execute(select(m.Tenant).where(m.Tenant.slug == "alpha"))).scalar_one()
    db.add(_user(alpha.id, "planted@alpha.example.com", "crm_manager", username="planted"))
    await db.commit()
    planted = await _login(ac, "planted")
    assert (await ac.get(f"{CRM}/conversations", headers=planted)).status_code == 403


async def test_webhook_needs_the_verify_token_and_a_valid_signature(world):
    ac, db, *_ = world
    good = await ac.get(HOOK, params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "12345"})
    assert good.status_code == 200 and good.text == "12345"
    assert (await ac.get(HOOK, params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"})).status_code == 403
    raw, headers = _signed(_inbound("233241112222"))
    assert (await ac.post(HOOK, content=raw)).status_code == 401
    assert (await ac.post(HOOK, content=raw + b" ", headers=headers)).status_code == 401
    assert (await ac.post(HOOK, content=raw, headers={**headers, "X-Hub-Signature-256": "sha256=" + "0" * 64})).status_code == 401
    assert await db.scalar(select(func.count()).select_from(m.HcMessage)) == 0


async def test_an_incoming_message_makes_one_contact_and_one_thread(world):
    ac, db, house, owner, *_ = world
    payload = _inbound("233241112222", wa_id="wamid.first")
    data(await _deliver(ac, payload))
    assert data(await _deliver(ac, payload))["duplicate"] is True
    # Meta may repeat a message inside a different batch.
    again = _inbound("233241112222", wa_id="wamid.first")
    again["entry"][0]["id"] = "other"
    data(await _deliver(ac, again))
    thread = await _only_conversation(ac, owner)
    assert thread["name"] == "Ama Mensah" and thread["phone"] == "+233241112222"
    assert thread["unread_count"] == 1 and thread["window_open"] and thread["is_new"]
    assert await db.scalar(select(func.count()).select_from(m.HcContact)) == 1
    before = data(await ac.get(f"{CRM}/inbox/version", headers=owner))["version"]
    data(await _deliver(ac, _inbound("233241112222", "Are you there?")))
    assert data(await ac.get(f"{CRM}/inbox/version", headers=owner))["version"] != before
    seen = data(await ac.get(f"{CRM}/conversations/{thread['id']}", headers=owner))
    assert [x["body"] for x in seen["messages"]] == ["Hello, how much is the ERP?", "Are you there?"]
    data(await ac.post(f"{CRM}/conversations/{thread['id']}/read", headers=owner))
    assert (await _only_conversation(ac, owner))["unread_count"] == 0


async def test_replies_are_sent_once_and_receipts_only_move_forward(world):
    ac, db, house, owner, number, meta, _ = world
    data(await _deliver(ac, _inbound("233241112222")))
    thread = await _only_conversation(ac, owner)
    body = {"client_ref": "ref-00000001", "text": "Thank you for writing."}
    first = data(await ac.post(f"{CRM}/conversations/{thread['id']}/messages", headers=owner, json=body))
    again = data(await ac.post(f"{CRM}/conversations/{thread['id']}/messages", headers=owner, json=body))
    assert first["id"] == again["id"] and first["status"] == "sent" and len(meta.sent) == 1
    assert meta.sent[0]["to"] == "233241112222" and meta.sent[0]["text"]["body"] == "Thank you for writing."
    stamp = str(int(time.time()))
    for state in ("read", "delivered", "failed", "sent"):
        data(await _deliver(ac, _value(statuses=[{"id": first["wa_message_id"], "status": state, "timestamp": stamp}])))
    last = data(await ac.get(f"{CRM}/conversations/{thread['id']}", headers=owner))["messages"][-1]
    assert last["status"] == "read" and last["error"] is None
    meta.fail_send = True
    failed = data(await ac.post(f"{CRM}/conversations/{thread['id']}/messages", headers=owner, json={"client_ref": "ref-00000002", "text": "Hi"}))
    assert failed["status"] == "failed" and "not allowed" in failed["error"]


async def test_after_24_hours_only_approved_templates_and_marketing_needs_consent(world):
    ac, db, house, owner, number, meta, _ = world
    data(await _deliver(ac, _inbound("233241112222", at=time.time() - 26 * 3600)))
    thread = await _only_conversation(ac, owner)
    url = f"{CRM}/conversations/{thread['id']}/messages"
    late = await ac.post(url, headers=owner, json={"client_ref": "ref-late0001", "text": "Hello"})
    assert late.status_code == 409 and late.json()["detail"]["code"] == "WINDOW_CLOSED"
    assert [t["name"] for t in data(await ac.get(f"{CRM}/conversations/{thread['id']}/templates", headers=owner))] == ["ticket_update", "promo"]
    rejected = await ac.post(url, headers=owner, json={"client_ref": "ref-late0002", "template_name": "draft", "template_language": "en"})
    assert rejected.status_code == 422
    short = await ac.post(url, headers=owner, json={"client_ref": "ref-late0003", "template_name": "ticket_update", "template_language": "en"})
    assert short.status_code == 422
    sent = data(await ac.post(url, headers=owner, json={"client_ref": "ref-late0004", "template_name": "ticket_update", "template_language": "en", "template_params": ["Ama"]}))
    assert sent["status"] == "sent" and sent["body"] == "Hello Ama, your ticket moved."
    promo = {"template_name": "promo", "template_language": "en"}
    no_consent = await ac.post(url, headers=owner, json={"client_ref": "ref-promo001", **promo})
    assert no_consent.json()["detail"]["code"] == "NO_MARKETING_CONSENT"
    data(await ac.patch(f"{CRM}/contacts/{thread['contact_id']}", headers=owner, json={"marketing_consent": True}))
    data(await ac.post(url, headers=owner, json={"client_ref": "ref-promo002", **promo}))
    data(await _deliver(ac, _inbound("233241112222", "STOP")))
    stopped = await ac.post(url, headers=owner, json={"client_ref": "ref-promo003", **promo})
    assert stopped.json()["detail"]["code"] == "NO_MARKETING_CONSENT"
    # Staff ticking consent again cannot override the customer's own STOP.
    data(await ac.patch(f"{CRM}/contacts/{thread['contact_id']}", headers=owner, json={"marketing_consent": True}))
    still = await ac.post(url, headers=owner, json={"client_ref": "ref-promo004", **promo})
    assert still.status_code == 409


async def test_files_in_and_out_are_kept_and_served_safely(world):
    ac, db, house, owner, number, meta, _ = world
    incoming = _inbound("233241112222", type="document", document={"id": "media-in-1", "mime_type": "application/pdf", "filename": "quote.pdf"})
    data(await _deliver(ac, incoming))
    thread = await _only_conversation(ac, owner)
    assert await house_crm_inbox.keep_pending_media(db) == 1
    await db.commit()
    message = data(await ac.get(f"{CRM}/conversations/{thread['id']}", headers=owner))["messages"][0]
    served = await ac.get(f"{CRM}/messages/{message['id']}/media", headers=owner)
    assert served.status_code == 200 and served.content.startswith(b"%PDF")
    assert served.headers["content-disposition"].startswith("attachment")
    sent = data(
        await ac.post(
            f"{CRM}/conversations/{thread['id']}/files", headers=owner, data={"client_ref": "ref-file0001", "caption": "Our price list"},
            files={"upload": ("prices.pdf", b"%PDF-1.4 prices", "application/pdf")},
        )
    )
    assert sent["status"] == "sent" and meta.sent[-1]["document"] == {"id": "media-up-1", "caption": "Our price list", "filename": "prices.pdf"}
    refused = await ac.post(
        f"{CRM}/conversations/{thread['id']}/files", headers=owner, data={"client_ref": "ref-file0002"},
        files={"upload": ("x.html", b"<script>1</script>", "text/html")},
    )
    assert refused.status_code == 422


async def test_each_role_sees_only_its_conversations(world):
    ac, db, house, owner, *_ = world
    support_id, support = await _member(ac, owner, "support1", "crm_support")
    _, sales = await _member(ac, owner, "sales1", "crm_sales")
    engineer_id, engineer = await _member(ac, owner, "tech1", "crm_engineer")
    data(await _deliver(ac, _inbound("233241112222")))
    thread = await _only_conversation(ac, owner)
    assert data(await ac.get(f"{CRM}/conversations", headers=owner, params={"view": "unread"}))["total"] == 1
    data(await ac.post(f"{CRM}/conversations/{thread['id']}/read", headers=owner))
    assert data(await ac.get(f"{CRM}/conversations", headers=owner, params={"view": "unread"}))["total"] == 0
    assert data(await ac.get(f"{CRM}/conversations", headers=engineer))["total"] == 0
    data(await ac.patch(f"{CRM}/conversations/{thread['id']}", headers=owner, json={"department": "support"}))
    assert data(await ac.get(f"{CRM}/conversations", headers=sales))["total"] == 0
    assert (await ac.get(f"{CRM}/conversations/{thread['id']}", headers=sales)).status_code == 404
    assert (await ac.post(f"{CRM}/conversations/{thread['id']}/messages", headers=sales, json={"client_ref": "ref-sales001", "text": "x"})).status_code == 404
    # An agent takes it, then hands it to the engineer; it leaves the agent's list.
    data(await ac.patch(f"{CRM}/conversations/{thread['id']}", headers=support, json={"assignee_id": support_id}))
    data(await ac.post(f"{CRM}/conversations/{thread['id']}/notes", headers=support, json={"body": "Printer fault, needs a visit"}))
    data(await ac.patch(f"{CRM}/conversations/{thread['id']}", headers=support, json={"assignee_id": engineer_id}))
    assert data(await ac.get(f"{CRM}/conversations", headers=support))["total"] == 0
    assert data(await ac.get(f"{CRM}/conversations", headers=engineer))["total"] == 1
    assert (await ac.patch(f"{CRM}/conversations/{thread['id']}", headers=support, json={"assignee_id": support_id})).status_code == 404
    # Switching an account off ends its session and frees its work.
    data(await ac.patch(f"{CRM}/team/{engineer_id}", headers=owner, json={"is_active": False}))
    assert (await ac.get(f"{CRM}/conversations", headers=engineer)).status_code == 401
    assert (await _only_conversation(ac, owner))["assignee_id"] is None


async def test_contacts_match_companies_refuse_duplicates_and_merge(world):
    ac, db, house, owner, *_ = world
    alpha = (await db.execute(select(m.Tenant).where(m.Tenant.slug == "alpha"))).scalar_one()
    alpha.phone = "024 999 0000"
    await db.commit()
    data(await _deliver(ac, _inbound("233249990000")))
    matched = await _only_conversation(ac, owner)
    assert matched["category"] == "erp_tenant" and matched["business_name"] == alpha.company_name
    other = data(await ac.post(f"{CRM}/contacts", headers=owner, json={"name": "Kofi Boateng", "phone": "0201234567", "notes": "Met at the fair"}))
    assert other["phone"] == "+233201234567"
    duplicate = await ac.post(f"{CRM}/contacts", headers=owner, json={"name": "Kofi B", "phone": "+233 20 123 4567"})
    assert duplicate.status_code == 409 and duplicate.json()["detail"]["contact_id"] == other["id"]
    data(await ac.post(f"{CRM}/contacts/{other['id']}/merge", headers=owner, json={"into_id": matched["contact_id"]}))
    assert data(await ac.get(f"{CRM}/contacts", headers=owner))["total"] == 1
    # A message from the merged number lands on the surviving record.
    data(await _deliver(ac, _inbound("233201234567", "It is Kofi")))
    thread = await _only_conversation(ac, owner)
    assert thread["contact_id"] == matched["contact_id"] and thread["unread_count"] == 2


async def test_support_tickets_from_chat_with_deadlines_assignment_and_escalation(world):
    ac, db, house, owner, *_ = world
    _, support = await _member(ac, owner, "support1", "crm_support")
    engineer_id, engineer = await _member(ac, owner, "tech1", "crm_engineer")
    data(await _deliver(ac, _inbound("233241112222", "Our receipt printer stopped")))
    thread = await _only_conversation(ac, owner)
    made = data(
        await ac.post(
            f"{CRM}/tickets", headers=support,
            json={"contact_id": thread["contact_id"], "conversation_id": thread["id"], "subject": "Printer stopped", "description": "Receipts do not print", "category": "hardware", "priority": "urgent", "source": "whatsapp"},
        )
    )
    assert re.match(r"^RIB-\d{4}-\d{6}$", made["reference"])
    url = f"{CRM}/tickets/{made['id']}"
    ticket = data(await ac.get(url, headers=support))["ticket"]
    due = datetime.fromisoformat(ticket["resolution_due_at"].rstrip("Z")) - datetime.fromisoformat(ticket["created_at"].rstrip("Z"))
    assert due == timedelta(hours=4) and ticket["source"] == "whatsapp" and not ticket["overdue"]
    assert (await ac.get(url, headers=engineer)).status_code == 404
    assert (await ac.patch(url, headers=support, json={"assignee_user_id": engineer_id})).status_code == 403
    data(await ac.patch(url, headers=owner, json={"assignee_user_id": engineer_id}))
    data(await ac.post(f"{url}/replies", headers=engineer, json={"body": "I am looking at it now"}))
    data(await ac.post(f"{url}/notes", headers=engineer, json={"body": "Driver was removed"}))
    data(await ac.post(f"{url}/escalate", headers=engineer, json={"body": "Needs a site visit"}))
    ticket = data(await ac.get(url, headers=engineer))["ticket"]
    assert ticket["first_response_at"] and ticket["escalated"]
    row = await db.get(m.SupportTicket, made["id"])
    row.resolution_due_at = datetime.utcnow() - timedelta(minutes=1)
    await db.commit()
    assert data(await ac.get(f"{CRM}/tickets", headers=owner, params={"view": "overdue"}))["total"] == 1
    assert data(await ac.get(f"{CRM}/tickets", headers=owner, params={"view": "critical"}))["total"] == 1
    assert await house_crm_tickets.alert_overdue(db) == 1
    assert await house_crm_tickets.alert_overdue(db) == 0
    await db.commit()
    assert (await ac.patch(url, headers=engineer, json={"satisfaction_rating": 5})).status_code == 409
    data(await ac.patch(url, headers=engineer, json={"status": "resolved"}))
    data(await ac.patch(url, headers=engineer, json={"satisfaction_rating": 5}))
    assert data(await ac.get(f"{CRM}/tickets", headers=owner, params={"view": "critical"}))["total"] == 0
    # No company can see a ticket Ribdigi House opened itself.
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    assert made["reference"] not in (await ac.get(f"{API}/support/tickets", headers=admin)).text
    assert (await ac.get(f"{API}/support/tickets/{made['id']}", headers=admin)).status_code == 404


async def test_a_company_ticket_appears_in_the_crm_with_a_deadline(world):
    ac, db, house, owner, *_ = world
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    made = data(await ac.post(f"{API}/support/tickets", headers=admin, json={"subject": "Cannot log in", "description": "Password refused", "category": "account_login", "priority": "high"}))["ticket"]
    listed = data(await ac.get(f"{CRM}/tickets", headers=owner))["items"]
    assert [t["id"] for t in listed] == [made["id"]]
    assert listed[0]["source"] == "erp" and listed[0]["customer"] and listed[0]["response_due_at"]


async def test_whatsapp_token_is_never_returned_and_disconnect_removes_it(world):
    ac, db, house, owner, number, meta, _ = world
    status = await ac.get(f"{CRM}/whatsapp", headers=owner)
    assert TOKEN not in status.text and data(status)["numbers"][0]["token_hint"] == "…xxxx"
    stored = (await db.execute(select(m.HcWhatsappNumber))).scalar_one()
    assert TOKEN not in stored.access_token_enc
    data(await _deliver(ac, _inbound("233241112222")))
    data(await ac.post(f"{CRM}/whatsapp/numbers/{number['id']}/disconnect", headers=owner))
    thread = await _only_conversation(ac, owner)
    refused = await ac.post(f"{CRM}/conversations/{thread['id']}/messages", headers=owner, json={"client_ref": "ref-off00001", "text": "x"})
    assert refused.json()["detail"]["code"] == "WHATSAPP_NOT_CONNECTED"


async def test_leads_use_the_field_marketing_pipeline(world):
    ac, db, house, owner, *_ = world
    sales_id, sales = await _member(ac, owner, "sales1", "crm_sales")
    data(await _deliver(ac, _inbound("233241112222")))
    thread = await _only_conversation(ac, owner)
    lead = data(await ac.post(f"{CRM}/contacts/{thread['contact_id']}/lead", headers=sales))
    assert (await ac.post(f"{CRM}/contacts/{thread['contact_id']}/lead", headers=sales)).status_code == 409
    mine = data(await ac.get(f"{CRM}/leads", headers=sales))
    assert mine["total"] == 1 and mine["items"][0]["id"] == lead["id"]
    data(await ac.post(f"{CRM}/leads/{lead['id']}/status", headers=sales, json={"status": "interested"}))
    due = (datetime.utcnow() + timedelta(days=2)).isoformat() + "Z"
    data(await ac.post(f"{CRM}/follow-ups", headers=sales, json={"prospect_id": lead["id"], "due_at": due, "notes": "Send prices"}))
    tasks = data(await ac.get(f"{CRM}/follow-ups", headers=sales))
    assert len(tasks) == 1
    data(await ac.post(f"{CRM}/follow-ups/{tasks[0]['id']}/close", headers=sales, json={"note": "Prices sent"}))
    # The same lead is in the owner's field marketing screens: one pipeline.
    field = data(await ac.get(f"{API}/platform/field-marketing/prospects", headers=owner))
    assert lead["id"] in {row["id"] for row in field["items"]}
    overview = data(await ac.get(f"{CRM}/overview", headers=owner))
    assert overview["leads"] == {"interested": 1} and overview["conversations"]["open"] == 1


async def test_the_exact_requests_the_screens_send_are_accepted(world):
    """Each body below is built the way the /crm forms build it, blanks and all."""
    ac, _db, _house, owner, *_ = world

    # Add customer: untouched blanks are left out.
    made = data(await ac.post(f"{CRM}/contacts", headers=owner, json={"name": "Yaw Darko", "phone": "0244000111", "category": "prospect", "source": "phone"}))
    # Edit customer: every field is sent, blanks as null.
    edit = {key: None for key in ("business_name", "alt_phone", "email", "location", "address", "industry", "sales_owner_id", "support_owner_id", "notes")}
    edit.update(name="Yaw Darko", phone=made["phone"], category="house_customer", source="phone", marketing_consent=True)
    assert data(await ac.patch(f"{CRM}/contacts/{made['id']}", headers=owner, json=edit))["marketing_consent"] is True

    # New lead.
    lead = data(await ac.post(f"{CRM}/leads", headers=owner, json={
        "business_name": "Darko Stores", "contact_name": "Yaw", "phone": "0244000111", "location": "Kumasi",
        "interested_in": "Ribdigi ERP", "potential_value": 2500, "note": "Walked in",
    }))
    data(await ac.post(f"{CRM}/leads/{lead['id']}/status", headers=owner, json={"status": "contacted", "note": None}))
    staff = data(await ac.get(f"{CRM}/staff", headers=owner))
    data(await ac.post(f"{CRM}/leads/{lead['id']}/assign", headers=owner, json={"assigned_to": staff[0]["id"]}))
    listed = data(await ac.get(f"{CRM}/leads?limit=200", headers=owner))["items"][0]
    assert {"assigned_to_name", "potential_value", "next_follow_up_at", "interested_in", "reference"} <= set(listed)

    # Follow-up: a datetime-local value turned into ISO with a Z, then marked done.
    due = (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    data(await ac.post(f"{CRM}/follow-ups", headers=owner, json={"prospect_id": lead["id"], "due_at": due, "notes": None}))
    task = data(await ac.get(f"{CRM}/follow-ups", headers=owner))[0]
    assert task["business_name"] == "Darko Stores" and task["due_at"]
    data(await ac.post(f"{CRM}/follow-ups/{task['id']}/close", headers=owner, json={"note": "Called back"}))

    # Quick replies.
    quick = data(await ac.post(f"{CRM}/quick-replies", headers=owner, json={"title": "Greeting", "body": "Hello, how can we help?"}))
    assert data(await ac.get(f"{CRM}/quick-replies", headers=owner))[0]["id"] == quick["id"]
    data(await ac.delete(f"{CRM}/quick-replies/{quick['id']}", headers=owner))

    # Ticket: create, change each box, reply, note, escalate, then rate.
    ticket = data(await ac.post(f"{CRM}/tickets", headers=owner, json={
        "subject": "Till is slow", "description": "Since Monday", "category": "erp_technical", "priority": "normal",
        "source": "phone", "contact_id": made["id"], "conversation_id": None,
    }))
    path = f"{CRM}/tickets/{ticket['id']}"
    for change in ({"priority": "high"}, {"assignee_user_id": staff[0]["id"]}, {"assignee_user_id": None}, {"status": "in_progress"}):
        data(await ac.patch(path, headers=owner, json=change))
    for action in ("replies", "notes", "escalate"):
        data(await ac.post(f"{path}/{action}", headers=owner, json={"body": "Looking into it"}))
    data(await ac.patch(path, headers=owner, json={"status": "resolved"}))
    data(await ac.patch(path, headers=owner, json={"satisfaction_rating": 4}))

    # "Show more" and the paging the lists ask for.
    for query in ("conversations?view=all&limit=100", "tickets?view=all&limit=100", "contacts?limit=50&offset=0", "contacts?limit=8&q=Yaw"):
        data(await ac.get(f"{CRM}/{query}", headers=owner))

    # Team: change role, set a new password, switch off and on.
    member, _ = await _member(ac, owner, "kojo.sales", "crm_sales")
    for change in ({"role": "crm_support"}, {"password": "AnotherPass456!"}, {"is_active": False}, {"is_active": True}):
        data(await ac.patch(f"{CRM}/team/{member}", headers=owner, json=change))
