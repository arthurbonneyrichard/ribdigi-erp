"""Who may use the Ribdigi House CRM, and for what.

Two checks, both on the server, both every time:
1. the signed-in account belongs to Ribdigi House's own workspace, and
2. its role is listed below with the capability the route needs.

Never gate a CRM route with ``require_permission``: a company's own admin holds ``*``.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.db import get_db
from app.field_access import field_path_allowed, is_house_workspace
from app.rbac import HOUSE_CRM_ROLES
from app.security import current_claims

ALL_CAPS = frozenset(
    {
        "inbox", "contacts", "leads", "tickets", "assign", "view_all", "settings", "team", "reports",
        "quotes",  # make and send quotations
        "erp_support",  # look a company up
        "elevate",  # ask for time-limited access to help it
        "approve_access",  # allow someone else's request
        "campaigns",  # templates and campaigns
        "approve",  # approve campaigns and switch automation on
        "automation",
    }
)

CAPS: dict[str, frozenset[str]] = {
    "super_admin": ALL_CAPS,
    "platform_owner": ALL_CAPS,
    "platform_admin": ALL_CAPS,
    "platform_support": frozenset({"inbox", "contacts", "tickets", "view_all", "erp_support", "elevate"}),
    "crm_manager": frozenset(
        {"inbox", "contacts", "leads", "tickets", "assign", "view_all", "reports", "quotes", "erp_support", "approve_access", "campaigns", "approve", "automation"}
    ),
    "crm_supervisor": frozenset({"inbox", "contacts", "tickets", "assign", "view_all", "reports", "erp_support", "elevate", "approve_access"}),
    "crm_support": frozenset({"inbox", "contacts", "tickets", "erp_support"}),
    "crm_sales": frozenset({"inbox", "contacts", "leads", "quotes"}),
    "crm_engineer": frozenset({"inbox", "tickets", "erp_support", "elevate"}),
    "crm_marketing": frozenset({"contacts", "campaigns", "reports"}),
}

# Without view_all, the unassigned conversations a role may pick up (besides its own).
OPEN_QUEUES: dict[str, tuple[str, ...]] = {
    "crm_support": ("general", "support"),
    "crm_sales": ("general", "sales"),
    "crm_engineer": (),
}


def can(claims: dict, cap: str) -> bool:
    return cap in CAPS.get(str(claims.get("role") or ""), frozenset())


def need(claims: dict, cap: str) -> None:
    if not can(claims, cap):
        raise HTTPException(status_code=403, detail="Your CRM role does not allow this")


def require_crm(cap: str | None = None):
    """FastAPI dependency: Ribdigi House staff holding ``cap`` (any CRM role when ``cap`` is None)."""

    async def dep(claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)) -> dict:
        role = str(claims.get("role") or "")
        tenant = await db.get(m.Tenant, claims.get("tenant_id"))
        if tenant is None or role not in CAPS or not is_house_workspace(tenant):
            raise HTTPException(status_code=403, detail="Ribdigi House staff only")
        if cap:
            need(claims, cap)
        return claims

    return dep


def enforce_staff_paths(method: str, path: str, tenant) -> None:
    """A CRM staff account reaches the CRM and its own sign-in, profile and notifications only."""
    if not is_house_workspace(tenant):
        raise HTTPException(status_code=403, detail="CRM staff accounts belong to Ribdigi House only")
    if path.startswith("/api/v1/platform/crm/"):
        return
    if path.startswith("/api/v1/field/") or not field_path_allowed(method, path):
        raise HTTPException(
            status_code=403,
            detail={"code": "CRM_ONLY", "message": "This account is limited to the Ribdigi House CRM."},
        )


def is_crm_staff_role(role: str | None) -> bool:
    return (role or "") in HOUSE_CRM_ROLES
