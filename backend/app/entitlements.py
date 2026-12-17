"""The one place that decides what a company's subscription package allows.

Order of decision for a feature: the company's own override (owner grant or deny, or a
grandfathered grant while it stays on the same package), then the platform owner's change to the
package (``package_features``, for the industry first and then every industry), then the built-in
default in ``app.features``.

The package catalogue lives in the main database. It is cached in each process for a short while
and cleared when the owner saves; other processes pick a change up when their copy expires.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import features as registry
from app import models as m

BUILTIN_PACKAGES = ("trial", "starter", "professional", "enterprise")
PAID_BUILTINS = ("starter", "professional", "enterprise")
# The trial shows everything on sale.
RANK = {"starter": 1, "professional": 2, "enterprise": 3, "trial": 3}
BUILTIN_NAMES = {"trial": "Trial", "starter": "Bronze", "professional": "Silver", "enterprise": "Gold"}
UPGRADE_CODE = "PACKAGE_UPGRADE_REQUIRED"
ANY_INDUSTRY = "*"
CACHE_SECONDS = 60.0
API_PREFIX = "/api/v1"


@dataclass
class Catalog:
    packages: dict[str, dict] = field(default_factory=dict)  # owner-created or renamed packages
    grants: dict[tuple[str, str, str], bool] = field(default_factory=dict)  # (package, industry, feature)
    loaded_at: float = 0.0


_catalog = Catalog()


def reset_cache() -> None:
    global _catalog
    _catalog = Catalog()


async def _read(db: AsyncSession) -> Catalog:
    packages = {
        row.code: {
            "code": row.code,
            "name": row.name,
            "description": row.description or "",
            "base_code": row.base_code,
            "max_stores": row.max_stores,
            "is_active": bool(row.is_active),
        }
        for row in (await db.execute(select(m.SubscriptionPackage))).scalars().all()
    }
    grants = {
        (row.package_code, row.industry, row.feature_key): bool(row.enabled)
        for row in (await db.execute(select(m.PackageFeature))).scalars().all()
    }
    return Catalog(packages=packages, grants=grants, loaded_at=time.monotonic())


async def load(db: AsyncSession, *, force: bool = False) -> None:
    """Refresh the cached catalogue when it is old. Call before deciding anything for a request."""
    global _catalog
    if not force and _catalog.loaded_at and time.monotonic() - _catalog.loaded_at < CACHE_SECONDS:
        return
    from app.db import SessionLocal, on_desk
    from app.desks import separate_databases

    if separate_databases():
        with on_desk(None):
            async with SessionLocal() as main:
                _catalog = await _read(main)
    else:
        # One database: use the caller's session, never a second one in the middle of its work.
        _catalog = await _read(db)


# --- Packages --------------------------------------------------------------------------


def clean_code(package_code: str | None) -> str:
    return (package_code or "trial").strip().lower() or "trial"


def base_of(package_code: str | None) -> str:
    """The built-in package a code behaves like. An unknown code gets the least, never the most."""
    code = clean_code(package_code)
    if code in RANK:
        return code
    row = _catalog.packages.get(code)
    if row and row.get("base_code") in RANK:
        return row["base_code"]
    return "starter"


def package_exists(package_code: str | None) -> bool:
    code = clean_code(package_code)
    return code in RANK or code in _catalog.packages


def assignable(package_code: str | None) -> bool:
    code = clean_code(package_code)
    if code in RANK:
        return True
    return bool(_catalog.packages.get(code, {}).get("is_active"))


def package_name(package_code: str | None) -> str:
    code = clean_code(package_code)
    row = _catalog.packages.get(code)
    if row:
        return row["name"]
    return BUILTIN_NAMES.get(code, code.replace("_", " ").title())


def package_row(package_code: str | None) -> dict | None:
    return _catalog.packages.get(clean_code(package_code))


def custom_packages() -> list[dict]:
    return [row for code, row in sorted(_catalog.packages.items()) if code not in RANK]


def sale_order() -> list[str]:
    """Paid packages, cheapest first: what an upgrade message may offer."""
    custom = [row["code"] for row in custom_packages() if row["is_active"]]
    return sorted([*PAID_BUILTINS, *custom], key=lambda c: (RANK[base_of(c)], c not in RANK, c))


# --- Decisions ------------------------------------------------------------------------


def default_for(package_code: str | None, industry: str | None, key: str) -> bool:
    tier = registry.FEATURES[key].tier_for(industry)
    if tier is None:
        return False
    return RANK[base_of(package_code)] >= RANK[tier]


def package_has(package_code: str | None, industry: str | None, key: str) -> bool:
    """What the package itself includes for this industry (no company overrides)."""
    if registry.FEATURES[key].tier_for(industry) is None:
        return False
    code = clean_code(package_code)
    value = (industry or "").strip().lower()
    chain = [code]
    base = base_of(code)
    if base != code:
        chain.append(base)
    for candidate in chain:
        for scope in (value, ANY_INDUSTRY):
            found = _catalog.grants.get((candidate, scope, key))
            if found is not None:
                return found
    return default_for(code, industry, key)


def _expired(entry: dict, now: datetime) -> bool:
    text = entry.get("expires_at")
    if not text:
        return False
    try:
        return datetime.fromisoformat(str(text)) <= now
    except ValueError:
        return True


def override_of(overrides, package_code: str | None, key: str, *, now: datetime | None = None) -> bool | None:
    """The company's own say on a feature: True grant, False deny, None nothing."""
    if not isinstance(overrides, dict):
        return None
    entry = overrides.get(key)
    if not isinstance(entry, dict) or _expired(entry, now or datetime.utcnow()):
        return None
    if entry.get("source") == "grandfathered" and clean_code(entry.get("package")) != clean_code(package_code):
        return None
    return entry.get("effect") == "grant"


