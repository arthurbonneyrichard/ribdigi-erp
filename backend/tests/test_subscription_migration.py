"""The package restructure keeps what existing companies already have."""

from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from app import entitlements
from app import features
from app import models as m

pytestmark = pytest.mark.asyncio

_PATH = Path(__file__).resolve().parents[1] / "alembic/versions/20261205_0270_subscription_packages.py"


def _migration():
    spec = importlib.util.spec_from_file_location("subscription_migration", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_usage_tables_exist():
    """A mistyped table name would silently keep nothing."""
    mig = _migration()
    for feature, table, _condition in mig.USAGE:
        assert table in m.Base.metadata.tables, table
        assert feature in features.FEATURES


def test_migration_tiers_match_the_registry_as_shipped():
    mig = _migration()
    rank = {None: None, "starter": 1, "professional": 2, "enterprise": 3}
    for key, tiers in {**mig.TIERS, **mig.HAND_ADDED_TIERS}.items():
        feature = features.FEATURES[key]
        for industry, expected in zip(("retail", "restaurant", "hotel"), tiers):
            assert rank[feature.tier_for(industry)] == expected, (key, industry)
        for package in ("starter", "professional", "enterprise"):
            for industry in ("retail", "restaurant", "wholesale", "pharmacy", "gym"):
                assert mig._included(package, industry, key) == entitlements.has_feature(package, industry, None, key), (
                    key, package, industry,
                )


async def _company(db, slug, package, industry="retail", **extra):
    row = m.Tenant(slug=slug, company_name=slug, status="active", industry=industry, package_code=package, **extra)
    db.add(row)
    await db.flush()
    return row


async def _run(db_engine):
    mig = _migration()
    async with db_engine.begin() as conn:
        return await conn.run_sync(lambda sync: mig.backfill(sync, now=datetime(2026, 12, 5)))


async def _get(db, tenant_id):
    return (
        await db.execute(select(m.Tenant).where(m.Tenant.id == tenant_id).execution_options(populate_existing=True))
    ).scalar_one()


async def test_store_allowances_are_kept(db_engine, db_session):
    pro = await _company(db_session, "pro", "professional")
    ent = await _company(db_session, "ent", "enterprise")
    one = await _company(db_session, "one", "starter")
    two = await _company(db_session, "two", "starter")
    own = await _company(db_session, "own", "professional", max_stores_override=3)
    for n in (1, 2):
        db_session.add(m.Store(tenant_id=two.id, name=f"Shop {n}", code=f"S{n}", is_active=True))
    await db_session.commit()
    ids = [x.id for x in (pro, ent, one, two, own)]

    await _run(db_engine)

    got = [(await _get(db_session, i)).max_stores_override for i in ids]
    assert got == [5, 10, None, 2, 3]


async def test_only_used_features_are_kept_and_running_twice_changes_nothing(db_engine, db_session):
    pro = await _company(db_session, "shop", "professional")
    idle = await _company(db_session, "idle", "professional")
    starter = await _company(db_session, "small", "starter")
    resto = await _company(
        db_session, "chop", "professional", "restaurant", document_numbering={"restaurant_online_orders": True}
    )
    hotel = await _company(db_session, "inn", "professional", "hotel")
    db_session.add_all(
        [
            m.ApiKey(tenant_id=pro.id, name="k", key_prefix="rdk_x", key_hash="h1"),
            m.BackupSettings(tenant_id=starter.id, enabled=True, last_run_at=datetime(2026, 12, 1)),
            # Switched on by default but never run: not used.
            m.BackupSettings(tenant_id=idle.id, enabled=True, last_run_at=None),
            m.ApiKey(tenant_id=hotel.id, name="k", key_prefix="rdk_y", key_hash="h2"),
        ]
    )
    await db_session.commit()
    ids = {x.slug: x.id for x in (pro, idle, starter, resto, hotel)}

    first = await _run(db_engine)
    second = await _run(db_engine)

    assert first["features_kept"] == 3, first
    assert second["features_kept"] == 0 and second["store_allowances"] == 0, second
    shop = await _get(db_session, ids["shop"])
    assert set(shop.feature_overrides) == {"api_access"}
    assert entitlements.tenant_has(shop, "api_access") and not entitlements.tenant_has(shop, "ai")
    assert (await _get(db_session, ids["idle"])).feature_overrides is None
    assert set((await _get(db_session, ids["small"])).feature_overrides) == {"scheduled_backup"}
    assert set((await _get(db_session, ids["chop"])).feature_overrides) == {"restaurant_website"}
    # Other business types keep it with the package itself.
    assert (await _get(db_session, ids["inn"])).feature_overrides is None

    # Kept access lasts only while the company stays on that package.
    entitlements.drop_lapsed_grants(shop, "starter")
    assert shop.feature_overrides is None


async def test_hand_added_modules_and_billing_currency(db_engine, db_session):
    added = await _company(
        db_session, "added", "starter", enabled_modules=["dashboard", "inventory", "ai"]
    )
    plain = await _company(db_session, "plain", "professional")
    db_session.add_all(
        [
            m.TenantBillingAccount(tenant_id=added.id, price_override_currency="USD"),
            m.TenantBillingAccount(tenant_id=plain.id),
        ]
    )
    await db_session.commit()
    ids = (added.id, plain.id)

    await _run(db_engine)

    row = await _get(db_session, ids[0])
    assert row.feature_overrides["ai"]["source"] == "owner" and entitlements.tenant_has(row, "ai")
    accounts = {
        a.tenant_id: a.billing_currency
        for a in (
            await db_session.execute(select(m.TenantBillingAccount).execution_options(populate_existing=True))
        ).scalars()
    }
    assert accounts == {ids[0]: "USD", ids[1]: "GHS"}


def test_old_catalog_prices_move_but_edited_ones_stay():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa

    spec = importlib.util.spec_from_file_location(
        "mig", Path(__file__).resolve().parents[1] / "alembic/versions/20261205_0270_subscription_packages.py"
    )
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE platform_billing_plans (id TEXT, package_code TEXT, industry TEXT, interval TEXT, amount NUMERIC, name TEXT)"
        ))
        for pid, pkg, industry, interval, amount in (
            ("a", "professional", None, "month", "499.00"),
            ("b", "professional", None, "year", "4990.00"),
            ("c", "starter", "hotel", "month", "349.00"),
            ("d", "enterprise", "retail", "month", "1250.00"),  # the owner already set their own price
        ):
            conn.execute(sa.text("INSERT INTO platform_billing_plans VALUES (:i,:p,:n,:t,:a,:m)"),
                         {"i": pid, "p": pkg, "n": industry, "t": interval, "a": amount, "m": pkg.title() + " monthly"})
        assert mig.reprice(conn) == 3
        got = {r[0]: float(r[1]) for r in conn.execute(sa.text("SELECT id, amount FROM platform_billing_plans"))}
    assert got == {"a": 189.0, "b": 1890.0, "c": 179.0, "d": 1250.0}
    with engine.begin() as conn:
        names = {r[0]: r[1] for r in conn.execute(sa.text("SELECT id, name FROM platform_billing_plans"))}
    assert names["a"] == "Silver monthly" and names["c"] == "Bronze monthly" and names["d"] == "Gold monthly"
