"""Package catalogue: the platform owner edits it, a company compares it and asks to move up."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import entitlements
from app import feature_usage
from app import models as m
from app import packages as packages_svc
from app.db import SessionLocal, get_db, on_desk
from app.desks import desk_urls, separate_databases
from app.features import FEATURES
from app.schemas import TenantRefValue
from app.security import require_platform_permission, require_roles

router = APIRouter(tags=["packages"])

INDUSTRIES = ("retail", "restaurant", "pharmacy", "wholesale", "hotel", "fmcg", "bakery", "gym", "hrm")
Industry = Literal["*", "retail", "restaurant", "pharmacy", "wholesale", "hotel", "fmcg", "bakery", "gym", "hrm"]
BaseCode = Literal["starter", "professional", "enterprise"]
_owner_read = require_platform_permission("platform_packages", "read")
_owner_write = require_platform_permission("platform_packages", "write")


class PackageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    base_code: BaseCode = "starter"
    description: str | None = Field(default=None, max_length=500)


class PackagePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class PackageFeatureWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    industry: Industry = "*"
    feature: str = Field(min_length=2, max_length=60)
    enabled: bool
    # Required when taking a feature away: what happens to companies already on the package.
    existing: Literal["keep", "remove_at_renewal"] | None = None


class FeatureOverrideWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effect: Literal["grant", "deny", "clear"]
    note: str | None = Field(default=None, max_length=300)
    expires_at: datetime | None = None


class UpgradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_code: str = Field(min_length=2, max_length=40)
    feature: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=500)


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


def _feature_or_404(key: str):
    feature = FEATURES.get(key)
    if feature is None:
        raise HTTPException(status_code=404, detail="Unknown feature")
    return feature


def matrix(industry: str) -> list[dict]:
    """Every feature this business type is offered, and which paid package includes it."""
    codes = ["trial", *entitlements.sale_order()]
    codes += [row["code"] for row in entitlements.custom_packages() if not row["is_active"]]
    probe = None if industry == "*" else industry
    rows = []
    for key, feature in FEATURES.items():
        if feature.tier_for(probe) is None:
            continue
        rows.append(
            {
                "key": key,
                "label": feature.label,
                "mode": feature.mode,
                "packages": {code: entitlements.package_has(code, probe, key) for code in codes},
                "defaults": {code: entitlements.default_for(code, probe, key) for code in codes},
            }
        )
    return rows


async def _catalog_body(db: AsyncSession, industry: str) -> dict:
    await entitlements.load(db, force=True)
    return {
        "industry": industry,
        "industries": list(INDUSTRIES),
        "packages": packages_svc.list_packages(),
        "features": matrix(industry),
    }


@router.get("/platform/package-catalog")
async def package_catalog(
    industry: Industry = Query("retail"),
    claims=Depends(_owner_read),
    db: AsyncSession = Depends(get_db),
):
    return _env(await _catalog_body(db, industry))


async def _audit(db: AsyncSession, claims: dict, action: str, entity_id: str, details: dict) -> None:
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action=action,
        entity="subscription_package",
        entity_id=entity_id[:36],
        details=details,
    )


@router.post("/platform/package-catalog/packages")
async def create_package(payload: PackageCreate, claims=Depends(_owner_write), db: AsyncSession = Depends(get_db)):
    slug = re.sub(r"[^a-z0-9]+", "_", payload.name.strip().lower()).strip("_")[:30]
    if not slug:
        raise HTTPException(status_code=422, detail="Give the package a name with letters or numbers")
    code = f"pkg_{slug}"
    if await db.get(m.SubscriptionPackage, code) is not None:
        raise HTTPException(status_code=409, detail="A package with that name already exists")
    db.add(
        m.SubscriptionPackage(
            code=code,
            name=payload.name.strip(),
            description=(payload.description or "").strip() or None,
            base_code=payload.base_code,
            max_stores=1,
        )
    )
    await _audit(db, claims, "package_created", code, {"code": code, "base_code": payload.base_code})
    await db.commit()
    entitlements.reset_cache()
    return _env(await _catalog_body(db, "retail"), "Package created")


@router.patch("/platform/package-catalog/packages/{code}")
async def update_package(
    code: str, payload: PackagePatch, claims=Depends(_owner_write), db: AsyncSession = Depends(get_db)
):
    await entitlements.load(db, force=True)
    if not entitlements.package_exists(code):
        raise HTTPException(status_code=404, detail="Package not found")
    code = entitlements.clean_code(code)
    builtin = code in packages_svc.PACKAGES
    data = payload.model_dump(exclude_unset=True)
    if builtin and data.get("is_active") is False:
        raise HTTPException(status_code=422, detail="The built-in packages cannot be switched off")
    row = await db.get(m.SubscriptionPackage, code)
    if row is None:
        base = packages_svc.PACKAGES[code]
        row = m.SubscriptionPackage(
            code=code, name=base["name"], description=base["description"], base_code=code, max_stores=1
        )
        db.add(row)
    if data.get("name"):
        row.name = data["name"].strip()
    if "description" in data:
        row.description = (data["description"] or "").strip() or None
    if data.get("is_active") is not None:
        row.is_active = bool(data["is_active"])
    row.updated_at = datetime.utcnow()
    await _audit(db, claims, "package_updated", code, {"code": code, **data})
    await db.commit()
    entitlements.reset_cache()
    return _env(await _catalog_body(db, "retail"), "Package saved")


async def _protect_holders(db: AsyncSession, *, code: str, industry: str, key: str, existing: str) -> int:
    """Companies that hold a feature today keep it, for good or until their renewal date."""
    count = 0
    stmt = select(m.Tenant).where(m.Tenant.package_code == code)
    if industry != "*":
        stmt = stmt.where(m.Tenant.industry == industry)
    now = datetime.utcnow()
    for tenant in (await db.execute(stmt)).scalars().all():
        if not entitlements.tenant_has(tenant, key):
            continue
        current = dict(tenant.feature_overrides or {})
        if (current.get(key) or {}).get("source") == "owner":
            continue
        until = None
        renews = tenant.subscription_ends_at
        if existing == "remove_at_renewal" and renews is not None and renews > now:
            until = renews.isoformat()
        # With no renewal date ahead there is no notice period to give, so the company keeps it
        # until the owner removes it from that company.
        current[key] = {
            "effect": "grant",
            "source": "grandfathered",
            "package": code,
            "note": "Package changed by the platform owner",
            "at": now.isoformat(),
            "expires_at": until,
        }
        tenant.feature_overrides = current
        count += 1
    return count


@router.put("/platform/package-catalog/packages/{code}/features")
async def set_package_feature(
    code: str, payload: PackageFeatureWrite, claims=Depends(_owner_write), db: AsyncSession = Depends(get_db)
):
    await entitlements.load(db, force=True)
    if not entitlements.package_exists(code):
        raise HTTPException(status_code=404, detail="Package not found")
    code = entitlements.clean_code(code)
    feature = _feature_or_404(payload.feature)
    scope = None if payload.industry == "*" else payload.industry
    if scope is not None and feature.tier_for(scope) is None:
        raise HTTPException(status_code=422, detail="That feature is not offered to this business type")
    affected_industries = INDUSTRIES if scope is None else (scope,)
    losing = not payload.enabled and any(
        entitlements.package_has(code, industry, feature.key) for industry in affected_industries
    )
    if losing and payload.existing is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "EXISTING_COMPANIES_CHOICE_REQUIRED",
                "message": "Say whether companies on this package keep the feature or lose it at renewal.",
            },
        )
    protected = 0
    if losing:
        # Decide who holds it before the catalogue changes.
        if separate_databases():
            for desk in [None, *desk_urls()]:
                with on_desk(desk):
                    async with SessionLocal() as other:
                        protected += await _protect_holders(
                            other, code=code, industry=payload.industry, key=feature.key, existing=payload.existing
                        )
                        await other.commit()
        else:
            protected = await _protect_holders(
                db, code=code, industry=payload.industry, key=feature.key, existing=payload.existing
            )
    stmt = select(m.PackageFeature).where(
        m.PackageFeature.package_code == code, m.PackageFeature.feature_key == feature.key
    )
    rows = (await db.execute(stmt)).scalars().all()
    if scope is None:
        # One answer for every industry replaces the per-industry ones.
        for row in rows:
            if row.industry != "*":
                await db.delete(row)
    row = next((r for r in rows if r.industry == payload.industry), None)
    if row is None:
        row = m.PackageFeature(package_code=code, industry=payload.industry, feature_key=feature.key)
        db.add(row)
    row.enabled = payload.enabled
    row.updated_by = claims["sub"]
    row.updated_at = datetime.utcnow()
    await _audit(
        db,
        claims,
        "package_feature_changed",
        code,
        {**payload.model_dump(), "package": code, "companies_protected": protected},
    )
    await db.commit()
    entitlements.reset_cache()
    body = await _catalog_body(db, payload.industry)
    body["companies_protected"] = protected
    return _env(body, "Package saved")


def _tenant_features(tenant: m.Tenant) -> dict:
    industry = packages_svc.canonicalize_industry(tenant.industry)
    overrides = tenant.feature_overrides if isinstance(tenant.feature_overrides, dict) else {}
    return {
        "tenant_id": tenant.id,
        "package_code": tenant.package_code,
        "package_name": entitlements.package_name(tenant.package_code),
        "industry": industry,
        "features": [
            {
                "key": key,
                "label": feature.label,
                "in_package": entitlements.package_has(tenant.package_code, industry, key),
                "allowed": entitlements.has_feature(tenant.package_code, industry, overrides, key),
                "override": overrides.get(key),
            }
            for key, feature in FEATURES.items()
            if feature.tier_for(industry) is not None
        ],
    }


@router.get("/platform/tenants/{tenant_ref}/features")
async def tenant_features(tenant_ref: TenantRefValue, claims=Depends(_owner_read), db: AsyncSession = Depends(get_db)):
    from app import tenants as tenants_svc

    await entitlements.load(db, force=True)
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    return _env(_tenant_features(tenant))


@router.get("/platform/tenants/{tenant_ref}/package-preview")
async def package_preview(
    tenant_ref: TenantRefValue,
    package_code: str = Query(..., min_length=2, max_length=40),
    claims=Depends(_owner_read),
    db: AsyncSession = Depends(get_db),
):
    """What a company would lose and gain on another package, before it is assigned."""
    from app import tenants as tenants_svc

    await entitlements.load(db, force=True)
    if not entitlements.package_exists(package_code):
        raise HTTPException(status_code=404, detail="Package not found")
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    return _env(await feature_usage.change_preview(db, tenant, entitlements.clean_code(package_code)))


@router.put("/platform/tenants/{tenant_ref}/features/{key}")
async def set_tenant_feature(
    tenant_ref: TenantRefValue,
    key: str,
    payload: FeatureOverrideWrite,
    claims=Depends(_owner_write),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    await entitlements.load(db, force=True)
    _feature_or_404(key)
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    current = dict(tenant.feature_overrides or {})
    if payload.effect == "clear":
        current.pop(key, None)
    else:
        until = payload.expires_at
        if until is not None and until.tzinfo is not None:
            until = datetime.utcfromtimestamp(until.timestamp())
        current[key] = {
            "effect": payload.effect,
            "source": "owner",
            "note": (payload.note or "").strip() or None,
            "at": datetime.utcnow().isoformat(),
            "expires_at": until.isoformat() if until else None,
        }
    tenant.feature_overrides = current or None
    await _audit(db, claims, "tenant_feature_override", tenant.id, {"feature": key, "effect": payload.effect})
    await db.commit()
    await db.refresh(tenant)
    return _env(_tenant_features(tenant), "Company access saved")


@router.get("/billing/packages")
async def company_packages(claims=Depends(require_roles("company_admin")), db: AsyncSession = Depends(get_db)):
    """The packages on sale to this business type, with prices in the company's billing currency."""
    from app import saas_billing as billing_svc

    tenant = await db.get(m.Tenant, claims["tenant_id"])
    industry = packages_svc.canonicalize_industry(tenant.industry)
    account = await billing_svc.get_account(db, tenant.id)
    currency = billing_svc.billing_currency(account)
    tax = await billing_svc.tax_settings(db)
    offers = []
    for code in entitlements.sale_order():
        prices = {}
        for term, unit in (("month", "months"), ("year", "years")):
            plan = await billing_svc.plan_for_package(db, code, unit, industry, currency=currency)
            prices[term] = billing_svc.with_tax(billing_svc.serialize_plan(plan), tax) if plan else None
        offers.append(
            {
                "code": code,
                "name": entitlements.package_name(code),
                "current": code == entitlements.clean_code(tenant.package_code),
                "prices": prices,
            }
        )
    await db.commit()
    features = [row for row in matrix(industry or "retail") if any(not on for on in row["packages"].values())]
    return _env(
        {
            "currency": currency,
            "package_code": entitlements.clean_code(tenant.package_code),
            "package_name": entitlements.package_name(tenant.package_code),
            "packages": offers,
            "features": features,
            "locked": claims.get("package_locked_features") or [],
        }
    )


