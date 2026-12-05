"""Guards that keep one industry's changes from leaking into another.

1. API: a company of one business type is refused every other desk's API.
2. Code: no new import from one desk's modules into another desk's.
3. Release tooling: the industry map covers every business type, and the impact report fails safe.
4. Database: migrations after the baseline only add, so rolling code back never needs a downgrade.
"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

import pytest

from app.tenants import VALID_INDUSTRIES
from tests.conftest import auth_headers

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("industry_impact", ROOT / "ops" / "industry" / "impact.py")
impact = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(impact)

# One read endpoint per desk, and the business types that may use it.
DESK_PROBES = {
    "restaurant": ("/api/v1/restaurant/tables", {"restaurant"}),
    "hotel": ("/api/v1/hotel/rooms", {"hotel"}),
    "fmcg": ("/api/v1/fmcg/schemes", {"fmcg"}),
    "bakery": ("/api/v1/bakery/items", {"bakery"}),
    "gym": ("/api/v1/gym/plans", {"gym"}),
    "ecommerce": ("/api/v1/ecommerce", {"retail", "pharmacy"}),
    "pharmacy": ("/api/v1/pharmacy/controlled-register", {"pharmacy"}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("industry", sorted(VALID_INDUSTRIES))
async def test_each_industry_reaches_only_its_own_desk(client, seeded, db_session, industry):
    ac, seed = client
    seed["t1"].industry = industry
    await db_session.commit()
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")

    wrong = []
    for desk, (url, allowed) in DESK_PROBES.items():
        res = await ac.get(url, headers=admin)
        if industry in allowed:
            if res.status_code != 200:
                wrong.append(f"{industry} should open {desk}: {res.status_code} {res.text[:160]}")
        elif res.status_code not in (403, 404):
            wrong.append(f"{industry} must not open {desk}: {res.status_code}")
    assert not wrong, "\n".join(wrong)


# Imports between desks that existed on 5 Dec 2026. Do not add to this list without a design reason:
# every entry means a change in the second desk can change the first.
KNOWN_CROSS_DESK_IMPORTS = {
    ("bakery", "hotel"),
    ("fmcg_batches", "pharmacy"),
    ("fmcg_field", "hrm_time"),
    ("fmcg_mfg", "pharmacy"),
    ("fmcg_orders", "pharmacy"),
    ("fmcg_quality", "pharmacy"),
    ("fmcg_tracking", "hrm_time"),
    ("fmcg_warehouse", "pharmacy"),
    ("gym_access", "hotel"),
    ("gym_facilities", "hotel"),
    ("hrm", "restaurant_tips"),
    ("restaurant_tips", "hrm"),
    ("restaurant_tips", "hrm_time"),
}


def test_no_new_imports_between_industry_desks():
    graph = impact.import_graph(ROOT)
    found = set()
    for module, imports in graph.items():
        mine = impact.module_owners(module)
        for target in imports:
            theirs = impact.module_owners(target)
            if mine and theirs and not (mine & theirs):
                found.add((module, target))
    new = found - KNOWN_CROSS_DESK_IMPORTS
    assert not new, f"New imports between industry desks (move the shared part into a shared module): {sorted(new)}"


def test_industry_map_covers_every_business_type_with_tests():
    assert set(impact.INDUSTRIES) == set(VALID_INDUSTRIES)
    for name in impact.INDUSTRIES:
        own = [f for f in impact.test_files(name, ROOT) if Path(f).name not in impact.CONFIG["shared_tests"]]
        assert own, f"{name} has no tests of its own"
    for shared in impact.CONFIG["shared_tests"]:
        assert (ROOT / "backend" / "tests" / shared).is_file(), shared


def test_impact_report_fails_safe():
    graph = impact.import_graph(ROOT)
    # A restaurant screen touches the restaurant only.
    screen = impact.impact(["frontend/app/(dashboard)/restaurant/guests/page.tsx"], graph)
    assert screen == {"industries": ["restaurant"], "shared_change": False, "reasons": []}
    # Shared files, unknown files and migrations touch everyone.
    for path in ("backend/app/models.py", "frontend/components/Shell.tsx", "backend/alembic/versions/x.py", "new-folder/x"):
        assert impact.impact([path], graph)["industries"] == sorted(VALID_INDUSTRIES), path
    # restaurant.py is called by shared accounting, tax and inventory code, so it is not restaurant-only.
    assert impact.impact(["backend/app/restaurant.py"], graph)["shared_change"] is True
    # Documentation alone touches no one.
    assert impact.impact(["docs/x.md"], graph)["industries"] == []


# The newest migration that existed when this rule began. Older ones are history and are not judged.
MIGRATION_BASELINE = "20261203_0252"
_DESTRUCTIVE_CALLS = {"drop_table", "drop_column", "rename_table", "alter_column", "drop_constraint"}
_DESTRUCTIVE_SQL = re.compile(r"\b(DROP\s+(TABLE|COLUMN|SCHEMA)|TRUNCATE|DELETE\s+FROM|RENAME\s+(TO|COLUMN))\b", re.I)


def destructive_steps(source: str) -> list[str]:
    """Steps in upgrade() that old code could not survive."""
    tree = ast.parse(source)
    upgrade = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "upgrade"), None)
    if upgrade is None:
        return []
    found = []
    for node in ast.walk(upgrade):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            name = node.func.attr
            if name in _DESTRUCTIVE_CALLS:
                found.append(name)
            if name == "add_column":
                for column in (a for a in node.args if isinstance(a, ast.Call)):
                    kw = {k.arg: k.value for k in column.keywords}
                    required = isinstance(kw.get("nullable"), ast.Constant) and kw["nullable"].value is False
                    if required and "server_default" not in kw:
                        found.append("required column without a server default")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _DESTRUCTIVE_SQL.search(node.value):
            found.append("destructive SQL")
    return found


def test_destructive_migration_detector():
    assert destructive_steps("def upgrade():\n    op.drop_column('a', 'b')\n") == ["drop_column"]
    assert destructive_steps("def upgrade():\n    op.execute('DELETE FROM users')\n") == ["destructive SQL"]
    required = "def upgrade():\n    op.add_column('a', sa.Column('b', sa.String(), nullable=False))\n"
    assert destructive_steps(required) == ["required column without a server default"]
    safe = "def upgrade():\n    op.add_column('a', sa.Column('b', sa.String(), nullable=True))\n\ndef downgrade():\n    op.drop_column('a', 'b')\n"
    assert destructive_steps(safe) == []


def test_new_migrations_only_add():
    problems = []
    for file in sorted((ROOT / "backend" / "alembic" / "versions").glob("*.py")):
        if file.name[: len(MIGRATION_BASELINE)] <= MIGRATION_BASELINE:
            continue
        source = file.read_text(encoding="utf-8")
        if "destructive-approved:" in source:  # a reviewed exception with its backup and rollback plan written down
            continue
        steps = destructive_steps(source)
        if steps:
            problems.append(f"{file.name}: {', '.join(sorted(set(steps)))}")
    assert not problems, (
        "These migrations would break a code rollback. Make them additive, or add a "
        "'destructive-approved: <backup and rollback plan>' comment after review:\n" + "\n".join(problems)
    )
