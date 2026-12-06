"""Commercial packages and per-tenant feature entitlements (software-owner controlled)."""

from __future__ import annotations

import calendar
from datetime import datetime
from typing import Any

from app import entitlements
from app.honesty import money_json

# Always available so tenants can log in, see home, and get security alerts.
# User Management is core tenant ops (Company Admin create/edit staff) — never package-strip it.
ALWAYS_ON_MODULES: frozenset[str] = frozenset(
    {"dashboard", "notifications", "security", "users", "staff_guide", "printers"}
)

# Modules a package may grant (excludes platform — software-owner only).
PACKAGEABLE_MODULES: tuple[str, ...] = (
    "dashboard",
    "company",
    "inventory",
    "sales",
    "pos",
    "purchasing",
    "expenses",
    "accounting",
    "credit",
    "tax",
    "stores",
    "hotel",
    "fmcg",
    "hospital",
    "restaurant",
    "bakery",
    "gym",
    "hrm",
    "reports",
    "notifications",
    "audit",
    "backup",
    "ai",
    "users",
    "security",
    "customers",
    "suppliers",
    "printers",
    "ecommerce",
)

# What a package includes is decided feature by feature in app.entitlements. Every package covers one
# store; companies that already had more keep their allowance on the company (max_stores_override).
# max_stores / max_companies: int or None (None = unlimited). Company == Tenant in this product,
# so max_companies is informational (always 1 company profile per tenant).
PACKAGES: dict[str, dict[str, Any]] = {
    code: {
        "code": code,
        "name": name,
        "description": description,
        "modules": list(PACKAGEABLE_MODULES),
        "max_companies": 1,
        "max_stores": 1,
    }
    for code, name, description in (
        ("trial", "Trial", "14-day evaluation with every feature"),
        ("starter", "Bronze", "One store: the essentials to sell, keep stock and keep books"),
        ("professional", "Silver", "One store: more control, automation of daily work and detailed reports"),
        ("enterprise", "Gold", "One store: every feature available for the industry"),
    )
}

VALID_PACKAGE_CODES = frozenset(PACKAGES.keys())
VALID_TERM_UNITS = frozenset({"months", "years"})

# Industry-specific modules are packageable but only activate for matching business types.
# Core modules (inventory, sales, POS, …) stay shared across industries.
INDUSTRY_SPECIFIC_MODULES: frozenset[str] = frozenset(
    {"hotel", "fmcg", "hospital", "restaurant", "bakery", "gym", "hrm", "ecommerce"}
)

# Business type → industry modules that may activate (in addition to shared core).
# Industries omitted here get no industry-specific modules (retail/mart/pharmacy/…).
INDUSTRY_MODULE_ALLOWLIST: dict[str, frozenset[str]] = {
    # HR runs for every industry on the one HR engine; each company's rows stay its own and
    # hrm.HR_AREAS_BY_INDUSTRY decides which parts of HR each business type gets.
    "hotel": frozenset({"hotel", "hrm"}),
    "restaurant": frozenset({"restaurant", "hrm"}),
    "fmcg": frozenset({"fmcg", "hrm"}),
    "bakery": frozenset({"bakery", "hrm"}),
    "gym": frozenset({"gym", "hrm"}),
    "hrm": frozenset({"hrm"}),
    "retail": frozenset({"ecommerce", "hrm"}),
    "pharmacy": frozenset({"ecommerce", "hrm"}),
    # Wholesale runs on the retail desk with the wholesale channel (trade.py: tiers, MOQ).
    "wholesale": frozenset({"hrm"}),
}

# Implemented industry verticals (must match shipped UI + APIs). Unimplemented
# verticals are never added to enabled_modules or the sidebar.
IMPLEMENTED_INDUSTRY_MODULES: frozenset[str] = frozenset({"hotel", "restaurant", "fmcg", "bakery", "gym", "hrm", "ecommerce"})

# Pharmacy stays recognizable for companies that already use it. New companies
# cannot choose it (VALID_INDUSTRIES / the create picker do not list it).
CANONICAL_INDUSTRIES: frozenset[str] = frozenset(
    {"retail", "hotel", "restaurant", "fmcg", "bakery", "gym", "hrm", "pharmacy", "wholesale"}
)

