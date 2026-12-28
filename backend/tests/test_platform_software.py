"""Owner installer downloads: one file per product, the newest replaces the old."""

from __future__ import annotations

import hashlib

import pytest

from tests.conftest import platform_owner_headers

pytestmark = pytest.mark.asyncio
EXE = b"MZ" + b"\x90" * 5000


async def test_upload_download_and_only_the_latest_is_kept(client, tmp_path, monkeypatch):
    ac, seed = client
    from app.platform_software_api import settings as sw_settings

    monkeypatch.setattr(sw_settings, "MEDIA_DIR", str(tmp_path))
    owner = await platform_owner_headers(ac, seed)
    empty = (await ac.get("/api/v1/platform/software", headers=owner)).json()["data"]
    assert [r["available"] for r in empty] == [False, False]
    assert (await ac.get("/api/v1/platform/software/lifetime/download", headers=owner)).status_code == 404

    r = await ac.post("/api/v1/platform/software/lifetime", files={"file": ("Ribdigi-ERP-Lifetime-Setup-0.1.0.exe", EXE)}, data={"version": "0.1.0"}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["sha256"] == hashlib.sha256(EXE).hexdigest()
    got = await ac.get("/api/v1/platform/software/lifetime/download", headers=owner)
    assert got.status_code == 200 and got.content == EXE and "Lifetime-Setup-0.1.0.exe" in got.headers["content-disposition"]

    newer = EXE + b"newer"
    await ac.post("/api/v1/platform/software/lifetime", files={"file": ("Ribdigi-ERP-Lifetime-Setup-0.2.0.exe", newer)}, data={"version": "0.2.0"}, headers=owner)
    assert (await ac.get("/api/v1/platform/software/lifetime/download", headers=owner)).content == newer
    files = sorted(p.name for p in (tmp_path / "platform-software").iterdir())
    assert files == ["lifetime.exe", "lifetime.json"]  # the old one is gone
    assert (await ac.get("/api/v1/platform/software", headers=owner)).json()["data"][0]["version"] == "0.2.0"


async def test_refuses_non_programs_wrong_names_and_non_owners(client, tmp_path, monkeypatch):
    ac, seed = client
    from app.platform_software_api import settings as sw_settings

    monkeypatch.setattr(sw_settings, "MEDIA_DIR", str(tmp_path))
    owner = await platform_owner_headers(ac, seed)
    url = "/api/v1/platform/software/desktop"
    assert (await ac.post(url, files={"file": ("a.exe", b"not a program" * 200)}, headers=owner)).status_code == 422
    assert (await ac.post(url, files={"file": ("a.zip", EXE)}, headers=owner)).status_code == 422
    assert (await ac.post(url, files={"file": ("a.exe", EXE)}, data={"version": "bad version!"}, headers=owner)).status_code == 422
    assert (await ac.post("/api/v1/platform/software/other", files={"file": ("a.exe", EXE)}, headers=owner)).status_code == 422
    assert (await ac.post(url, files={"file": ("a.exe", EXE)})).status_code in (401, 403)
    assert not list((tmp_path / "platform-software").glob("*.part"))
