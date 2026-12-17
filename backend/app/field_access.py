"""Which paths a field marketer's token may reach.

Marketers are users on Ribdigi House's own workspace, so most routes would otherwise read that
workspace. Everything not listed here is refused, including routes added later.
"""

from __future__ import annotations

from fastapi import HTTPException

API = "/api/v1"
_ANY_METHOD_PREFIXES = (f"{API}/field/", f"{API}/auth/")
_EXACT = {
    (method, f"{API}{path}")
    for method, path in (
        ("GET", "/me"),
        ("PATCH", "/me"),
        ("GET", "/me/marketing-email"),
        ("PATCH", "/me/marketing-email"),
        ("GET", "/notifications"),
        ("GET", "/notifications/unread-count"),
        ("POST", "/notifications/read-all"),
        ("GET", "/notifications/settings"),
        ("PATCH", "/notifications/settings"),
        ("POST", "/privacy/deletion-requests"),
        ("GET", "/privacy/deletion-requests"),
    )
}


def _notification_toggle(method: str, path: str) -> bool:
    parts = path.removeprefix(f"{API}/notifications/").split("/")
    return method == "PATCH" and path.startswith(f"{API}/notifications/") and len(parts) == 2 and parts[1] in {"read", "unread"}


def _privacy_cancel(method: str, path: str) -> bool:
    return method == "POST" and path.startswith(f"{API}/privacy/deletion-requests/") and path.endswith("/cancel")


def field_path_allowed(method: str, path: str) -> bool:
    method = method.upper()
    if method == "OPTIONS":
        return True
    if any(path.startswith(prefix) for prefix in _ANY_METHOD_PREFIXES):
        return True
    return (method, path) in _EXACT or _notification_toggle(method, path) or _privacy_cancel(method, path)


def is_house_workspace(tenant) -> bool:
    from app.tenants import PROTECTED_TENANT_SLUGS

    slug = str(getattr(tenant, "slug", "") or "").strip().lower()
    tid = str(getattr(tenant, "id", "") or "").strip().lower()
    return slug in PROTECTED_TENANT_SLUGS or tid in PROTECTED_TENANT_SLUGS


def enforce_field_paths(method: str, path: str, tenant) -> None:
    if not is_house_workspace(tenant):
        raise HTTPException(status_code=403, detail="Field marketer accounts belong to Ribdigi House only")
    if not field_path_allowed(method, path):
        raise HTTPException(
            status_code=403,
            detail={"code": "FIELD_ONLY", "message": "This account is limited to the field marketing screens."},
        )
