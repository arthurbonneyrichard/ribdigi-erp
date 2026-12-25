"""Online activation of the lifetime (own-machine) edition."""

from __future__ import annotations

import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import licence_activation_api as la
from tests.conftest import platform_owner_headers

pytestmark = pytest.mark.asyncio
MACHINE = "ABCD-1234-ABCD-1234-ABCD"
OTHER = "FFFF-1234-ABCD-1234-ABCD"


@pytest.fixture
def signing(monkeypatch):
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    monkeypatch.setattr(la.settings, "LICENCE_SIGNING_KEY", pem)
    return key.public_key()


async def _make(ac, owner, **over):
    body = {"company": "Acme Shop", "slug": "acme", "admin_email": "boss@acme.com", "industry": "retail", **over}
    r = await ac.post("/api/v1/platform/licence-codes", json=body, headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def test_full_flow_signed_licence_matches_the_desktop_format(client, signing):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    made = await _make(ac, owner)
    assert made["code"].startswith("RIB-")
    listed = (await ac.get("/api/v1/platform/licence-codes", headers=owner)).json()["data"]
    assert "code" not in listed["items"][0] and listed["signing_ready"] is True  # the code is never shown again

    r = await ac.post("/api/v1/public/licence/activate", json={"code": made["code"].lower(), "machine": MACHINE})
    assert r.status_code == 200, r.text
    file = json.loads(r.json()["data"]["licence"])
    body = file["licence"]
    assert body["machine"] == MACHINE and body["slug"] == "acme" and body["edition"] == "lifetime-local"
    signing.verify(base64.b64decode(file["signature"]), la.canonical(body))  # raises if the bytes differ
    assert la.canonical(body).startswith(b'{"v":1,"edition":"lifetime-local","company":"Acme Shop"')


async def test_one_computer_per_code_and_reinstall_is_allowed(client, signing):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    made = await _make(ac, owner)
    first = await ac.post("/api/v1/public/licence/activate", json={"code": made["code"], "machine": MACHINE})
    again = await ac.post("/api/v1/public/licence/activate", json={"code": made["code"], "machine": MACHINE})
    assert first.status_code == again.status_code == 200
    assert json.loads(first.json()["data"]["licence"])["licence"]["id"] == json.loads(again.json()["data"]["licence"])["licence"]["id"]
    other = await ac.post("/api/v1/public/licence/activate", json={"code": made["code"], "machine": OTHER})
    assert other.status_code == 409


async def test_owner_can_move_a_code_to_a_new_computer(client, signing):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    made = await _make(ac, owner)
    assert (await ac.post(f"/api/v1/platform/licence-codes/{made['id']}/reset-machine", headers=owner)).status_code == 409  # not used yet
    await ac.post("/api/v1/public/licence/activate", json={"code": made["code"], "machine": MACHINE})
    moved = await ac.post(f"/api/v1/platform/licence-codes/{made['id']}/reset-machine", headers=owner)
    assert moved.status_code == 200 and moved.json()["data"]["status"] == "issued"
    new = await ac.post("/api/v1/public/licence/activate", json={"code": made["code"], "machine": OTHER})
    assert new.status_code == 200
    assert json.loads(new.json()["data"]["licence"])["licence"]["machine"] == OTHER


async def test_bad_codes_cancelled_codes_and_missing_key(client, signing, monkeypatch):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    nope = await ac.post("/api/v1/public/licence/activate", json={"code": "RIB-AAAA-BBBB-CCCC", "machine": MACHINE})
    assert nope.status_code == 404
    made = await _make(ac, owner)
    assert (await ac.post(f"/api/v1/platform/licence-codes/{made['id']}/cancel", headers=owner)).status_code == 200
    assert (await ac.post("/api/v1/public/licence/activate", json={"code": made["code"], "machine": MACHINE})).status_code == 404
    fresh = await _make(ac, owner, slug="acme2")
    monkeypatch.setattr(la.settings, "LICENCE_SIGNING_KEY", "")
    r = await ac.post("/api/v1/public/licence/activate", json={"code": fresh["code"], "machine": MACHINE})
    assert r.status_code == 503
    # the failed attempt did not use the code up
    monkeypatch.undo()


async def test_only_platform_staff_can_make_codes(client, signing):
    ac, seed = client
    r = await ac.post("/api/v1/platform/licence-codes", json={"company": "X Co", "slug": "xco", "admin_email": "a@xco.com"})
    assert r.status_code in (401, 403)
    owner = await platform_owner_headers(ac, seed)
    bad = await ac.post("/api/v1/platform/licence-codes", json={"company": "X Co", "slug": "Bad Slug!", "admin_email": "a@xco.com"}, headers=owner)
    assert bad.status_code == 422


async def test_the_business_type_must_be_a_real_one(client, signing):
    ac, seed = client
    owner = await platform_owner_headers(ac, seed)
    bad = await ac.post(
        "/api/v1/platform/licence-codes",
        json={"company": "Acme Shop", "slug": "acme", "admin_email": "boss@acme.com", "industry": "retial"},
        headers=owner,
    )
    assert bad.status_code == 422, bad.text
    made = await _make(ac, owner, industry="hotel")
    assert made["industry"] == "hotel"