# Safe aliases → canonical customer industries. Removed desks do not map onto retail.
INDUSTRY_ALIASES: dict[str, str] = {
    "hospitality": "hotel",
    "hotels": "hotel",
    "lodging": "hotel",
    "accommodation": "hotel",
    "guest_house": "hotel",
    "guesthouse": "hotel",
    "retail_mart": "retail",
    "retail/mart": "retail",
    "resto": "restaurant",
    "food_service": "restaurant",
    "cafe": "restaurant",
    "wholesaler": "wholesale",
}


def canonicalize_industry(industry: str | None) -> str | None:
    """Map a stored/display industry to a canonical code, or None if invalid."""
    if industry is None:
        return None
    raw = str(industry).strip().lower().replace(" ", "_").replace("-", "_")
    if not raw:
        return None
    raw = INDUSTRY_ALIASES.get(raw, raw)
    if raw in CANONICAL_INDUSTRIES:
        return raw
    return None


def industry_allows_module(industry: str | None, module: str) -> bool:
    """Whether a module is allowed for the tenant's business type.

    Non-industry-specific (shared/core) modules always pass. Industry-specific
    modules require a matching, valid industry allowlist entry. Unknown or
    blank industry does not default to retail for vertical modules.
    """
    mod = (module or "").strip().lower()
    if not mod or mod not in INDUSTRY_SPECIFIC_MODULES:
        return True
    if mod not in IMPLEMENTED_INDUSTRY_MODULES:
        return False
    ind = canonicalize_industry(industry)
    if ind is None:
        return False
    return mod in INDUSTRY_MODULE_ALLOWLIST.get(ind, frozenset())


def filter_modules_for_industry(modules: list[str], industry: str | None) -> list[str]:
    """Drop industry-specific modules that do not belong to this business type."""
    return [m for m in modules if industry_allows_module(industry, m)]


def list_packages() -> list[dict[str, Any]]:
    """Built-in packages (with the owner's names) followed by the ones the owner added."""
    out = []
    for code, pkg in PACKAGES.items():
        row = entitlements.package_row(code) or {}
        out.append(
            {
                **pkg,
                "modules": list(pkg["modules"]),
                "name": row.get("name") or pkg["name"],
                "description": row.get("description") or pkg["description"],
                "base_code": code,
                "is_custom": False,
                "is_active": True,
            }
        )
    for row in entitlements.custom_packages():
        out.append(
            {
                "code": row["code"],
                "name": row["name"],
                "description": row["description"],
                "base_code": row["base_code"],
                "modules": list(PACKAGEABLE_MODULES),
                "max_companies": 1,
                "max_stores": row["max_stores"],
                "is_custom": True,
                "is_active": row["is_active"],
            }
        )
    return out


def package_modules(
    package_code: str | None, industry: str | None = None, overrides: dict | None = None
) -> list[str]:
    """The modules a package gives this kind of business (feature locks apply on top)."""
    locked = entitlements.locked_modules(package_code, industry, overrides)
    return [m for m in PACKAGEABLE_MODULES if m not in locked]


def add_calendar_months(dt: datetime, months: int) -> datetime:
    """Add whole months preserving time-of-day; clamp day to month length."""
    if months == 0:
        return dt
    total = dt.month - 1 + months
    year = dt.year + total // 12
    month = total % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def months_between(start: datetime, end: datetime) -> int:
    """Whole calendar months from start to end (floor). Negative if end < start."""
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return months


def term_to_months(term_value: int, term_unit: str) -> int:
    unit = (term_unit or "months").lower()
    if unit == "years":
        return int(term_value) * 12
    return int(term_value)


