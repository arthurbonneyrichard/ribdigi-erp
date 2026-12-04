# Accounting, isolation and offline audit – 3 Dec 2026

Status key: PASS tested and working · FIXED defect corrected and verified · WARNING risk or limit · NOT TESTED · NOT IMPLEMENTED.
Environment: SQLite (the standard suite) and a throwaway Postgres 16 container (concurrency). Nothing deployed.

## Accounting reconciliation (`backend/tests/test_ledger_reconciliation_a1.py`, `_a2.py`)
The checker reads the journal lines directly and asserts: every entry balanced and its header totals equal its lines; each account's stored balance equals opening + signed journal lines; ledger-wide debits equal credits; one posting per source document. A deliberate-corruption test proves the checker fails on a tampered balance or journal line.

| Workflow | Result |
|---|---|
| Sales invoice post, duplicate post refused (409) | PASS |
| Part payment; AR (1100) equals invoice balance due | PASS |
| Sales return posted, settled by adjustment | PASS |
| Expense | PASS |
| PO, GRN, supplier bill from GRN (no second inventory/AP posting), supplier part payment; AP equals supplier balances | PASS |
| Stock adjustment (damage/theft/expiry/lost/found), manual stock-out, stock-count variance | FIXED (see D1) |
| POS sale; duplicate `client_request_id` posts once | PASS |
| Payroll approve + pay staff/PAYE/SSNIT clears 2170/2180/2190 to zero; repeat payment refused | PASS |
| Closed period blocks a backdated entry; current entry still posts | PASS |
| Five concurrent invoice posts book once (Postgres) | FIXED (D2) |
| Five concurrent first-use requests seed the chart once (Postgres) | FIXED (D3) |

## Defects found and fixed
- **D1 – write-offs never reached the ledger.** `POST /inventory/adjust/{id}`, manual `POST /inventory/stock-out` (non sale/transfer) and stock-count completion changed stock with no journal. Now post at standard cost: loss Dr 6050 Inventory Shrinkage / Cr 1200; gain the reverse. New system account **6050** appears in every tenant's chart.
- **D2 – double booking under concurrency.** On Postgres, five simultaneous "post invoice" requests all returned 200. Added `SELECT … FOR UPDATE` re-reads to invoice post, sales-return post, purchase-return post, purchase-invoice approve, expense approve and stock-count complete.
- **D3 – duplicate chart of accounts.** Parallel first access created 5 copies of every account (no unique `(tenant_id, code)`). Seeding is serialised on the tenant row. No unique index added: existing production data may already hold duplicates (WARNING, see below).

## Isolation and sessions
| Check | Result |
|---|---|
| Existing GET sweep (collections and id probes) and empty-body write sweep | PASS |
| New: 18 valid-body write attacks by tenant Beta on Alpha's ids (patch product/customer/warehouse, create/post/cancel invoice, payments, stock adjust/in/out, expense approve/reject, PO create/issue/cancel, GRN, supplier payment, journal on foreign account); none succeed, Alpha unchanged (`test_foreign_id_writes_a3.py`) | PASS |
| Refresh-token reuse (quick double refresh refused; late reuse revokes all sessions) | PASS |
| Postgres row-level security | NOT TESTED / NOT IMPLEMENTED (isolation is application-level) |

## Offline POS
| Check | Result |
|---|---|
| Backend: grants, expiry, two-device oversell, conflicts, restore, isolation, replay (25 tests) | PASS |
| Frontend `npm run test:offline` (58 tests) | PASS |
| New: offline-synced sale, replayed identical request (one sale), same id with different contents (409), over-allocation held; books reconcile after each (`test_offline_pos_ledger_a4.py`) | PASS |
| Real browser disconnect/reload/reconnect drill, closed-browser upload, private-window recovery | NOT TESTED (docs/OFFLINE_POS.md records a 13 Oct manual drill only) |
| Offline for hotel, wholesale, pharmacy | NOT IMPLEMENTED |

## Backup and recovery
Backup/restore/DR-drill suites: 38 passed (SQLite, logical backups). A new physical Postgres restore drill was NOT performed here; `docs/RESTORE_DRILL_2026-11-15.md` and `docs/DR_WAL_PITR_RUNBOOK.md` hold the earlier evidence.

## Regression
127 related test files plus the new files: 581 passed, 1 failed (the concurrency test on SQLite, now Postgres-gated). Postgres run of the reconciliation files: 10 passed. Full suite (~1,100 files) NOT run.

## Remaining risks and decisions for a human
1. **Unique index on `accounts(tenant_id, code)`:** migration `20261203_0249` creates it only when no duplicates exist, otherwise it skips and prints them (logic verified on SQLite for clean, duplicate and downgrade paths; NOT run on Postgres or production). After deploy, check the migration output; if skipped, resolve duplicates by hand (journal lines point at account ids) and create the index manually.
2. **Plain `stock-in`** (not opening stock, GRN or purchase bill) posts no journal; ledger inventory excludes it. Decision taken (not forced to a funding account): the API now returns `ledger_warning` on such a stock-in. A dashboard banner for unbacked stock is NOT built.
3. Account 6050 "Inventory Shrinkage & Write-offs": name confirmed by the product owner on 3 Dec; the company's accountant should still confirm it.
4. Customer and supplier payments are now serialised per party with a row lock (existing payment tests pass; NOT tested concurrently on Postgres). POS sale is idempotent by `client_request_id`; a concurrent duplicate is NOT tested on Postgres.
5. Not started: UI/UX redesign, integration matrix, customer portal, SaaS billing journey, load tests. `/ai/chat` is untestable until an AI provider is configured.

## HRM permission matrix (`test_hrm_permission_matrix_a5.py`)
Roles cashier, hrm_employee, hrm_officer, hrm_payroll_officer, hrm_auditor, store_manager were probed across hire (with and without pay), pay approval and self-service. PASS: no defect found (officers correctly cannot set pay).

## AI permission isolation (`test_ai_permission_isolation_a6.py`)
| Check | Result |
|---|---|
| Expense/sales/customer/inventory AI analysis routes require the matching module read permission | FIXED |
| `/ai/reports/generate` and `/export` require reports:read | FIXED |
| `/ai/insights` hides signals the caller cannot read (deny by default; only neutral "info" shown) | FIXED |
| `/ai/documents/analyze` hides PO, supplier and customer matches and amount flags the caller cannot read | FIXED |
| Manager role still gets full results | PASS |
| `/ai/chat` | NOT TESTED (needs a provider) |
