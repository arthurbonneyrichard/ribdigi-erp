"""Whether a company has actually used a feature, so a package change can say what is at stake.

Not every feature leaves records (detailed reports, barcode labels, the audit trail), so "no use
found" never means "not used".
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import entitlements
from app import models as m
from app.features import FEATURES

# feature: ((table, extra condition), ...)
USAGE: dict[str, tuple[tuple[str, str | None], ...]] = {
    "online_store": (("ecommerce_storefronts", "is_enabled"),),
    "restaurant_website": (("restaurant_booking_links", None),),
    "digital_menu": (("restaurant_menu_settings", "is_published"),),
    "api_access": (("api_keys", "revoked_at IS NULL"), ("webhook_endpoints", "is_active")),
    "report_schedules": (("report_schedules", "enabled"),),
    "automation": (("automation_rules", "is_active"),),
    "crm": (("crm_leads", None),),
    "promotions": (("sales_coupons", "is_active"),),
    "gift_loyalty": (("gift_cards", None),),
    "guest_growth": (("gift_cards", None),),
    "layaway": (("pos_layaways", None),),
    "serials": (("product_serials", None),),
    "warehouse_bins": (("warehouse_bins", "is_active"),),
    "cost_centres": (("cost_centres", "is_active"),),
    "price_tiers": (("product_price_tiers", None),),
    "multi_warehouse": (("stock_transfers", None),),
    "bank_tools": (
        ("bank_statements", None),
        ("bank_account_connections", "is_active"),
        ("cheques", None),
        ("account_budgets", None),
    ),
    "custom_roles": (("custom_roles", "is_active"),),
    "purchase_approvals": (("purchase_requests", None),),
    "hr_payroll": (("hrm_payroll_runs", None), ("hrm_loans", None)),
    "hr_advanced": (
        ("hrm_reviews", None),
        ("hrm_objectives", None),
        ("hrm_vacancies", None),
        ("hrm_cases", None),
        ("hrm_biometric_links", "is_active"),
        ("hrm_rfid_readers", "is_active"),
    ),
    "ai": (("ai_report_templates", None), ("ai_queries", None)),
    "scheduled_backup": (("backup_settings", "enabled AND last_run_at IS NOT NULL"),),
}


async def in_use(db: AsyncSession, tenant_id: str, key: str) -> bool:
    for table, condition in USAGE.get(key, ()):
        extra = f" AND {condition}" if condition else ""
        found = await db.execute(
            text(f"SELECT 1 FROM {table} WHERE tenant_id = :t{extra} LIMIT 1"), {"t": tenant_id}
        )
        if found.first() is not None:
            return True
    return False


async def change_preview(db: AsyncSession, tenant: m.Tenant, package_code: str) -> dict:
    """What moving this company to ``package_code`` switches off and on. Changes nothing."""
    industry = tenant.industry
    overrides = tenant.feature_overrides if isinstance(tenant.feature_overrides, dict) else {}
    after = dict(overrides)
    if entitlements.clean_code(tenant.package_code) != entitlements.clean_code(package_code):
        after = {k: v for k, v in after.items() if not (isinstance(v, dict) and v.get("source") == "grandfathered")}
    loses, gains = [], []
    for key, feature in FEATURES.items():
        now = entitlements.has_feature(tenant.package_code, industry, overrides, key)
        then = entitlements.has_feature(package_code, industry, after, key)
        if now and not then:
            loses.append(
                {"key": key, "label": feature.label, "mode": feature.mode, "in_use": await in_use(db, tenant.id, key)}
            )
        elif then and not now:
            gains.append({"key": key, "label": feature.label})
    return {
        "from_package": entitlements.package_name(tenant.package_code),
        "to_package": entitlements.package_name(package_code),
        "loses": loses,
        "gains": gains,
    }
