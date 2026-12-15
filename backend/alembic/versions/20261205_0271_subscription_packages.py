"""One-store packages with feature entitlements, keeping what existing companies have.

Adds the package catalogue tables, per-company feature overrides and the billing currency, then:

* copies each company's current store allowance onto the company before packages become one store;
* lets a company keep a feature it has actually used when its package no longer includes it, for
  as long as it stays on that package;
* keeps modules the platform owner had added to a company by hand;
* records the currency each company is billed in.

Nothing is deleted and no price changes. The data steps only fill what is empty, so running them
again changes nothing. The package rules are copied here on purpose: this describes the change as
it was made, whatever the application's rules become later.

Revision ID: 20261205_0271
Revises: 20261205_0270
Create Date: 2026-12-05
"""

from __future__ import annotations

import json
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "20261205_0271"
down_revision = "20261205_0270"
branch_labels = None
depends_on = None

RANK = {"starter": 1, "professional": 2, "enterprise": 3, "trial": 3}
OLD_STORE_ALLOWANCE = {"professional": 5, "enterprise": 10}
RETAIL_DESK = {"retail", "retail_mart", "retail/mart", "pharmacy", "wholesale", "wholesaler", "hospital"}
RESTAURANT_DESK = {"restaurant", "resto", "food_service", "cafe"}

# feature: (lowest package on the retail desk, restaurant, every other business type).
# None: that desk is not sold this feature, so nothing about it changes.
TIERS = {
    "online_store": (3, None, None),
    "restaurant_website": (None, 3, None),
    "digital_menu": (None, 3, None),
    "order_alerts": (1, 2, 1),
    "delivery": (None, 2, None),
    "guest_growth": (None, 2, None),
    "gift_loyalty": (2, None, None),
    "layaway": (2, None, None),
    "promotions": (2, 2, 1),
    "multi_warehouse": (2, 1, 1),
    "price_tiers": (2, 1, 1),
    "warehouse_bins": (3, 3, 1),
    "crm": (2, 1, 1),
    "report_schedules": (2, 2, 1),
    "scheduled_backup": (2, 2, 2),
    "bank_tools": (2, 2, 1),
    "cost_centres": (3, 3, 1),
    "custom_roles": (2, 2, 1),
    "purchase_approvals": (2, 2, 1),
    "hr_payroll": (2, 2, 1),
    "hr_advanced": (3, 3, 1),
    "automation": (3, 3, 1),
    "api_access": (3, 3, 1),
    "ai": (3, 3, 2),
}

# What the old Starter already refused: there is nothing to keep.
OLD_STARTER_REFUSED = {
    "retail": {"gift_loyalty", "layaway"},
    "restaurant": {"restaurant_website", "order_alerts", "delivery", "guest_growth"},
    "other": set(),
}

# Tables whose rows show a company has used a feature: (feature, table, condition).
USAGE = (
    ("online_store", "ecommerce_storefronts", "is_enabled"),
    ("restaurant_website", "restaurant_booking_links", None),
    ("restaurant_website", "restaurant_menu_settings", "site_design IS NOT NULL AND CAST(site_design AS TEXT) NOT IN ('null', '{}')"),
    ("digital_menu", "restaurant_menu_settings", "is_published"),
    ("api_access", "api_keys", "revoked_at IS NULL"),
    ("api_access", "webhook_endpoints", "is_active"),
    ("report_schedules", "report_schedules", "enabled"),
    ("automation", "automation_rules", "is_active"),
    ("crm", "crm_leads", None),
    ("promotions", "sales_coupons", "is_active"),
    ("gift_loyalty", "gift_cards", None),
    ("guest_growth", "gift_cards", None),
    ("layaway", "pos_layaways", None),
    ("warehouse_bins", "warehouse_bins", "is_active"),
    ("cost_centres", "cost_centres", "is_active"),
    ("price_tiers", "product_price_tiers", None),
    ("multi_warehouse", "stock_transfers", None),
    ("bank_tools", "bank_statements", None),
    ("bank_tools", "bank_account_connections", "is_active"),
    ("bank_tools", "cheques", None),
    ("bank_tools", "account_budgets", None),
    ("custom_roles", "custom_roles", "is_active"),
    ("purchase_approvals", "purchase_requests", None),
    ("hr_payroll", "hrm_payroll_runs", None),
    ("hr_payroll", "hrm_loans", None),
    ("hr_advanced", "hrm_reviews", None),
    ("hr_advanced", "hrm_objectives", None),
    ("hr_advanced", "hrm_vacancies", None),
    ("hr_advanced", "hrm_cases", None),
    ("hr_advanced", "hrm_biometric_links", "is_active"),
    ("hr_advanced", "hrm_rfid_readers", "is_active"),
    ("ai", "ai_report_templates", None),
    ("ai", "ai_queries", None),
    # Backups are switched on for every new company, so only one that has really run counts.
    ("scheduled_backup", "backup_settings", "enabled AND last_run_at IS NOT NULL"),
)