def has_feature(package_code: str | None, industry: str | None, overrides, key: str) -> bool:
    if registry.FEATURES[key].tier_for(industry) is None:
        return True  # not this desk's to sell: the industry rules decide what the desk offers
    own = override_of(overrides, package_code, key)
    if own is not None:
        return own
    return package_has(package_code, industry, key)


def drop_lapsed_grants(tenant, new_package_code: str) -> None:
    """Grandfathered access lasts only while the company stays on the package it had."""
    current = getattr(tenant, "feature_overrides", None)
    if not isinstance(current, dict) or clean_code(tenant.package_code) == clean_code(new_package_code):
        return
    kept = {k: v for k, v in current.items() if not (isinstance(v, dict) and v.get("source") == "grandfathered")}
    tenant.feature_overrides = kept or None


def tenant_has(tenant, key: str) -> bool:
    return has_feature(
        getattr(tenant, "package_code", None),
        getattr(tenant, "industry", None),
        getattr(tenant, "feature_overrides", None),
        key,
    )


async def allowed_for(db: AsyncSession, tenant_or_id, key: str) -> bool:
    """For jobs, public pages and services that hold a company rather than a sign-in."""
    await load(db)
    tenant = tenant_or_id
    if isinstance(tenant_or_id, str):
        tenant = await db.get(m.Tenant, tenant_or_id)
    return tenant is not None and tenant_has(tenant, key)


def claims_have(claims: dict, key: str) -> bool:
    return has_feature(claims.get("package_code"), claims.get("industry"), claims.get("feature_overrides"), key)


def upgrade_target(industry: str | None, key: str) -> str:
    for code in sale_order():
        if package_has(code, industry, key):
            return code
    return "enterprise"


def upgrade_error(industry: str | None, key: str) -> HTTPException:
    feature = registry.FEATURES[key]
    target = upgrade_target(industry, key)
    name = package_name(target)
    return HTTPException(
        status_code=403,
        detail={
            "code": UPGRADE_CODE,
            "message": f"Not included in your package: {feature.label}. Upgrade to {name} to use this.",
            "feature": key,
            "feature_label": feature.label,
            "upgrade_to": target,
            "upgrade_to_name": name,
        },
    )


def require(claims: dict, key: str) -> None:
    if not claims_have(claims, key):
        raise upgrade_error(claims.get("industry"), key)


def locked_features(package_code: str | None, industry: str | None, overrides=None) -> list[dict]:
    out = []
    for key, feature in registry.FEATURES.items():
        if has_feature(package_code, industry, overrides, key):
            continue
        target = upgrade_target(industry, key)
        out.append(
            {
                "key": key,
                "label": feature.label,
                "mode": feature.mode,
                "page": feature.page,
                "nav": list(feature.nav),
                "upgrade_to": target,
                "upgrade_to_name": package_name(target),
            }
        )
    return out


def locked_modules(package_code: str | None, industry: str | None, overrides=None) -> set[str]:
    return {
        module
        for key, feature in registry.FEATURES.items()
        if feature.modules and not has_feature(package_code, industry, overrides, key)
        for module in feature.modules
    }


# --- Request enforcement --------------------------------------------------------------


def route_template(request: Request) -> str:
    """The matched route's declared path without the API prefix, e.g. ``/products/{product_id}``."""
    context = (request.scope.get("fastapi") or {}).get("effective_route_context")
    path = getattr(context, "path", None) or getattr(request.scope.get("route"), "path", None) or request.url.path
    return normalise(path)


def normalise(path: str) -> str:
    if path.startswith(API_PREFIX):
        path = path[len(API_PREFIX):]
    return path.rstrip("/") or "/"


def check_route(claims: dict, method: str, path: str, query=None) -> None:
    """Refuse a route whose feature the company's package does not include."""
    for feature in registry.matching(method, path):
        if feature.refuses(method) and not claims_have(claims, feature.key):
            raise upgrade_error(claims.get("industry"), feature.key)
    if path == "/reports/export" and query is not None:
        fmt = (query.get("format") or "csv").strip().lower()
        report = (query.get("report_type") or "").strip().lower()
        if fmt != "csv" or report in ADVANCED_EXPORTS:
            require(claims, "advanced_reports")


ADVANCED_EXPORTS = frozenset(
    {"sales_salesperson", "sales_customers", "sales_by_store", "sales_by_department", "balance_sheet", "cash_flow"}
)


async def enforce_request(db: AsyncSession, request: Request, claims: dict) -> None:
    from app.rbac import is_platform_role

    if is_platform_role(claims.get("role")):
        return
    check_route(claims, request.method, route_template(request), request.query_params)
    if claims.get("auth_method") == "api_key":
        require(claims, "api_access")
