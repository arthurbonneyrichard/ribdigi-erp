"""Moving a lifetime company onto the server."""

from __future__ import annotations

import gzip
import json
import os
import struct

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from fastapi import HTTPException

from app import backup as backup_svc
from app import lifetime_import as li
from app import models as m
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio
FIXTURE = os.path.join(os.path.dirname(__file__), "..", "..", "desktop", "tests", "fixtures", "lifetime-export.ribdigi-export")


def seal(meta: dict, files: dict[str, bytes], password: str) -> bytes:
    """Same container as desktop/electron/backup/archive.ts (used here only to make test files)."""
    header = json.dumps({"meta": meta, "files": [{"name": k, "size": len(v)} for k, v in files.items()]}).encode()
    body = gzip.compress(struct.pack(">I", len(header)) + header + b"".join(files.values()))
    salt, iv = os.urandom(16), os.urandom(12)
    key = Scrypt(salt=salt, length=32, n=1 << 15, r=8, p=1).derive(password.encode())
    return li.MAGIC + salt + iv + AESGCM(key).encrypt(iv, body, None)


def test_opens_a_container_made_by_the_desktop_app():
    files = li.open_container(open(FIXTURE, "rb").read(), "export-password-1")
    assert json.loads(files["export.json"])["tenant"]["company_name"] == "Café Local Shop"
    assert json.loads(files["__meta__"])["kind"] == "lifetime-export"


def test_wrong_password_and_garbage_are_refused():
    blob = open(FIXTURE, "rb").read()
    for bad in (lambda: li.open_container(blob, "nope-nope-nope"), lambda: li.open_container(b"not a backup file at all, sorry", "x"), lambda: li.open_container(blob[:-20], "export-password-1")):
        with pytest.raises(HTTPException) as e:
            bad()
        assert e.value.status_code == 400


async def _payload_for(db_session, tenant_id: str) -> dict:
    payload, _ = await backup_svc.collect_tenant_payload(db_session, tenant_id)
    return json.loads(json.dumps(payload, default=backup_svc._json_default))


async def test_import_into_a_new_company_and_refuse_a_company_with_records(client, db_session):
    ac, seed = client
    from app import db as db_mod

    async with db_mod.SessionLocal() as db:
        fresh = m.Tenant(slug="newco", company_name="New Co", status="active", industry="retail", package_code="enterprise")
        db.add(fresh)
        await db.flush()
        db.add(m.User(tenant_id=fresh.id, email="admin@newco.example.com", full_name="N Admin", password_hash="x", role="company_admin", is_active=True, email_verified=True))
        db.add(m.Product(tenant_id=seed["t1"].id, name="Imported Soap", sku="IMP-1", cost_price=1, selling_price=3, stock_qty=5))
        await db.commit()
        fresh_id = fresh.id
    async with db_mod.SessionLocal() as db:
        payload = await _payload_for(db, seed["t1"].id)
    soap = [p for p in payload["datasets"]["products"] if p["name"] == "Imported Soap"]
    assert soap
    # A real export comes from another computer's database, so none of its ids exist here yet.
    payload["datasets"] = {"products": soap}
    async with db_mod.SessionLocal() as db:
        await db.execute(m.Product.__table__.delete().where(m.Product.name == "Imported Soap"))
        await db.commit()
    blob = seal({"format": 1, "kind": "lifetime-export", "company": "Old Shop"}, {"export.json": json.dumps(payload).encode()}, "pw-pw-pw-pw")

    # sign in as the fresh company's administrator
    from app.security import hash_password

    async with db_mod.SessionLocal() as db:
        await db.execute(m.User.__table__.update().where(m.User.email == "admin@newco.example.com").values(password_hash=hash_password("SecurePass123!")))
        await db.commit()
    headers = await auth_headers(ac, email="admin@newco.example.com", tenant_slug="newco")

    wrong = await ac.post("/api/v1/backup/import-lifetime", files={"file": ("x.ribdigi-export", blob)}, data={"password": "bad-password-1"}, headers=headers)
    assert wrong.status_code == 400
    backup_file = seal({"format": 1, "kind": "backup"}, {"export.json": b"{}"}, "pw-pw-pw-pw")
    notexport = await ac.post("/api/v1/backup/import-lifetime", files={"file": ("x", backup_file)}, data={"password": "pw-pw-pw-pw"}, headers=headers)
    assert notexport.status_code == 400 and "not an export" in notexport.text

    check = await ac.post("/api/v1/backup/import-lifetime", files={"file": ("x", blob)}, data={"password": "pw-pw-pw-pw"}, headers=headers)
    assert check.status_code == 200 and check.json()["data"]["applied"] is False
    async with db_mod.SessionLocal() as db:
        from sqlalchemy import func, select

        assert (await db.execute(select(func.count()).select_from(m.Product).where(m.Product.tenant_id == fresh_id))).scalar_one() == 0

    done = await ac.post("/api/v1/backup/import-lifetime", files={"file": ("x", blob)}, data={"password": "pw-pw-pw-pw", "apply": "true"}, headers=headers)
    assert done.status_code == 200, done.text
    async with db_mod.SessionLocal() as db:
        names = (await db.execute(select(m.Product.name).where(m.Product.tenant_id == fresh_id))).scalars().all()
    assert "Imported Soap" in names

    again = await ac.post("/api/v1/backup/import-lifetime", files={"file": ("x", blob)}, data={"password": "pw-pw-pw-pw", "apply": "true"}, headers=headers)
    assert again.status_code == 409  # now it has records; a second import is refused