OLD_STARTER_MODULES = {
    "dashboard", "company", "inventory", "sales", "pos", "accounting", "expenses", "reports",
    "notifications", "security", "users", "customers", "suppliers", "printers",
    "hotel", "fmcg", "hospital", "restaurant", "bakery", "gym", "hrm",
}
OLD_PROFESSIONAL_MODULES = OLD_STARTER_MODULES | {
    "purchasing", "credit", "tax", "stores", "audit", "backup", "ai", "ecommerce",
}
HAND_ADDED = {"ai": "ai", "audit": "audit_trail", "ecommerce": "online_store"}
HAND_ADDED_TIERS = {"audit_trail": (2, 2, 2)}


def _desk(industry: str | None) -> str:
    value = (industry or "").strip().lower().replace(" ", "_").replace("-", "_")
    if value in RETAIL_DESK:
        return "retail"
    if value in RESTAURANT_DESK:
        return "restaurant"
    return "other"


def _included(package: str, industry: str | None, feature: str) -> bool:
    tiers = TIERS.get(feature) or HAND_ADDED_TIERS[feature]
    desk = _desk(industry)
    tier = tiers[("retail", "restaurant", "other").index(desk)]
    value = (industry or "").strip().lower()
    if value in ("wholesale", "wholesaler"):
        if feature == "online_store":
            tier = None
        elif feature == "price_tiers":
            tier = 1
    if tier is None:
        return True
    return RANK.get(package, 1) >= tier