def resolve_enabled_modules(tenant) -> list[str]:
    """Effective module allowlist: package (or custom) ∩ business-type allowlist.

    Industry-specific modules (hotel, fmcg) only appear when the tenant's
    industry matches — even if the commercial package lists them. Frontend
    menus and backend ``require_permission`` both consume this list.
    """
    custom = getattr(tenant, "enabled_modules", None)
    industry = canonicalize_industry(getattr(tenant, "industry", None))
    if isinstance(custom, list) and custom:
        mods = [str(m).strip().lower() for m in custom if str(m).strip()]
        # Always merge always-on
        for m in ALWAYS_ON_MODULES:
            if m not in mods:
                mods.append(m)
    else:
        mods = package_modules(
            getattr(tenant, "package_code", None), industry, getattr(tenant, "feature_overrides", None)
        )
    filtered = filter_modules_for_industry(mods, industry)
    # Drop unimplemented verticals even if a custom override listed them.
    return [m for m in filtered if m not in INDUSTRY_SPECIFIC_MODULES or m in IMPLEMENTED_INDUSTRY_MODULES]


def module_allowed(tenant, module: str) -> bool:
    mod = (module or "").strip().lower()
    if not mod or mod == "platform":
        return True  # platform gated by role elsewhere
    if mod in ALWAYS_ON_MODULES:
        return True
    if not industry_allows_module(getattr(tenant, "industry", None), mod):
        return False
    return mod in resolve_enabled_modules(tenant)


def usage_snapshot(tenant, *, now: datetime | None = None) -> dict[str, Any]:
    """Months/years assigned, used, and remaining until renewal."""
    now = now or datetime.utcnow()
    starts = getattr(tenant, "subscription_starts_at", None)
    ends = getattr(tenant, "subscription_ends_at", None)
    term_value = getattr(tenant, "subscription_term_value", None)
    term_unit = getattr(tenant, "subscription_term_unit", None) or "months"
    package_code = getattr(tenant, "package_code", None) or "trial"

    # Fall back to trial window when paid term not assigned yet
    if starts is None and getattr(tenant, "created_at", None):
        starts = tenant.created_at
    if ends is None and getattr(tenant, "trial_ends_at", None):
        ends = tenant.trial_ends_at

    months_assigned = None
    if term_value is not None:
        months_assigned = term_to_months(int(term_value), str(term_unit))
    elif starts and ends:
        months_assigned = max(0, months_between(starts, ends))

    months_used = 0
    months_remaining = None
    days_remaining = None
    years_assigned = None
    years_used = None
    years_remaining = None

    if starts:
        months_used = max(0, months_between(starts, now))
    if ends:
        days_remaining = (ends.date() - now.date()).days
        months_remaining = max(0, months_between(now, ends))
        if days_remaining < 0:
            months_remaining = 0

    if months_assigned is not None:
        years_assigned = money_json(round(months_assigned / 12, 2))
    if months_used is not None:
        years_used = money_json(round(months_used / 12, 2))
    if months_remaining is not None:
        years_remaining = money_json(round(months_remaining / 12, 2))

    enabled = resolve_enabled_modules(tenant)
    from app import store_entitlements as store_ent_svc

    return {
        "package_code": package_code,
        "package_name": entitlements.package_name(package_code),
        "term_value": term_value,
        "term_unit": term_unit if term_value is not None else None,
        "months_assigned": months_assigned,
        "years_assigned": years_assigned,
        "months_used": months_used,
        "years_used": years_used,
        "months_remaining": months_remaining,
        "years_remaining": years_remaining,
        "days_remaining": days_remaining,
        "subscription_starts_at": starts,
        "subscription_ends_at": ends,
        "package_assigned_at": getattr(tenant, "package_assigned_at", None),
        "renewal_due": ends,
        "enabled_modules": enabled,
        "modules_customized": bool(
            isinstance(getattr(tenant, "enabled_modules", None), list)
            and getattr(tenant, "enabled_modules", None)
        ),
        # Store quotas (counts filled async via attach_store_usage / serialize paths)
        "package_max_stores": store_ent_svc.package_max_stores(package_code),
        "package_max_companies": store_ent_svc.package_max_companies(package_code),
        "max_stores_override": getattr(tenant, "max_stores_override", None),
        "store_limit": getattr(tenant, "store_limit", None),
        "subscription_store_entitlement": store_ent_svc.subscription_store_entitlement(tenant),
        "effective_store_limit": store_ent_svc.effective_store_limit(tenant),
        "max_stores": store_ent_svc.subscription_store_entitlement(tenant),
        "multi_store": store_ent_svc.is_multi_store(tenant),
        "unlimited_stores": store_ent_svc.subscription_store_entitlement(tenant) is None,
    }
