# Industry release protection

**Date:** 6 December 2026

## What exists

| Safeguard | Where | Status |
| --- | --- | --- |
| Impact analysis (changed file → industries → test targets) | `ops/release/industry_impact.py` | New. Run `python ops/release/industry_impact.py --base origin/main` |
| Per-industry regression jobs (retail, restaurant, hotel, bakery, fmcg, gym, hrm, pharmacy) | `.github/workflows/ci.yml` `industry-regression` | New. Failures name the industry |
| Impact summary on every push/PR | `ci.yml` `industry-impact` | New, informational |
| Full backend suite + frontend build | `ci.yml` `backend`, `frontend` | Existing. **This is the release gate** |
| Module gate (a tenant only reaches its industry's APIs) | `test_industry_module_gate_r1.py`, `packages.INDUSTRY_MODULE_ALLOWLIST` | Existing, passing |
| Tenant isolation | `test_tenant_isolation*.py` | Existing, passing |
| Branches | `main` develops, `production` deploys (Dokploy) | Existing (AGENTS.md) |

## Rules

1. A change touching only industry-owned files (see `OWNED` in the script) affects that industry plus the isolation tests.
2. Anything not listed as owned is **shared** (sales, inventory, accounting, models, Shell, globals.css, migrations). A shared change requires the full suite green and a look at every industry that reads the file.
3. Migrations are always shared: additive, nullable or defaulted, no drops or renames of columns in use. A verified backup (`POST /backup` then verify) and a stated downgrade step are required before production.
4. Merge to `production` only from a green `main` commit. Never force-push.

## Rollback

- Code: `git revert <merge>` on `production`, push, Dokploy redeploys the previous image.
- Schema: `alembic downgrade -1` only for migrations that have a tested downgrade; otherwise restore from the logical backup (`docs/DR_LOGICAL_BACKUP_RUNBOOK.md`). Cross-check with `GET /api/v1/health/ready` after.
- Health: `/api/v1/health` (live), `/api/v1/health/ready` (DB, Redis, broker), `/platform/monitor`.

## Limits (not claimed as done)

- Backend and frontend are **one deployable each**. Industries are not deployed independently; protection is by test selection, module gating and review, not separate artifacts.
- The `OWNED` map is file-name based. A new industry file that does not match a pattern is treated as shared (safe default, slower).
- `industry-regression` globs rely on test file naming (`test_<industry>*`). Industries with few tests (gym, pharmacy) are thinly protected. Retail tests are spread across `test_pos_*`, `test_product_*`, `test_stock_*`, `test_sales_*`.
- No automatic deploy approval or release-history tool exists beyond Git history and Dokploy's deployment log.
- `docs/TENANT_INDUSTRY_ISOLATION.md` dates from 18 Oct 2026 and lists only retail/hotel/restaurant; `VALID_INDUSTRIES` now has nine values.
