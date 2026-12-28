"""Lifetime plans and prices (Ghana cedis, paid once). Mirrors desktop/electron/licence/plans.ts: change both together.

A plan is a number of devices per branch, counting the main computer. Extra branches are bought one at a time and add the
plan's device allowance again. A licence without a plan has no limits.
"""

from __future__ import annotations

PLANS: dict[str, dict] = {
    "starter": {"label": "Starter", "price_ghs": 3500, "devices_per_branch": 2},
    "business": {"label": "Business", "price_ghs": 6500, "devices_per_branch": 8},
}
EXTRA_BRANCH_PRICE_GHS = 3000
MAX_EXTRA_BRANCHES = 50


def price_ghs(plan: str | None, extra_branches: int = 0) -> int | None:
    if not plan:
        return None
    return int(PLANS[plan]["price_ghs"]) + int(extra_branches or 0) * EXTRA_BRANCH_PRICE_GHS


def limits(plan: str | None, extra_branches: int = 0) -> dict:
    if not plan:
        return {"branches": None, "devices": None}
    branches = 1 + int(extra_branches or 0)
    return {"branches": branches, "devices": int(PLANS[plan]["devices_per_branch"]) * branches}
