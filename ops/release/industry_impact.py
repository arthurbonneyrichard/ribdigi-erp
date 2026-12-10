#!/usr/bin/env python3
"""Industry impact analysis for a change set.

Usage:
    python ops/release/industry_impact.py [--base origin/main] [--json] [--files a b c]

Maps changed files to the industries they can affect and prints the pytest
selection that must pass. Industry-owned files affect only that industry;
anything not listed as owned is SHARED and affects every industry, so the full
regression set is required. Exit code 0 always (it informs CI, it does not
decide); CI runs the printed suites and fails on their result.

Limits (be honest): backend and frontend still ship as one image each, so this
selects tests, it does not deploy industries separately.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

INDUSTRIES = ["retail", "restaurant", "hotel", "bakery", "fmcg", "gym", "hrm", "pharmacy"]

# (regex on posix path) -> industry that exclusively owns the file.
OWNED = [
    (r"^backend/app/(restaurant|menu)[a-z_]*\.py$", "restaurant"),
    (r"^backend/app/hotel[a-z_]*\.py$", "hotel"),
    (r"^backend/app/bakery[a-z_]*\.py$", "bakery"),
    (r"^backend/app/fmcg[a-z_]*\.py$", "fmcg"),
    (r"^backend/app/gym[a-z_]*\.py$", "gym"),
    (r"^backend/app/hrm[a-z_]*\.py$", "hrm"),
    (r"^backend/app/(pharmacy|prescription|medicine)[a-z_]*\.py$", "pharmacy"),
    (r"^backend/app/(pos_extras|retail|ecommerce|gift_card|trade)[a-z_]*\.py$", "retail"),
    (r"^backend/tests/test_restaurant", "restaurant"),
    (r"^backend/tests/test_hotel", "hotel"),
    (r"^backend/tests/test_bakery", "bakery"),
    (r"^backend/tests/test_fmcg", "fmcg"),
    (r"^backend/tests/test_gym", "gym"),
    (r"^backend/tests/test_hrm", "hrm"),
    (r"^backend/tests/test_retail", "retail"),
    (r"^frontend/app/\(dashboard\)/restaurant/", "restaurant"),
    (r"^frontend/app/\(dashboard\)/hotel/", "hotel"),
    (r"^frontend/app/\(dashboard\)/bakery/", "bakery"),
    (r"^frontend/app/\(dashboard\)/fmcg/", "fmcg"),
    (r"^frontend/app/\(dashboard\)/gym/", "gym"),
    (r"^frontend/app/\(dashboard\)/hrm/", "hrm"),
    (r"^frontend/app/\(dashboard\)/(hospital|prescriptions)/", "pharmacy"),
    (r"^frontend/app/\(dashboard\)/(ecommerce|gift-cards)/", "retail"),
    (r"^frontend/app/storefront/", "retail"),
    (r"^frontend/components/Restaurant", "restaurant"),
    (r"^frontend/components/Hotel", "hotel"),
    (r"^frontend/components/Fmcg", "fmcg"),
    (r"^frontend/components/(Retail|PosGift|PosHold)", "retail"),
    (r"^frontend/components/(Medicine|Pharmacy)", "pharmacy"),
]

# Files that touch no runtime behaviour.
NEUTRAL = re.compile(r"^(docs/|marketing/|\.github/|ops/release/|.*\.md$)")

# Retail-primary pages shared with other industries via the common till/inventory
# code: changing them is SHARED (other industries read them), so no entry here.

# pytest -k / path selection per industry (relative to backend/).
SUITES = {
    "retail": ["tests/test_retail_*.py", "tests/test_pos_*.py", "tests/test_product_*.py",
               "tests/test_stock_*.py", "tests/test_sales_*.py", "tests/test_industry_*.py"],
    "restaurant": ["tests/test_restaurant*.py"],
    "hotel": ["tests/test_hotel*.py"],
    "bakery": ["tests/test_bakery*.py"],
    "fmcg": ["tests/test_fmcg*.py"],
    "gym": ["tests/test_gym*.py"],
    "hrm": ["tests/test_hrm*.py"],
    "pharmacy": ["tests/test_pharmacy*.py", "tests/test_prescription*.py"],
}
ALWAYS = ["tests/test_tenant_isolation*.py", "tests/test_industry_module_gate_r1.py",
          "tests/test_industry_tenant_modules.py", "tests/test_industry_dashboard_nav.py"]

SCHEMA = re.compile(r"^backend/alembic/versions/")


def changed_files(base: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", f"{base}...HEAD"], cwd=ROOT,
                         capture_output=True, text=True)
    if out.returncode != 0:
        out = subprocess.run(["git", "diff", "--name-only", base], cwd=ROOT,
                             capture_output=True, text=True)
    return [l.strip() for l in out.stdout.splitlines() if l.strip()]


def classify(files: list[str]) -> dict:
    owned: dict[str, list[str]] = {}
    shared: list[str] = []
    neutral: list[str] = []
    schema: list[str] = []
    for f in files:
        if NEUTRAL.match(f):
            neutral.append(f)
            continue
        if SCHEMA.match(f):
            schema.append(f)
            shared.append(f)  # one database model: a migration is always shared
            continue
        for pat, ind in OWNED:
            if re.match(pat, f):
                owned.setdefault(ind, []).append(f)
                break
        else:
            shared.append(f)
    if shared:
        affected = list(INDUSTRIES)
    else:
        affected = sorted(owned)
    suites: list[str] = []
    for ind in affected:
        suites += SUITES.get(ind, [])
    suites += ALWAYS
    return {
        "affected_industries": affected,
        "owned": owned,
        "shared": shared,
        "schema_changes": schema,
        "neutral": neutral,
        "requires_full_regression": bool(shared),
        "pytest_targets": sorted(set(suites)),
        "notes": (["Migration present: must be backward compatible (additive, nullable/defaulted) "
                   "and have a verified backup + downgrade path before production."] if schema else []),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    files = a.files if a.files is not None else changed_files(a.base)
    res = classify(files)
    if a.json:
        print(json.dumps(res, indent=2))
        return 0
    print(f"Changed files: {len(files)}")
    print("Affected industries:", ", ".join(res["affected_industries"]) or "none")
    if res["shared"]:
        print(f"SHARED files ({len(res['shared'])}) -> full regression for all industries:")
        for f in res["shared"][:25]:
            print("  ", f)
    for ind, fs in res["owned"].items():
        print(f"{ind}-only files: {len(fs)}")
    for n in res["notes"]:
        print("NOTE:", n)
    print("pytest targets:", " ".join(res["pytest_targets"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
