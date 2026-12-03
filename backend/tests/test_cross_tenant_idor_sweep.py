"""Automated cross-tenant sweep.

Alpha's company admin lists every readable collection to learn real record ids. Beta's company admin
then asks for each of those ids through every GET route shaped ``<collection>/{id}[/...]`` and must
never receive them, and beta's own collection lists must never contain alpha's ids.
"""

from __future__ import annotations

import re

import pytest

from app import models as m
from app.main import app
from app.rbac import permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio

SKIP_PREFIXES = (
    "/api/v1/platform", "/api/v1/auth", "/api/v1/public", "/api/v1/storefront", "/api/v1/health",
    "/api/v1/metrics", "/api/v1/billing", "/api/v1/printers/agent", "/api/v1/email", "/api/v1/legal",
    "/api/v1/hotel-calendar", "/api/v1/jobs",
)
PARAM = re.compile(r"\{([^}]+)\}")


def _operations() -> list[tuple[str, str]]:
    """(METHOD, path) for every documented operation. OpenAPI is used because newer FastAPI includes routers lazily."""
    out = []
    for path, item in app.openapi()["paths"].items():
        if path.startswith("/api/v1/") and not path.startswith(SKIP_PREFIXES):
            out.extend((method.upper(), path) for method in item if method.upper() in {"GET", "PATCH", "PUT", "DELETE", "POST"})
    return out


def _gets():
    return sorted({p for method, p in _operations() if method == "GET"})


def _rows(resp):
    try:
        body = resp.json()
    except Exception:
        return []
    data = body.get("data") if isinstance(body, dict) else body
    if isinstance(data, dict):
        data = data.get("items") or data.get("rows") or []
    if not isinstance(data, list):
        return []
    return [x for x in data if isinstance(x, dict) and isinstance(x.get("id"), str)]


def _meaningful(resp) -> bool:
    """A 200 that carries data. An empty list or all-zero summary reveals nothing about the other tenant."""
    try:
        body = resp.json()
    except Exception:
        return bool(resp.content)
    data = body.get("data") if isinstance(body, dict) and "data" in body else body

    def has(v) -> bool:
        if isinstance(v, dict):
            return any(has(x) for x in v.values())
        if isinstance(v, (list, tuple)):
            return any(has(x) for x in v)
        return v not in (None, "", 0, 0.0, False)

    return has(data)


async def test_beta_admin_cannot_reach_alpha_records(client, db_session):
    ac, seed = client
    db_session.add(
        m.User(
            tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
            password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
            permissions=permissions_for_role("company_admin"), totp_enabled=False,
        )
    )
    await db_session.commit()
    alpha = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    beta = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")

    paths = _gets()
    lists = [p for p in paths if not PARAM.search(p)]
    alpha_ids: dict[str, set[str]] = {}
    list_leaks, server_errors = [], []
    for p in lists:
        ra = await ac.get(p, headers=alpha)
        if ra.status_code >= 500:
            server_errors.append(("alpha", p, ra.status_code))
        ids = {x["id"] for x in _rows(ra)} if ra.status_code == 200 else set()
        if not ids:
            continue
        alpha_ids[p] = ids
        rb = await ac.get(p, headers=beta)
        if rb.status_code >= 500:
            server_errors.append(("beta", p, rb.status_code))
        if rb.status_code == 200 and ids & {x["id"] for x in _rows(rb)}:
            list_leaks.append(p)

    id_leaks, probed = [], 0
    for p in paths:
        params = PARAM.findall(p)
        if len(params) != 1:
            continue
        prefix = p.split("{")[0].rstrip("/")
        for rid in list(alpha_ids.get(prefix, ()))[:3]:
            url = PARAM.sub(rid, p)
            ra = await ac.get(url, headers=alpha)
            if ra.status_code != 200 or not _meaningful(ra):
                continue  # alpha itself gets nothing this way, so there is nothing to leak
            probed += 1
            rb = await ac.get(url, headers=beta)
            if rb.status_code == 200 and _meaningful(rb):
                id_leaks.append(p)
            elif rb.status_code >= 500:
                server_errors.append(("beta-id", p, rb.status_code))

    print(f"\nsweep: {len(paths)} GET routes, {len(alpha_ids)} populated collections, {probed} cross-tenant id probes")
    print("server errors:", sorted(set(server_errors)))
    assert not list_leaks, f"collection lists leaked alpha ids to beta: {list_leaks}"
    assert not id_leaks, f"alpha records readable by beta by id: {sorted(set(id_leaks))}"


WRITE_METHODS = ("PATCH", "PUT", "DELETE", "POST")


async def test_beta_admin_cannot_write_alpha_records(client, db_session):
    """Beta's admin sends write requests (empty JSON body) at alpha's real ids; none may succeed or change alpha."""
    ac, seed = client
    db_session.add(
        m.User(
            tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
            password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
            permissions=permissions_for_role("company_admin"), totp_enabled=False,
        )
    )
    await db_session.commit()
    alpha = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    beta = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")

    lists = [p for p in _gets() if not PARAM.search(p)]
    alpha_ids: dict[str, set[str]] = {}
    for p in lists:
        ra = await ac.get(p, headers=alpha)
        ids = {x["id"] for x in _rows(ra)} if ra.status_code == 200 else set()
        # Keep only collections that read back the same twice: some lists seed or backfill on first read
        # (e.g. catalog categories returned 3 rows, then 0), which would look like a deletion.
        again = await ac.get(p, headers=alpha)
        ids &= {x["id"] for x in _rows(again)} if again.status_code == 200 else set()
        if ids:
            alpha_ids[p] = ids

    skip = SKIP_PREFIXES + ("/api/v1/users", "/api/v1/tenants")  # beta admin legitimately manages its own
    targets = []
    for method, path in _operations():
        if method not in WRITE_METHODS or path.startswith(skip) or len(PARAM.findall(path)) != 1:
            continue
        prefix = path.split("{")[0].rstrip("/")
        if prefix in alpha_ids:
            targets.append((method, path, sorted(alpha_ids[prefix])[0]))

    succeeded = []
    for method, path, rid in targets:
        resp = await ac.request(method, PARAM.sub(rid, path), headers=beta, json={})
        if resp.status_code < 300:
            succeeded.append((method, path, resp.status_code))

    changed = []
    for p, ids in alpha_ids.items():
        ra = await ac.get(p, headers=alpha)
        now = {x["id"] for x in _rows(ra)} if ra.status_code == 200 else set()
        if ids - now:
            changed.append(p)

    print(f"write sweep: {len(targets)} write probes across {len(alpha_ids)} collections")
    assert not succeeded, f"beta write calls succeeded on alpha ids: {succeeded}"
    assert not changed, f"alpha records disappeared after beta writes: {changed}"
