# Industries: boundaries, tests, releases and rollback

**Date:** 5 December 2026.

## What can and cannot be deployed on its own

**No industry can be deployed on its own.** There is one FastAPI backend, one Next.js web app, one Celery worker and one Compose file on the `production` branch. Every release rebuilds and restarts all of them, for every industry.

What the code does give is separation inside that one deployment, plus checks that make cross-industry effects visible before release.

| Layer | Separated per industry | Shared by everyone |
| --- | --- | --- |
| API | `restaurant*.py`, `hotel*.py`, `bakery*.py`, `fmcg*.py`, `gym*.py`, `hrm*.py`, `pharmacy*.py`, `retail_*.py`, `wholesale_*.py` | `api.py`, `models.py`, `schemas.py`, `security.py`, `rbac.py`, inventory, purchasing, accounting, tax, reports, printers, receipts, jobs |
| Web | `/restaurant`, `/hotel`, `/bakery`, `/fmcg`, `/gym`, `/hrm` screens and their styles; the public menu, order, booking and stay pages | `Shell.tsx`, `lib/tenantNav.ts`, `globals.css`, `workspace.css`, shared components, `/pos` (retail and wholesale), back-office screens |
| Database | each desk's own tables (`restaurant_*`, `hotel_*`, …) | companies, users, products, stock, journals, suppliers, audit |

Retail has the weakest boundary: most of its code *is* the shared back office.

### Feature switches

Access is decided on the server by `tenants.enabled_modules`, filtered by `packages.INDUSTRY_MODULE_ALLOWLIST`, then by role (`rbac.py` and each desk's job gate) and by plan. The web menus follow the same list (`lib/tenantNav.ts`). Switches control who sees a finished feature. They are not a way to hide a broken one.

## Who depends on what

`ops/industry/industries.json` lists the files that belong to one industry. **Everything else is shared.**

```
python ops/industry/impact.py origin/production HEAD
```

The report fails safe:

- a shared or unlisted file (including every migration) affects all industries;
- a desk module that shared code imports is a *bridge* and affects all industries. `restaurant.py` is one: accounting, inventory, tax, dashboard, printers and reports call it. `hotel.py`, `fmcg.py`, `ecommerce.py` and `pharmacy.py` are similar;
- a desk module that another desk imports affects that desk too.

### Imports between desks that exist today

`test_no_new_imports_between_industry_desks` freezes this list. A new one fails CI.

| Importer | Imports | Why it matters |
| --- | --- | --- |
| `bakery`, `gym_access`, `gym_facilities` | `hotel` | a hotel change can change bakery and gym |
| `fmcg_batches`, `fmcg_mfg`, `fmcg_orders`, `fmcg_quality`, `fmcg_warehouse` | `pharmacy` | batch and expiry rules are shared with FMCG |
| `fmcg_field`, `fmcg_tracking` | `hrm_time` | location checks |
| `restaurant_tips` ↔ `hrm`, `hrm_time` | | tips are paid on payslips and shared out by hours |

Moving the shared parts of `hotel` and `pharmacy` into neutral modules is the next worthwhile step. It was not done here, because it touches working code in four industries.

### Shared components: handle as high risk

| Component | Used by | Before changing it |
| --- | --- | --- |
| `models.py`, migrations | all | additive only; back up first |
| `Shell.tsx`, `tenantNav.ts` | all menus | menu snapshot test; check one company per industry |
| `globals.css`, `workspace.css` | every screen | look at desktop, tablet and phone; prefer the desk's own stylesheet |
| `security.py`, `rbac.py`, `auth_guard.py` | all sign-ins and permissions | isolation tests |
| `accounting.py`, `inventory.py`, `tax.py` | every industry's books and stock | ledger reconciliation tests |
| `receipt_print.py`, `printers*.py` | every receipt and kitchen ticket | print tests for restaurant, retail, bakery |

## Tests

CI (`.github/workflows/ci.yml`) runs:

| Job | What |
| --- | --- |
| `backend` | the whole backend suite |
| `frontend` | production build |
| `web-tests` | `npm run test:offline`, including menu isolation (`lib/industryNav.test.ts`) |
| `industry (<name>)` | one job per business type: its own test files plus the shared ones in `industries.json` |
| `postgres` | tests that send requests at the same time (sign-in lockout, load capacity), against a throwaway Postgres; the SQLite jobs skip them |
| `release-gate` | green only when all of the above are green; the summary lists the industries touched |

Run one industry locally:

```
cd backend
PYTHONPATH=. pytest -n 4 --dist loadfile $(python ../ops/industry/impact.py --tests restaurant)
```

The isolation guard (`tests/test_industry_isolation_guard.py`) checks that each business type can open only its own desk's API, that no new desk-to-desk import appears, that every business type has its own tests, and that new migrations only add.

**Menu snapshot:** `lib/industryNav.golden.json` holds the reviewed restaurant, hotel, bakery, FMCG, gym and HRM menus. After an intended change run `UPDATE_NAV_GOLDEN=1 npm run test:offline` and review the diff. Retail's menu is built inside the shared shell and has no snapshot yet.

**Coverage limits:** the per-industry suites are API and source-level tests. There is no automated signed-in browser suite in CI. Pharmacy and wholesale have only two test files of their own.

## Releasing

1. Merge tested work into `main`.
2. `python ops/release/release.py plan` shows the commits, affected industries, migrations and CI result.
3. If there are migrations, take a backup and check it restores.
4. Check one company of each affected industry.
5. `python ops/release/release.py promote --approve <every affected industry>` (dry run), then add `--execute`.
6. After Dokploy redeploys: `GET /api/v1/health/ready`, sign in to one company per affected industry.

The tool refuses to push when `release-gate` is not green for that exact commit, when an affected industry is not approved, or when the merged tree differs from the tested tree. Each release is an annotated tag `release-YYYYMMDD-HHMM` recording what was tested, the previous production commit and who was approved (`release.py history`). History starts with the first release made with the tool.

**These checks only bind people who use the tool.** Dokploy deploys any push to `production`. To make the gate binding, the repository owner needs to protect the `production` branch on GitHub and require the `release-gate` check. This has not been switched on.

## Rolling back

```
python ops/release/release.py rollback --to <previous commit or tag>            # dry run
python ops/release/release.py rollback --to <previous commit or tag> --execute
```

**Do not simply redeploy an older commit after a release that added a migration.** At start-up `scripts/bootstrap.py` runs `alembic upgrade head`; older code does not know the database's revision and, in production, exits. The tool makes a new commit with the old code **and the newer migration files**, checks that Alembic loads with a single head, and pushes that. The database is not downgraded.

This works only while migrations are additive, which the guard test enforces for everything after revision `20261203_0252`. A reviewed exception needs a `destructive-approved:` comment stating the backup and recovery plan.

If data itself is damaged, a code rollback does not repair it: use `docs/DR_LOGICAL_BACKUP_RUNBOOK.md` or `docs/DR_WAL_PITR_RUNBOOK.md`.

## Moving to separate deployments later

Independent deployment would need separate backend and web images per industry, a versioned contract for the shared tables and APIs, and a migration process that serves two code versions at once. That is a re-architecture, not a configuration change.