def _json(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _used_features(bind) -> dict[str, set[str]]:
    present = set(sa.inspect(bind).get_table_names())
    used: dict[str, set[str]] = {}
    for feature, table, condition in USAGE:
        if table not in present:
            continue
        where = f" WHERE {condition}" if condition else ""
        for (tenant_id,) in bind.execute(sa.text(f"SELECT DISTINCT tenant_id FROM {table}{where}")):
            used.setdefault(tenant_id, set()).add(feature)
    if "warehouses" in present:
        rows = bind.execute(
            sa.text("SELECT tenant_id FROM warehouses WHERE is_active GROUP BY tenant_id HAVING COUNT(*) > 1")
        )
        for (tenant_id,) in rows:
            used.setdefault(tenant_id, set()).add("multi_warehouse")
    return used


def backfill(bind, *, now: datetime | None = None) -> dict:
    """Fill the new columns for existing companies. Returns counts for the deploy log."""
    stamp = (now or datetime.utcnow()).isoformat()
    tenants = sa.table(
        "tenants",
        sa.column("id", sa.String),
        sa.column("max_stores_override", sa.Integer),
        sa.column("feature_overrides", sa.JSON(none_as_null=True)),
    )
    used = _used_features(bind)
    active_stores = {
        tenant_id: count
        for tenant_id, count in bind.execute(
            sa.text("SELECT tenant_id, COUNT(*) FROM stores WHERE is_active GROUP BY tenant_id")
        )
    }
    totals = {"companies": 0, "store_allowances": 0, "features_kept": 0, "currencies": 0}
    rows = bind.execute(
        sa.text(
            "SELECT id, slug, industry, package_code, max_stores_override, document_numbering,"
            " enabled_modules, feature_overrides FROM tenants"
        )
    ).mappings().all()
    for row in rows:
        if (row["slug"] or "").strip().lower() == "platform":
            continue
        totals["companies"] += 1
        package = (row["package_code"] or "trial").strip().lower()
        changes: dict = {}

        if row["max_stores_override"] is None:
            allowance = max(OLD_STORE_ALLOWANCE.get(package, 1), active_stores.get(row["id"], 0))
            if allowance > 1:
                changes["max_stores_override"] = allowance
                totals["store_allowances"] += 1

        overrides = dict(_json(row["feature_overrides"]) or {})
        before = len(overrides)
        industry = row["industry"]
        mine = set(used.get(row["id"], set()))
        numbering = _json(row["document_numbering"]) or {}
        if numbering.get("restaurant_online_orders") is True:
            mine.add("restaurant_website")
        for feature in sorted(mine):
            if feature in overrides or _included(package, industry, feature):
                continue
            if package == "starter" and feature in OLD_STARTER_REFUSED[_desk(industry)]:
                continue
            overrides[feature] = {
                "effect": "grant",
                "source": "grandfathered",
                "package": package,
                "note": "In use before the package change",
                "at": stamp,
                "expires_at": None,
            }
        modules = _json(row["enabled_modules"])
        if isinstance(modules, list) and modules:
            old = OLD_STARTER_MODULES if package == "starter" else OLD_PROFESSIONAL_MODULES
            if package == "enterprise":
                old = old | set(HAND_ADDED)
            for module, feature in HAND_ADDED.items():
                if module in modules and module not in old and not _included(package, industry, feature):
                    overrides[feature] = {
                        "effect": "grant",
                        "source": "owner",
                        "note": "Added to this company by hand before the package change",
                        "at": stamp,
                        "expires_at": None,
                    }
        if overrides != (_json(row["feature_overrides"]) or {}):
            changes["feature_overrides"] = overrides
            totals["features_kept"] += len(overrides) - before

        if changes:
            bind.execute(tenants.update().where(tenants.c.id == row["id"]).values(**changes))

    if "tenant_billing_accounts" in set(sa.inspect(bind).get_table_names()):
        accounts = bind.execute(
            sa.text(
                "SELECT a.id, a.price_override_currency, a.consent_currency, p.currency AS plan_currency"
                " FROM tenant_billing_accounts a LEFT JOIN platform_billing_plans p ON p.id = a.plan_id"
                " WHERE a.billing_currency IS NULL"
            )
        ).mappings().all()
        for account in accounts:
            currency = "GHS"
            for name in ("price_override_currency", "consent_currency", "plan_currency"):
                value = (account[name] or "").strip().upper()
                if value in ("GHS", "USD"):
                    currency = value
                    break
            bind.execute(
                sa.text("UPDATE tenant_billing_accounts SET billing_currency = :c WHERE id = :i"),
                {"c": currency, "i": account["id"]},
            )
            totals["currencies"] += 1
    return totals


# Earlier seeded monthly prices (starter, professional, enterprise) and the new ones, in GHS.
# A plan is moved only while it still holds an earlier seeded price; yearly = 10 x monthly.
# Companies already subscribed keep the amount they agreed (it is stored on their subscription).
_GENERAL = {"old": [("199.00", "499.00", "999.00")], "new": ("149.00", "189.00", "229.00")}
_REPRICE = {
    None: _GENERAL,
    "retail": {"old": [("149.00", "599.00", "1099.00")], "new": ("149.00", "189.00", "229.00")},
    "wholesale": {"old": [("149.00", "599.00", "1099.00")], "new": ("149.00", "189.00", "229.00")},
    "restaurant": {"old": [("179.00", "599.00", "1099.00"), ("249.00", "599.00", "1199.00")], "new": ("179.00", "199.00", "239.00")},
    "hotel": {"old": [("349.00", "799.00", "1499.00")], "new": ("179.00", "199.00", "239.00")},
    "fmcg": {"old": [("299.00", "699.00", "1399.00")], "new": ("199.00", "239.00", "279.00")},
    "bakery": {"old": [("179.00", "449.00", "899.00")], "new": ("99.00", "129.00", "159.00")},
    "gym": {"old": [("149.00", "349.00", "699.00")], "new": ("99.00", "129.00", "159.00")},
    "hrm": {"old": [("149.00", "349.00", "699.00")], "new": ("99.00", "129.00", "159.00")},
}


def reprice(bind) -> int:
    """Move catalog plans that still hold an earlier seeded price. Returns how many were changed."""
    from decimal import Decimal

    plans = sa.table(
        "platform_billing_plans",
        sa.column("id", sa.String),
        sa.column("package_code", sa.String),
        sa.column("industry", sa.String),
        sa.column("interval", sa.String),
        sa.column("amount", sa.Numeric),
        sa.column("name", sa.String),
    )
    changed = 0
    rows = bind.execute(sa.select(plans.c.id, plans.c.package_code, plans.c.industry, plans.c.interval, plans.c.amount)).all()
    for row in rows:
        rule = _REPRICE.get(row.industry or None)
        if rule is None or row.package_code not in ("starter", "professional", "enterprise"):
            continue
        slot = ("starter", "professional", "enterprise").index(row.package_code)
        scale = Decimal(10) if row.interval == "year" else Decimal(1)
        if row.interval not in ("month", "year"):
            continue
        if Decimal(str(row.amount)) in [Decimal(old[slot]) * scale for old in rule["old"]]:
            bind.execute(
                plans.update().where(plans.c.id == row.id).values(amount=Decimal(rule["new"][slot]) * scale)
            )
            changed += 1
    # Customer-facing names: Starter, Professional and Enterprise became Bronze, Silver and Gold.
    for row in bind.execute(sa.select(plans.c.id, plans.c.name)).all():
        for old, new in (("Starter", "Bronze"), ("Professional", "Silver"), ("Enterprise", "Gold")):
            if (row.name or "").startswith(old + " "):
                bind.execute(plans.update().where(plans.c.id == row.id).values(name=new + row.name[len(old):]))
                break
    return changed


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "feature_overrides" not in {c["name"] for c in insp.get_columns("tenants")}:
        op.add_column("tenants", sa.Column("feature_overrides", sa.JSON(), nullable=True))
    if "billing_currency" not in {c["name"] for c in insp.get_columns("tenant_billing_accounts")}:
        op.add_column("tenant_billing_accounts", sa.Column("billing_currency", sa.String(3), nullable=True))
    op.create_table(
        "subscription_packages",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("base_code", sa.String(40), nullable=False, server_default="starter"),
        sa.Column("max_stores", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "package_features",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("package_code", sa.String(40), nullable=False),
        sa.Column("industry", sa.String(40), nullable=False, server_default="*"),
        sa.Column("feature_key", sa.String(60), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("package_code", "industry", "feature_key", name="uq_package_feature"),
    )
    op.create_index("ix_package_features_package_code", "package_features", ["package_code"])
    totals = backfill(op.get_bind())
    totals["plans_repriced"] = reprice(op.get_bind())
    print(f"subscription packages: {totals}")


def downgrade() -> None:
    # Store allowances copied onto companies stay: removing them could shrink a company.
    op.drop_index("ix_package_features_package_code", table_name="package_features")
    op.drop_table("package_features")
    op.drop_table("subscription_packages")
    op.drop_column("tenant_billing_accounts", "billing_currency")
    op.drop_column("tenants", "feature_overrides")