@router.post("/billing/upgrade-request")
async def request_upgrade(
    payload: UpgradeRequest,
    request: Request,
    claims=Depends(require_roles("company_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Sends the platform owner a support ticket. Changes nothing and charges nothing."""
    from app import support_tickets as support_svc
    from app.support_api import actor_from

    code = entitlements.clean_code(payload.package_code)
    if code not in entitlements.sale_order():
        raise HTTPException(status_code=422, detail="That package is not on sale")
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    await support_svc.enforce_rate_limit("create", claims["sub"])
    name = entitlements.package_name(code)
    lines = [
        f"Please move our company to the {name} package.",
        f"Current package: {entitlements.package_name(tenant.package_code)}.",
    ]
    if payload.feature and payload.feature in FEATURES:
        lines.append(f"Feature needed: {FEATURES[payload.feature].label}.")
    if payload.note and payload.note.strip():
        lines.append(f"Note: {payload.note.strip()}")
    ticket = await support_svc.create_ticket(
        db,
        claims,
        actor_from(request, claims),
        subject=f"Upgrade request: {name}",
        description="\n".join(lines),
        category="settings_configuration",
        priority="normal",
    )
    await db.commit()
    support_svc.enqueue_support_delivery()
    return _env({"reference": ticket.reference, "package_code": code}, "Upgrade request sent")
