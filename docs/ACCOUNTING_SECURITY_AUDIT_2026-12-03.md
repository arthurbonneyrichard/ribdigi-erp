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
| Offline for wholesale (quantity tiers) and pharmacy (prescription-only and expired-lot blocks): catalog and sync exist and are tested (`test_offline_catalog_scoped_by_industry`, `test_offline_catalog_carries_wholesale_tiers_only_for_wholesale`) | PASS |
| Offline for hotel | NOT IMPLEMENTED (deliberately: room availability needs the server) |

## Backup and recovery
Backup/restore/DR-drill suites: 38 passed (SQLite, logical backups). A new physical Postgres restore drill was NOT performed here; `docs/RESTORE_DRILL_2026-11-15.md` and `docs/DR_WAL_PITR_RUNBOOK.md` hold the earlier evidence.

## Regression
127 related test files plus the new files: 581 passed, 1 failed (the concurrency test on SQLite, now Postgres-gated). Full backend suite: see "Closing pass".

## Remaining risks and decisions for a human
1. **Unique index on `accounts(tenant_id, code)`:** migration `20261203_0249` creates it only when no duplicates exist, otherwise it skips and prints them (logic verified on SQLite for clean, duplicate and downgrade paths; NOT run on Postgres or production). After deploy, check the migration output; if skipped, resolve duplicates by hand (journal lines point at account ids) and create the index manually.
2. **Plain `stock-in`** (not opening stock, GRN or purchase bill) posts no journal; ledger inventory excludes it. Decision taken (not forced to a funding account): the API now returns `ledger_warning` on such a stock-in. A dashboard banner for unbacked stock is NOT built.
3. Account 6050 "Inventory Shrinkage & Write-offs": name confirmed by the product owner on 3 Dec; the company's accountant should still confirm it.
4. Customer and supplier payments are serialised per party with a row lock; concurrent payments and a duplicate POS sale are tested on Postgres (see "Closing pass").
5. UI: screens were checked against the existing workspace design on 4 Dec and the faults fixed in pull request #316 (see its `docs/UI_REDESIGN_AUDIT.md`; open when this was written). Not done: live provider tests (need credentials), sustained load test, drill on a real till. `/ai/chat` is untestable until an AI provider is configured.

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

## Postgres verification (throwaway Postgres 16, 3 Dec)
| Check | Result |
|---|---|
| Concurrent first-use chart seeding, concurrent invoice post, concurrent duplicate POS sale (5 parallel requests, same `client_request_id`): one journal only | PASS (3 tests) |
| Full Alembic chain from an empty database to head, including `20261203_0249` (unique index created) | PASS |
| `0249` on data with duplicate `(tenant_id, code)`: skips the index and prints the pairs | PASS |
| Full backend suite on SQLite | see "Closing pass" |
| Customer and supplier payments under concurrency on Postgres | PASS (see "Closing pass") |

## Later slices (3 Dec)
| Area | Result |
|---|---|
| UI | Skip-to-content link and `main` landmark (WCAG 2.4.1): carried by pull request #318, not by this change. Base already has focus-visible, reduced-motion, dark theme, 44px targets. No browser visual audit and no full redesign done. |
| Integrations | Tests pass: webhooks (create, retry, emits), API keys, bank connectors and feed, SMS, tenant SMS settings, billing gateways, ZKTeco biometric, FX, privacy/unsubscribe. No dedicated tests for Paystack MoMo prompts, WhatsApp, Flutterwave, iCal channel sync: NOT TESTED here. No live provider credentials were used, so every provider is tested against stubs only. |
| Customer portal | Shopper register/login/orders/tracking exist and their tests pass (`test_ecommerce_r1`, `test_gym_portal`). There is no portal for credit customers (invoices, statements, online payment): NOT IMPLEMENTED. |
| SaaS billing | Trial, mock checkout, signed webhooks, retries, grace and suspension tested and passing (`test_saas_billing_r1`, `test_billing_gateways`, `test_billing_trial_industry_vat`). Live Paystack: NOT TESTED (no credentials). |
| Load | `loadtest --smoke` and `--ci-capacity` only hit `/health` (p95 265 ms and 467 ms): thin. Added a Postgres test of 12 concurrent distinct POS sales against limited stock: none oversold, books reconcile (PASS). No sustained multi-user throughput test. |
| Browser offline drill | Automated run in Chrome: see "Closing pass". Runbook for the human run on a real till: `docs/OFFLINE_BROWSER_DRILL.md` |

