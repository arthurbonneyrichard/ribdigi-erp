"""Read-only: which companies would lose something when the one-store packages are deployed.

Run it against each database BEFORE the migration (it also works afterwards on a fresh copy):

    cd backend
    PYTHONPATH=. DATABASE_URL=postgresql+asyncpg://... python scripts/package_change_report.py

For every company it lists what it could use under the old packages and will not be able to use
under the new ones, after the migration keeps everything it can see being used. Only SELECT
statements are run and nothing is written.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from app import entitlements
from app.features import FEATURES

_MIGRATION = Path(__file__).resolve().parents[1] / "alembic/versions/20261205_0271_subscription_packages.py"

# Features that needed a module the old package may not have had.
OLD_MODULE_FOR = {
    "ai": "ai",
    "online_store": "ecommerce",
    "audit_trail": "audit",
    "customer_credit": "credit",
    "tax_returns": "tax",
    "store_network": "stores",
    "purchasing": "purchasing",
    "credit_module": "credit",
    "purchase_approvals": "purchasing",
}


def _migration():
    spec = importlib.util.spec_from_file_location("subscription_migration", _MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def losses(bind) -> list[dict]:
    mig = _migration()
    used = mig._used_features(bind)
    rows = bind.execute(
        sa.text(
            "SELECT id, slug, company_name, industry, package_code, enabled_modules, document_numbering"
            " FROM tenants ORDER BY slug"
        )
    ).mappings().all()
    out = []
    for row in rows:
        if (row["slug"] or "").strip().lower() == "platform":
            continue
        package = (row["package_code"] or "trial").strip().lower()
        industry = row["industry"]
        desk = mig._desk(industry)
        modules = mig._json(row["enabled_modules"])
        if not (isinstance(modules, list) and modules):
            modules = mig.OLD_STARTER_MODULES if package == "starter" else mig.OLD_PROFESSIONAL_MODULES
        kept = set(used.get(row["id"], set()))
        if (mig._json(row["document_numbering"]) or {}).get("restaurant_online_orders") is True:
            kept.add("restaurant_website")
        lost = []
        for key, feature in FEATURES.items():
            if entitlements.has_feature(package, industry, None, key) or key in kept:
                continue
            if OLD_MODULE_FOR.get(key) and OLD_MODULE_FOR[key] not in modules:
                continue  # the old package did not give it either
            if package == "starter" and key in mig.OLD_STARTER_REFUSED[desk]:
                continue
            lost.append(feature.label)
        if lost:
            out.append(
                {"company": row["company_name"], "slug": row["slug"], "industry": industry, "package": package, "loses": lost}
            )
    return out


async def main() -> None:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("Set DATABASE_URL to the database to report on.")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            report = await conn.run_sync(losses)
    finally:
        await engine.dispose()
    print(json.dumps(report, indent=2))
    print(f"{len(report)} compan{'y' if len(report) == 1 else 'ies'} would lose something.")


if __name__ == "__main__":
    asyncio.run(main())
