#!/usr/bin/env python3
"""Load test for the Ribdigi House CRM, against a local API and a throwaway database only.

It fills the database, stands in for Meta on a local port, then drives the busy paths: signed
webhook bursts with repeats, a team polling the shared inbox, replies, the management report and a
campaign. Rate limits stay on, so the figures are what an office would see.

    # 1. a throwaway Postgres, migrated, then the API with:
    #      WHATSAPP_APP_SECRET=loadsecret WHATSAPP_GRAPH_URL=http://127.0.0.1:9199
    # 2. in the same environment (DATABASE_URL, JWT_SECRET_KEY):
    #      python -m loadtest.house_crm --seed --base-url http://127.0.0.1:8200
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import platform
import random
import statistics
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, insert, select

from app import models as m
from app.db import SessionLocal
from app.house_crm_contacts import utcnow
from app.house_whatsapp import encrypt_token
from app.rbac import permissions_for_role
from app.security import hash_password

PASSWORD = "LoadTest-Pass-123!"  # test accounts in a throwaway database
PHONE_ID = "700700700"
LOCAL = {"127.0.0.1", "localhost", "::1"}


# ------------------------------------------------------------------ a stand-in for Meta


class Meta(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _answer(self, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._answer({"data": [{"name": "load_offer", "language": "en", "status": "APPROVED", "category": "MARKETING", "components": [{"type": "BODY", "text": "Season's greetings."}]}]})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._answer({"messages": [{"id": f"wamid.out.{uuid.uuid4().hex}"}]})


class MetaServer(ThreadingHTTPServer):
    request_queue_size = 128


def start_meta(port: int) -> ThreadingHTTPServer:
    server = MetaServer(("127.0.0.1", port), Meta)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ------------------------------------------------------------------ data


async def seed(contacts: int, per_chat: int, agents: int) -> None:
    random.seed(7)
    now = utcnow()
    async with SessionLocal() as db:
        if (await db.execute(select(m.Tenant.id).where(m.Tenant.slug == "platform"))).scalar_one_or_none():
            raise SystemExit("This database already has a platform workspace. Seed only an empty, throwaway database.")
        house = m.Tenant(slug="platform", company_name="Ribdigi House", status="active", industry="retail", package_code="enterprise")
        db.add(house)
        await db.flush()
        secret = hash_password(PASSWORD)
        users = [("owner", "platform_owner")] + [(f"agent{n}", "crm_support") for n in range(agents)]
        for name, role in users:
            db.add(
                m.User(
                    id=str(uuid.uuid4()), tenant_id=house.id, email=f"{name}@load.example.com", username=name, full_name=f"Load {name}",
                    password_hash=secret, role=role, permissions=permissions_for_role(role), email_verified=True,
                )
            )
        number = m.HcWhatsappNumber(
            id=str(uuid.uuid4()), tenant_id=house.id, label="Load", waba_id="111222333", phone_number_id=PHONE_ID, display_phone="+233200000000",
            verified_name="Load", access_token_enc=encrypt_token("EAAG" + "x" * 40), token_hint="xxxx", is_primary=True, status="connected",
        )
        db.add(number)
        await db.flush()
        for start in range(0, contacts, 2000):
            people, chats, messages = [], [], []
            for n in range(start, min(start + 2000, contacts)):
                contact_id, chat_id = str(uuid.uuid4()), str(uuid.uuid4())
                last = now - timedelta(minutes=random.randint(5, 60 * 24 * 60))
                people.append(
                    {"id": contact_id, "tenant_id": house.id, "name": f"Customer {n:06d}", "phone": f"+23324{n:07d}", "phone_key": f"23324{n:07d}",
                     "marketing_consent": n % 10 == 0, "created_at": last, "updated_at": last, "last_contact_at": last}
                )
                chats.append(
                    {"id": chat_id, "tenant_id": house.id, "number_id": number.id, "contact_id": contact_id, "status": "open" if n % 20 == 0 else "resolved",
                     "unread_count": 1 if n % 40 == 0 else 0, "last_message_at": last, "last_inbound_at": last, "last_preview": "Hello", "created_at": last, "updated_at": last}
                )
                for k in range(per_chat):
                    messages.append(
                        {"id": str(uuid.uuid4()), "tenant_id": house.id, "conversation_id": chat_id, "direction": "in" if k % 2 == 0 else "out",
                         "kind": "text", "body": "Message about the ERP", "status": "received" if k % 2 == 0 else "delivered", "created_at": last - timedelta(minutes=per_chat - k)}
                    )
            await db.execute(insert(m.HcContact), people)
            await db.execute(insert(m.HcConversation), chats)
            await db.execute(insert(m.HcMessage), messages)
            await db.commit()
    print(f"seeded {contacts:,} contacts, {contacts * per_chat:,} messages, {agents} agents")


# ------------------------------------------------------------------ driving


class Timings:
    def __init__(self) -> None:
        self.rows: dict[str, list[float]] = {}
        self.errors: dict[str, dict[int, int]] = {}

    async def call(self, name: str, request) -> httpx.Response:
        started = time.perf_counter()
        response = await request
        self.rows.setdefault(name, []).append((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            bucket = self.errors.setdefault(name, {})
            bucket[response.status_code] = bucket.get(response.status_code, 0) + 1
        return response

    def report(self) -> dict:
        out = {}
        for name, values in self.rows.items():
            values = sorted(values)
            out[name] = {
                "requests": len(values), "p50_ms": round(statistics.median(values), 1),
                "p95_ms": round(values[min(len(values) - 1, int(len(values) * 0.95))], 1), "max_ms": round(values[-1], 1),
                "errors": self.errors.get(name, {}),
            }
        return out


def signed(secret: str, sender: str, wa_id: str) -> tuple[bytes, dict]:
    body = {"object": "whatsapp_business_account", "entry": [{"id": "111222333", "changes": [{"field": "messages", "value": {
        "metadata": {"phone_number_id": PHONE_ID}, "contacts": [{"wa_id": sender, "profile": {"name": "Load"}}],
        "messages": [{"from": sender, "id": wa_id, "timestamp": str(int(time.time())), "type": "text", "text": {"body": "Load test message"}}]}}]}]}
    raw = json.dumps(body).encode()
    return raw, {"X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), "Content-Type": "application/json"}


async def sign_in(client: httpx.AsyncClient, name: str) -> dict:
    while True:
        if name == "owner":
            response = await client.post("/api/v1/auth/login", json={"tenant_id": "platform", "email": f"{name}@load.example.com", "password": PASSWORD, "portal": "admin"})
        else:
            response = await client.post("/api/v1/auth/staff-login", json={"login": name, "password": PASSWORD})
        if response.status_code != 429:
            break
        # One address may only sign in so often; wait as a real office would.
        await asyncio.sleep(int(response.headers.get("Retry-After") or 20) + 1)
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


async def webhook_burst(client, timings, secret, run, events: int, concurrency: int) -> dict:
    unique = [f"wamid.load.{run}.{n}" for n in range(int(events * 0.8))]
    sends = unique + random.sample(unique, events - len(unique))  # one in five is Meta sending again
    random.shuffle(sends)
    gate = asyncio.Semaphore(concurrency)

    async def one(wa_id: str):
        index = int(wa_id.rsplit(".", 1)[1])
        raw, headers = signed(secret, f"23324{index % 500:07d}", wa_id)
        async with gate:
            await timings.call("webhook", client.post("/api/v1/public/whatsapp/webhook", content=raw, headers=headers))

    started = time.perf_counter()
    await asyncio.gather(*(one(w) for w in sends))
    seconds = time.perf_counter() - started
    async with SessionLocal() as db:
        stored = await db.scalar(select(func.count()).select_from(m.HcMessage).where(m.HcMessage.wa_message_id.like(f"wamid.load.{run}.%")))
    return {"delivered_events": len(sends), "distinct_messages": len(unique), "stored": stored, "per_second": round(len(sends) / seconds, 1)}


async def inbox_team(client, timings, headers: list[dict], seconds: int) -> None:
    async def agent(auth: dict, offset: float):
        await asyncio.sleep(offset)
        until = time.monotonic() + seconds
        turn = 0
        chats: list = []
        while time.monotonic() < until:
            await timings.call("inbox_check", client.get("/api/v1/platform/crm/inbox/version", headers=auth))
            if turn % 4 == 0:  # every 16 seconds something has changed and the screen reloads
                listing = await timings.call("inbox_list", client.get("/api/v1/platform/crm/conversations?view=open", headers=auth))
                if listing.status_code == 200:
                    data = listing.json()["data"]
                    chats = data.get("items", data) if isinstance(data, dict) else data
                if chats:
                    await timings.call("open_chat", client.get(f"/api/v1/platform/crm/conversations/{random.choice(chats)['id']}", headers=auth))
            turn += 1
            await asyncio.sleep(4)

    await asyncio.gather(*(agent(auth, random.random() * 4) for auth in headers))


async def replies(client, timings, owner: dict, count: int, concurrency: int) -> None:
    listing = (await client.get("/api/v1/platform/crm/conversations?view=open&limit=100", headers=owner)).json()["data"]
    chats = listing.get("items", listing) if isinstance(listing, dict) else listing
    async with SessionLocal() as db:
        recent = (
            await db.execute(select(m.HcConversation.id).where(m.HcConversation.last_inbound_at >= utcnow() - timedelta(hours=20)).limit(count))
        ).scalars().all()
    targets = recent or [c["id"] for c in chats]
    gate = asyncio.Semaphore(concurrency)

    async def one(n: int):
        async with gate:
            await timings.call("reply", client.post(f"/api/v1/platform/crm/conversations/{targets[n % len(targets)]}/messages", headers=owner, json={"client_ref": f"load-{uuid.uuid4().hex}", "text": "Thank you"}))

    await asyncio.gather(*(one(n) for n in range(count)))


async def campaign(client, timings, owner: dict) -> dict:
    async with SessionLocal() as db:
        number = await db.scalar(select(m.HcWhatsappNumber.id))
    made = await timings.call("campaign_save", client.post("/api/v1/platform/crm/campaigns", headers=owner, json={"name": "Load", "category": "event", "number_id": number, "template_name": "load_offer"}))
    made.raise_for_status()
    campaign_id = made.json()["data"]["id"]
    (await timings.call("campaign_submit", client.post(f"/api/v1/platform/crm/campaigns/{campaign_id}/submit", headers=owner))).raise_for_status()
    approved = await timings.call("campaign_approve", client.post(f"/api/v1/platform/crm/campaigns/{campaign_id}/decision", headers=owner, json={"approve": True}))
    approved.raise_for_status()
    from app import house_crm_campaigns

    started = time.perf_counter()
    async with SessionLocal() as db:
        sent = await house_crm_campaigns.run_due(db)
    seconds = time.perf_counter() - started
    return {"recipients": approved.json()["data"]["recipients"], "sent_in_one_pass": sent, "pass_seconds": round(seconds, 1)}


async def main(args) -> int:
    if urlparse(args.base_url).hostname not in LOCAL:
        print("This test only runs against a local API with a throwaway database.")
        return 2
    meta = start_meta(args.meta_port)
    if args.seed:
        await seed(args.contacts, args.per_chat, args.agents)
    timings = Timings()
    run = uuid.uuid4().hex[:8]
    limits = httpx.Limits(max_connections=100)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=60, limits=limits) as client:
        for _ in range(120):  # the API may still be starting
            try:
                if (await client.get("/api/v1/health")).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)
        owner = await sign_in(client, "owner")
        team = []
        for n in range(args.agents):
            # Sign-ins are rate limited by design, so the team signs in over a few minutes at most.
            team.append(await sign_in(client, f"agent{n}"))
        out = {"machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"}
        out["webhooks"] = await webhook_burst(client, timings, args.secret, run, args.events, args.concurrency)
        await inbox_team(client, timings, team, args.seconds)
        await replies(client, timings, owner, args.replies, args.reply_concurrency)
        for _ in range(5):
            await timings.call("management_report", client.get("/api/v1/platform/crm/reports", headers=owner))
        out["campaign"] = await campaign(client, timings, owner)
    meta.shutdown()
    out["requests"] = timings.report()
    print(json.dumps(out, indent=2))
    failed = sum(sum(v.values()) for v in timings.errors.values())
    lost = out["webhooks"]["stored"] != out["webhooks"]["distinct_messages"]
    return 1 if failed or lost else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8200")
    parser.add_argument("--secret", default="loadsecret")
    parser.add_argument("--meta-port", type=int, default=9199)
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--contacts", type=int, default=20000)
    parser.add_argument("--per-chat", type=int, default=10)
    parser.add_argument("--agents", type=int, default=25)
    parser.add_argument("--events", type=int, default=800)
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--replies", type=int, default=60)
    parser.add_argument("--reply-concurrency", type=int, default=10)
    sys.exit(asyncio.run(main(parser.parse_args())))