## Credit-customer portal (3 Dec)
| Check | Result |
|---|---|
| Staff link shopper to customer (`POST|DELETE /ecommerce/shoppers/{id}/portal-access`, needs credit:read, own company, audited) | PASS |
| `GET /storefront/account/statement`: 401 signed out, 403 unlinked, 403 when only the email-matched `party_id` is set, linked customer's data only after staff link, 403 again after revoke | PASS (`test_customer_portal_p1.py`) |
| Other company cannot link a shopper | PASS |
| Migration `20261203_0253` (`portal_party_id`) on Postgres | PASS |
| Storefront account page shows the statement when linked | PASS (viewed in Chrome, desktop and 390 px) |
| Staff screen: Online store > Customer accounts tab and `GET /ecommerce/shoppers` | FIXED: **Give access** was pushed off the right edge of the table at 1400 px; now visible at 1400 and 1100 px (phones scroll the table) |
| Online payment of an invoice (`POST /storefront/account/invoices/{id}/pay`, full balance, own linked customer only; booked ONLY by the signed gateway webhook; wrong signature 401, short amount 400, replay idempotent, one payment row; other customer's invoice 404; migration `20261203_0254` on Postgres) | PASS (`test_customer_portal_p1.py`, 5 tests) |
| Portal checkout hands off to a real processor page | NOT DONE: like storefront orders today, `checkout_url` returns to the account page; a live Paystack/Flutterwave redirect needs credentials and was not tested |
| Invoice settled another way while a payment is pending | FIXED: portal payment `void`, `needs_refund`, one in-app "Refund needed" alert to admins and accountants. The refund itself is manual |

## Rebased onto main 3b9061f91c (4 Dec)
| Check | Result |
|---|---|
| Full backend suite (SQLite, 10 workers) | PASS: 4304 passed, 9 skipped |
| Postgres (throwaway): migrations `0253`/`0254` up, down to `0252`, up again | PASS |
| Postgres (throwaway): ledger reconciliation and portal test files | PASS: 22 passed |
| Frontend type check, `npm run test:offline` (64), production build | PASS |
| Browser checks below | Done on the earlier base (3 Dec), not repeated after the rebase |

## Closing pass (3 Dec, evening)
| Check | Result |
|---|---|
| Full backend suite on the tree including portal payments and the fixes below (SQLite, 10 workers) | PASS: 4292 passed, 8 skipped (Postgres-gated and other skips) |
| After the later screen-only edits: 46 test files that read those screens | PASS: 203 passed, 8 skipped |
| Frontend `npm run test:offline` and production build | PASS (64 tests) |
| Online invoice payments missing from company backups (`portal_invoice_payments`) | FIXED, backup coverage tests pass |
| Payment functions could use an invoice read before the row lock (seen in code: the portal webhook loaded it first) | FIXED: invoices re-read after the lock; two webhook deliveries for one payment now queue on the payment row |
| Postgres: 5 parallel customer payments and 5 parallel supplier payments on one 100 invoice/bill (40 each): exactly 2 accepted, books reconcile; 4 portal webhooks racing a desk payment settle the invoice once | PASS (7 Postgres concurrency tests) |

### Offline drill, automated (Chrome headless, throwaway SQLite stack, company admin, web server actually stopped)
| Runbook step | Result |
|---|---|
| 1 prepare online, 2 sell 2 cash offline | PASS |
| 3 reload offline, 4 sell 1 card, 5 new tab offline: saved sales listed | PASS |
| 6 reconnect: saved sales sent once; 7 stock 9 to 4, 3 sales, shift cash 40 / card 10, journals balanced | PASS |
| Device allocation (5 units): the till would not ring more than the 2 remaining; an earlier run refused a sale above its allocation | PASS (single device) |
| 15 close shift: counted 40 equals expected, variance 0 | PASS |
| 8 double Sync, 9 two devices at once, 10 expiry, 11 private window, 12 clear site data, 13 pharmacy, 14 wholesale, printer, real network, cashier account | NOT RUN in a browser |
| Till label "Manager: allow selling beyond this device's allocation" cut off on the right | FIXED |

### Local developer stack
The running Docker database was at `20261203_0252` while the mounted code expects `0254`; restart the backend container (its start script migrates) before using the online store there.
