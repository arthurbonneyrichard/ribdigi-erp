from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import PyJWTError as JWTError
import bcrypt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app import models as m
from app.rbac import INTERNAL_ONLY_ROLES, has_permission, is_system_role, permissions_for_role, is_platform_role
from app.schemas import ApiKeyHeaderValue, UuidIdValue

_BCRYPT_ROUNDS = 12  # same cost passlib used, so timing and existing hashes are unchanged
bearer = HTTPBearer(auto_error=False)

PASSWORD_PATTERN = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$")


def _pw_bytes(value: str) -> bytes:
    # bcrypt only reads the first 72 bytes; cut explicitly so every bcrypt version agrees.
    return (value or "").encode("utf-8")[:72]


# New hashes are Argon2id (RFC 9106 "low memory" profile). Old bcrypt hashes still verify and are
# replaced by an Argon2id hash the next time that person signs in (see upgrade_hash_if_needed).
_ARGON = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


def hash_password(value: str) -> str:
    return _ARGON.hash(value or "")


def verify_password(raw: str, hashed: str) -> bool:
    hashed = hashed or ""
    if hashed.startswith("$argon2"):
        try:
            return _ARGON.verify(hashed, raw or "")
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
    try:
        return bcrypt.checkpw(_pw_bytes(raw), hashed.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return False  # malformed or unknown stored hash: never a match


def password_needs_rehash(hashed: str) -> bool:
    hashed = hashed or ""
    if not hashed.startswith("$argon2"):
        return True
    try:
        return _ARGON.check_needs_rehash(hashed)
    except InvalidHashError:
        return True


def upgrade_hash_if_needed(user, raw: str) -> bool:
    """Call right after a correct password. Swaps an old bcrypt hash for Argon2id. True if changed."""
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(raw)
        return True
    return False


ADMIN_PASSWORD_MIN_LENGTH = 12
_ADMIN_ROLES = {"company_admin", "super_admin"}


def validate_password_strength(password: str, *, role: str | None = None, privileged: bool = False) -> None:
    if not PASSWORD_PATTERN.match(password):
        raise HTTPException(
            status_code=400,
            detail="Password must be at least 8 characters and include upper, lower, number, and symbol",
        )
    from app import password_breach

    if password_breach.is_breached(password):
        raise HTTPException(
            status_code=400,
            detail="This password appears in known data breaches. Please choose a different one.",
        )
    # Admin and platform accounts need 12+ characters on a production server. Development and test
    # stay at 8 so fixtures and demos keep working.
    if (privileged or role in _ADMIN_ROLES or (role and is_platform_role(role))) and settings.APP_ENV.lower() == "production":
        if len(password) < ADMIN_PASSWORD_MIN_LENGTH:
            raise HTTPException(
                status_code=400,
                detail=f"Admin passwords must be at least {ADMIN_PASSWORD_MIN_LENGTH} characters and include upper, lower, number, and symbol",
            )


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_access_token(user_id: str, tenant_id: str, role: str, jti: str | None = None) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": user_id,
        "tenant_id": tenant_id,
        "role": role,
        "type": "access",
        "jti": jti or secrets.token_hex(16),
        "iat": int(now.timestamp()),
        "exp": exp,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def issue_refresh_token() -> tuple[str, str, datetime]:
    raw = secrets.token_urlsafe(48)
    expires = datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    return raw, hash_token(raw), expires


def issue_one_time_token() -> tuple[str, str, datetime]:
    raw = secrets.token_urlsafe(32)
    expires = datetime.utcnow() + timedelta(hours=1)
    return raw, hash_token(raw), expires


async def _claims_from_api_key(
    request: Request,
    db: AsyncSession,
    raw_key: str,
    x_tenant_id: str | None,
) -> dict:
    from app import api_keys as api_keys_svc
    from app import tenants as tenants_svc
    from app import packages as packages_svc

    row = await api_keys_svc.authenticate_api_key(db, raw_key)
    tenant_id = row.tenant_id
    if x_tenant_id and x_tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")

    tenant = await db.get(m.Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=403, detail="Tenant suspended or missing")
    tenant = await tenants_svc.ensure_trial_state(db, tenant)
    if tenant.status == "suspended":
        raise HTTPException(status_code=403, detail="Tenant suspended or missing")

    from app import entitlements

    await entitlements.load(db)
    claims = {
        "sub": f"apikey:{row.id}",
        "tenant_id": tenant_id,
        "role": "api_key",
        "type": "api_key",
        "permissions": row.permissions or {},
        "email_verified": True,
        "totp_enabled": False,
        "webauthn_enabled": False,
        "must_enroll_2fa": False,
        "tenant_status": tenant.status,
        "read_only": tenants_svc.is_read_only(tenant),
        "package_code": getattr(tenant, "package_code", None) or "trial",
        "feature_overrides": getattr(tenant, "feature_overrides", None),
        "enabled_modules": packages_svc.resolve_enabled_modules(tenant),
        "industry": packages_svc.canonicalize_industry(getattr(tenant, "industry", None)) or "",
        "branch_id": None,
        "department_id": None,
        "store_ids": None,
        "store_scope": "all",
        "record_scope": "all",
        "scope_user_ids": None,
        "auth_method": "api_key",
        "api_key_id": row.id,
    }
    request.state.user_id = claims["sub"]
    request.state.tenant_id = tenant_id
    request.state.api_key_id = row.id
    await entitlements.enforce_request(db, request, claims)
    return claims


async def optional_platform_tenant_writer(
    db: AsyncSession,
    creds: HTTPAuthorizationCredentials | None,
) -> dict | None:
    """Active platform staff with tenant-write permission, or None.

    A missing or invalid token is ignored so public company signup stays
    email-verified. The platform console sends the owner's access token when
    it creates a company, and that path may sign the admin in immediately.
    """
    raw = (creds.credentials if creds else "") or ""
    if not raw.strip():
        return None
    try:
        data = jwt.decode(raw, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except JWTError:
        return None
    if data.get("type") not in (None, "access"):
        return None
    role = str(data.get("role") or "")
    user_id = data.get("sub")
    tenant_id = data.get("tenant_id")
    if not user_id or not tenant_id or not is_platform_role(role):
        return None
    user = (
        await db.execute(
            select(m.User).where(
                m.User.id == user_id,
                m.User.tenant_id == tenant_id,
                m.User.is_active == True,  # noqa: E712
            )
        )
    ).scalar_one_or_none()
    if not user or not is_platform_role(user.role):
        return None
    overrides = user.permissions if isinstance(user.permissions, dict) else None
    if not has_permission(user.role, "platform_tenants", "write", overrides=overrides):
        return None
    return {"sub": user.id, "tenant_id": user.tenant_id, "role": user.role}


async def current_claims(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    x_tenant_id: Annotated[
        UuidIdValue | None,
        Header(alias="X-Tenant-ID"),
    ] = None,
    x_api_key: Annotated[
        ApiKeyHeaderValue | None,
        Header(alias="X-API-Key"),
    ] = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    # X-Tenant-ID / X-API-Key Values strip + shape-check (blank/slug/garbage → **422**).
    # Mismatch vs JWT/key tenant remains **403** Cross-tenant (defense-in-depth).
    raw_api_key = x_api_key or ""
    if not raw_api_key and creds and str(creds.credentials or "").startswith("rdk_"):
        raw_api_key = str(creds.credentials).strip()
    if raw_api_key:
        return await _claims_from_api_key(request, db, raw_api_key, x_tenant_id)

    if not creds:
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        data = jwt.decode(creds.credentials, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc

    if data.get("type") and data.get("type") != "access":
        raise HTTPException(status_code=401, detail="Access token required")

    tenant_id = data.get("tenant_id")
    user_id = data.get("sub")
    if not tenant_id or not user_id:
        raise HTTPException(status_code=401, detail="Invalid token claims")

    if x_tenant_id and x_tenant_id != tenant_id:
        from app import security_events

        await security_events.cross_tenant_attempt(db, request, token_tenant=tenant_id, asked_tenant=x_tenant_id, user_id=user_id)
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")

    jti = data.get("jti")
    if jti:
        session = (
            await db.execute(
                select(m.AuthSession).where(
                    m.AuthSession.jti == jti,
                    m.AuthSession.tenant_id == tenant_id,
                    m.AuthSession.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if session and session.revoked_at is not None:
            raise HTTPException(status_code=401, detail="Session revoked")
        if session and getattr(session, "till_only", False):
            # Opened at a till with a passcode: the till and Sales only, until a full sign-in.
            from app import pos_lock as till_only_svc

            data["till_only"] = True
            if not till_only_svc.till_only_path_allowed(request.method, request.url.path):
                raise till_only_svc.till_only_error()

    user = (
        await db.execute(
            select(m.User).where(
                m.User.id == user_id,
                m.User.tenant_id == tenant_id,
                m.User.is_active == True,  # noqa: E712
            )
        )
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="User not found or inactive")

    tenant = await db.get(m.Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=403, detail="Tenant suspended or missing")
    # On till paths the cashier who unlocked the till acts, not the account signed in on it.
    from app import pos_lock as pos_lock_svc

    user = await pos_lock_svc.apply_operator(db, request, claims=data, login_user=user)
    user_id = user.id
    from app import tenants as tenants_svc

    tenant = await tenants_svc.ensure_trial_state(db, tenant)
    if tenant.status == "suspended":
        from app.tenants import PROTECTED_TENANT_SLUGS

        slug = (tenant.slug or "").strip().lower()
        tid = (tenant.id or "").strip().lower()
        # Allow platform staff on the protected workspace to recover from lockout.
        if not (
            (slug in PROTECTED_TENANT_SLUGS or tid in PROTECTED_TENANT_SLUGS)
            and is_platform_role(user.role)
        ):
            raise HTTPException(status_code=403, detail="Tenant suspended or missing")

    # Field marketers sit on Ribdigi House's own workspace and reach only their own screens.
    if user.role in INTERNAL_ONLY_ROLES:
        from app.field_access import enforce_field_paths
        from app.house_crm_access import enforce_staff_paths, is_crm_staff_role

        gate = enforce_staff_paths if is_crm_staff_role(user.role) else enforce_field_paths
        gate(request.method, request.url.path, tenant)

    # Platform catalog roles: always use ROLE_PERMISSIONS. Persisted User.permissions
    # snapshots go stale when the catalog gains modules (e.g. platform_packages:write).
    data["role"] = user.role
    if is_platform_role(user.role) or user.role in INTERNAL_ONLY_ROLES:
        data["permissions"] = permissions_for_role(user.role)
    else:
        data["permissions"] = user.permissions or permissions_for_role(user.role)
    data["email_verified"] = user.email_verified
    data["totp_enabled"] = bool(user.totp_enabled)
    data["tenant_status"] = tenant.status
    data["read_only"] = tenants_svc.is_read_only(tenant)
    from app import entitlements
    from app import packages as packages_svc

    await entitlements.load(db)
    data["package_code"] = getattr(tenant, "package_code", None) or "trial"
    data["feature_overrides"] = getattr(tenant, "feature_overrides", None)
    data["enabled_modules"] = packages_svc.resolve_enabled_modules(tenant)
    data["industry"] = packages_svc.canonicalize_industry(getattr(tenant, "industry", None)) or ""
    data["package_locked_features"] = entitlements.locked_features(
        data["package_code"], data["industry"], data["feature_overrides"]
    )
    data["branch_id"] = getattr(user, "branch_id", None)
    data["department_id"] = getattr(user, "department_id", None)
    from app import store_access as store_access_svc

    await store_access_svc.bind_location_scope(
        db, tenant_id=tenant_id, user_id=user_id, claims=data
    )
    from app.rbac import record_scope_from_permissions
    from app import org_units as org_units_svc

    scope = record_scope_from_permissions(
        user.role, data["permissions"] if isinstance(data["permissions"], dict) else None
    )
    data["record_scope"] = scope
    data["scope_user_ids"] = await org_units_svc.scope_user_ids(
        db, tenant_id=tenant_id, user=user, scope=scope
    )
    from app.totp import must_enroll_2fa, path_allowed_during_enrollment
    from app import webauthn_svc as webauthn

    has_mfa = await webauthn.user_has_mfa(db, user)
    data["webauthn_enabled"] = await webauthn.user_has_webauthn(db, user.id)
    must_enroll = must_enroll_2fa(user.role, has_mfa=has_mfa)
    data["must_enroll_2fa"] = must_enroll
    if must_enroll and not path_allowed_during_enrollment(request.url.path):
        raise HTTPException(
            status_code=403,
            detail="2FA enrollment required for this role. Complete setup at /security",
        )
    request.state.user_id = user_id
    request.state.tenant_id = tenant_id
    # Every signed-in route passes here, role-only ones included, so none can skip the package.
    await entitlements.enforce_request(db, request, data)
    return data


def require_roles(*roles: str):
    async def dep(claims: dict = Depends(current_claims)) -> dict:
        if claims.get("role") not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permission")
        return claims

    return dep


def require_platform_permission(module: str, action: str = "read"):
    """Gate software-owner console APIs (platform staff roles only)."""

    async def dep(claims: dict = Depends(current_claims)) -> dict:
        role = claims.get("role") or ""
        if not is_platform_role(role):
            raise HTTPException(status_code=403, detail="Platform staff access required")
        # Evaluate against the role catalog only — ignore stale User.permissions
        # snapshots that can strip write after ROLE_PERMISSIONS grows.
        if not has_permission(role, module, action, overrides=None):
            if module == "platform_packages" and action == "write":
                detail = (
                    "Package and feature-module changes require a platform admin or "
                    "owner. Contact your admin to assign a package or update modules."
                )
            else:
                detail = f"Missing platform permission: {module}:{action}"
            raise HTTPException(status_code=403, detail=detail)
        return claims

    return dep


async def optional_platform_ops_claims(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-ID")] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    db: AsyncSession = Depends(get_db),
) -> dict | None:
    """Platform staff claims, or None (probes and tenant callers stay anonymous).

    Invalid tenant/API-key headers are ignored so liveness probes never 422.
    """
    if not creds and not (x_api_key or "").strip():
        return None
    tenant_header = (x_tenant_id or "").strip() or None
    if tenant_header:
        try:
            uuid.UUID(tenant_header)
        except ValueError:
            tenant_header = None
    key_header = (x_api_key or "").strip() or None
    try:
        claims = await current_claims(request, creds, tenant_header, key_header, db)
    except HTTPException:
        return None
    if not is_platform_role(claims.get("role")):
        return None
    return claims


def require_permission(module: str, action: str = "read"):
    async def dep(
        request: Request, claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)
    ) -> dict:
        if module == "hotel":
            from app import hotel_jobs

            job = await hotel_jobs.job_role(db, claims.get("tenant_id"), claims.get("role"))
            hotel_jobs.enforce(job, request.method, request.url.path)
        if claims.get("read_only") and action != "read":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "TENANT_READ_ONLY",
                    "message": "Trial expired; account is read-only during the grace period. Activate to restore write access.",
                },
            )
        # Package + business-type feature gate (software-owner controlled modules)
        if not is_platform_role(claims.get("role")) and claims.get("role") not in INTERNAL_ONLY_ROLES:
            from app import packages as packages_svc

            mod = (module or "").strip().lower()
            industry = packages_svc.canonicalize_industry(claims.get("industry"))
            if (
                mod
                and mod in packages_svc.INDUSTRY_SPECIFIC_MODULES
                and not packages_svc.industry_allows_module(industry, mod)
            ):
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "INDUSTRY_MODULE_DISABLED",
                        "message": (
                            f"Module '{mod}' is not available for business type '{industry}'. "
                            "Industry-specific modules activate only for matching tenants."
                        ),
                        "module": mod,
                        "industry": industry,
                    },
                )
            enabled = claims.get("enabled_modules")
            if (
                enabled is not None
                and mod
                and mod not in packages_svc.ALWAYS_ON_MODULES
                and mod != "platform"
                and not mod.startswith("platform_")
                and mod not in enabled
            ):
                from app import entitlements

                for key, feature in entitlements.registry.FEATURES.items():
                    if mod in feature.modules and not entitlements.claims_have(claims, key):
                        raise entitlements.upgrade_error(industry, key)
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "PACKAGE_FEATURE_DISABLED",
                        "message": f"Module '{mod}' is not included in this tenant's package",
                        "module": mod,
                        "package_code": claims.get("package_code"),
                    },
                )
        role = claims.get("role", "")
        overrides = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
        # permissions in claims may be the full map from user; treat wildcard user override specially
        if overrides and overrides.get("*") == ["*"]:
            return claims
        # Custom roles: evaluate against the full stored permission map.
        if not is_system_role(role):
            if not has_permission(role, module, action, overrides=overrides):
                raise HTTPException(
                    status_code=403,
                    detail=f"Missing permission: {module}:{action}",
                )
            return claims
        user_overrides = None
        if overrides and module in overrides:
            user_overrides = {module: overrides[module]}
        if not has_permission(role, module, action, overrides=user_overrides if user_overrides else overrides):
            raise HTTPException(
                status_code=403,
                detail=f"Missing permission: {module}:{action}",
            )
        return claims

    return dep


# Backwards-compatible alias used by older call sites
def token(user_id: str, tenant_id: str, role: str, minutes: int | None = None) -> str:
    return create_access_token(user_id, tenant_id, role)
