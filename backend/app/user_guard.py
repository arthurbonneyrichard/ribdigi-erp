"""Who may change whose account, and what they may hand out.

``users:write`` lets someone manage staff. It must not let them take over an account that
outranks them, or give anyone (themselves included) more than they hold.

- Platform staff are changed only from the platform Staff directory, never through ``/users``.
- Company admins are changed only by a company admin or the platform owner.
- Anyone else may only act on, and assign, permissions and record scope they hold themselves,
  inside the stores they are assigned to.
"""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m
from app.rbac import (
    has_permission,
    is_platform_role,
    permissions_for_role,
    record_scope_from_permissions,
    strip_meta_permissions,
)

# These roles may manage every account in their own company.
USER_ADMIN_ROLES = frozenset({"company_admin", "super_admin", "platform_owner"})
# Platform staff manage ordinary accounts in the platform workspace (never admins or staff).
_PLATFORM_USER_MANAGERS = frozenset({"platform_admin"})
_PROTECTED_TARGET_ROLES = frozenset({"company_admin", "super_admin"})
# Self-service modules every account gets; holding them is not a privilege to hand out.
_BASELINE_MODULES = frozenset({"notifications", "security", "staff_guide"})
_SCOPE_RANK = {"own": 0, "department": 1, "branch": 2, "all": 3}


def _forbid(message: str) -> HTTPException:
    return HTTPException(status_code=403, detail=message)


def _unrestricted(claims: dict) -> bool:
    return (claims.get("role") or "") in USER_ADMIN_ROLES | _PLATFORM_USER_MANAGERS


def assert_covers(claims: dict, role: str, permissions: dict | None) -> None:
    """The actor holds every permission in ``permissions`` (or the role's catalog entry)."""
    if _unrestricted(claims):
        return
    wanted = strip_meta_permissions(permissions) or strip_meta_permissions(permissions_for_role(role))
    actor_role = claims.get("role") or ""
    actor_perms = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    for module, actions in wanted.items():
        if module in _BASELINE_MODULES:
            continue
        for action in actions:
            if module == "*" or action == "*" or not has_permission(actor_role, module, action, overrides=actor_perms):
                raise _forbid(
                    "You cannot manage an account or role with more access than your own. Ask a company admin."
                )


def assert_scope(claims: dict, role: str, permissions: dict | None) -> None:
    """The actor does not hand out a wider record scope than their own."""
    if _unrestricted(claims):
        return
    wanted = record_scope_from_permissions(role, permissions)
    mine = claims.get("record_scope") or "own"
    if _SCOPE_RANK.get(wanted, 3) > _SCOPE_RANK.get(mine, 0):
        raise _forbid("You cannot give a wider record scope than your own. Ask a company admin.")


def assert_may_manage(claims: dict, target: m.User) -> None:
    """May this actor change, unlock, deactivate or delete this account?"""
    if is_platform_role(target.role) and target.role != "super_admin":
        raise _forbid("Manage platform staff from the platform Staff directory.")
    actor_role = claims.get("role") or ""
    if target.role in _PROTECTED_TARGET_ROLES:
        if actor_role not in USER_ADMIN_ROLES:
            raise _forbid("Only a company admin can change a company admin account.")
        return
    if target.id == claims.get("sub"):
        return
    perms = target.permissions if isinstance(target.permissions, dict) else None
    assert_covers(claims, target.role, perms)
    assert_scope(claims, target.role, perms)


async def assert_store_grant(
    db: AsyncSession, claims: dict, store_ids: list[str] | None
) -> None:
    """A store-limited actor may only assign stores from their own list, never "all stores"."""
    if _unrestricted(claims):
        return
    from app import store_access as store_access_svc

    mine = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    if mine is None:
        return
    wanted = [s for s in (store_ids or []) if s]
    if not wanted or not set(wanted) <= set(mine):
        raise _forbid("You can only assign the stores you are assigned to.")


def assert_not_own_access(claims: dict, target: m.User, *, changes_access: bool) -> None:
    """Nobody but an admin widens or moves their own stores, branch, department or scope."""
    if changes_access and target.id == claims.get("sub") and not _unrestricted(claims):
        raise _forbid("You cannot change your own record scope, stores, branch or department.")
