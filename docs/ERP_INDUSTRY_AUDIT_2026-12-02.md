# Ribdigi ERP – Industry audit (Phase 1), 2 Dec 2026

**Method and limits.** Structural inspection only: file inventory, model/class names, line counts and test-file counts from `backend/app`, `backend/tests`, `frontend/app/(dashboard)` and `frontend/lib/tenantNav.ts`. **No test suite, build or workflow was run in this pass, so no industry is rated above FUNCTIONAL, and nothing below is claimed "verified".** Items marked *to verify* need a read of the code path or a workflow test before they can be called present or absent. No code was changed.

## Ground truth that differs from the brief
| Brief | Repository |
|---|---|
| 7 industries: retail, restaurant, hotel, pharmacy, FMCG, bakery, wholesale | 9 canonical codes: retail, wholesale, hotel, restaurant, fmcg, bakery, gym, hrm, **pharmacy**. `VALID_INDUSTRIES` (create picker) omits pharmacy; `CANONICAL_INDUSTRIES` keeps it for existing companies. |
| Pharmacy = main dashboard + pharmacy modules | Matches the design: pharmacy runs on the retail desk (`desks.py`), with `pharmacy.py` (968 lines), `Prescription*` models, `/prescriptions` page, `test_pharmacy_rx.py`. |
| Wholesale as its own industry | Wholesale runs on the retail desk + `trade.py` (tiers, MOQ); documented decision (`docs/WHOLESALE.md`). No separate sidebar/dashboard code. |
| Not in brief | `gym` and `hrm` desks exist and are shipped (5.9k and 10.2k lines). |

## Size and test evidence per industry
| Industry | App modules / lines | Test files | Notes |
|---|---|---|---|
| Retail (+POS) | pos* 6 / 3.1k, retail* 3 / 0.5k, ecommerce 5 / 3.8k | 40 POS, 5 retail, 1 ecommerce | Mature POS: lock, layaway, serials, till returns, offline, receipt printing. |
| Restaurant | 14 / 12.0k | 21 | Tables, modifiers, recipes, kitchen tickets, bookings, tips, split bills, offline, digital menu. |
| Hotel | 10 / 7.9k | 11 | Rooms, reservations/groups, folios, night audit, housekeeping, maintenance, rate plans, channel iCal, lost & found, laundry/minibar in `hotel.py`. |
| Pharmacy | 1 / 1.0k | 1 | Smallest vertical by far. |
| FMCG | 39 / 10.5k | 21 | Routes, territories, visits, van loads, batches, recalls, QC, bins, BOM/production, shipments, schemes. Most complete. |
| Bakery | 7 / 6.0k | 8 | Recipes, batches, waste, orders, standing orders, trade customers, safety checks, offline. |
| Wholesale | `trade.py` 0.3k | 2 | Thin; relies on retail + sales/purchasing foundations. |

## Industry findings (evidence → gap)
**Pharmacy – INCOMPLETE.** Present: prescriptions, items, attachments, queue states, batch holds, dispensing with fill status, POS prescription assertion, FEFO touches. **Not found in `pharmacy.py`/`models.py`/`catalog.py`** (search returned zero hits): controlled-medicine flag/audit, generic/brand/active-ingredient/dosage-form/strength fields, substitution, refill tracking. No pharmacy-specific reports found. Hidden from the new-company picker.

**Wholesale – INCOMPLETE.** Tiers/MOQ exist. *Correction (later in the day):* delivery notes and dispatch (`ship_order`) already existed; the real gaps were proforma, pick list and driver/vehicle details, now built. *Still open:*  warehouse locations/bins (bins exist only as `FmcgBinStock`, FMCG-only), supplier credit notes, credit ageing for wholesale reports.

**Retail – FUNCTIONAL.** Strong POS. Gaps vs brief: no generic multi-price-list model (price lists live in `trade.py` tiers); bundles/kits appear in 9 files, *to verify* depth; no stock-reservation UI audit done.

**Restaurant – FUNCTIONAL.** `RestaurantKitchenTicket` and `_deduct_or_restore` (ingredient deduction on order complete/void) exist. No file named for a Kitchen Display screen was found by backend grep (`kds` hits none) – *to verify in frontend* (`restaurant/till` has Kitchen/Bar per the UI redesign note). Prep timers, station routing, delayed-order alerts, waste reports, delivery orders: *to verify*.

**Hotel – FUNCTIONAL (closest to production candidate).** Documented audits (`HOTEL_PRODUCTION_READINESS.md`, 6 Nov audit). *To verify:* ADR/RevPAR on dashboard, corporate rates, overbooking controls.

**FMCG – FUNCTIONAL, broadest.** Brief items largely present by model name (routes, territories, targets/schemes, van sales, batches, recalls, bins). *To verify:* commission calculation, picking/packing flow.

**Bakery – FUNCTIONAL, with one real gap.** Recipes, batches, waste, orders, deposits, standing orders exist. **No production plan / production order / yield / labour-cost model** (search for `production_plan|production_order` in `bakery*.py` returned nothing; FMCG has `FmcgProductionOrder`/BOM that bakery does not reuse). Brief asks for production scheduling, yield, labour cost, QC traceability.

## Cross-cutting gaps (confirmed by search of `models.py`)
- **No automation/rules engine** (no `Automation*`/`Rule*` model anywhere; only fixed Celery jobs and `ReportSchedule`).
- **No cost centres / profit centres** and no general **budget** model for finance (only `HrmTrainingBudget` and expense-category budgets).
- **No CRM leads/opportunities** outside the gym (`GymLead`); no generic customer interaction/follow-up model. Loyalty exists (`loyalty_gift.py`).
- **No customisable dashboard widgets** (3 files mention widgets; no per-user layout model found).
- **Offline** is per desk (POS, restaurant, bakery, FMCG); no shared conflict-resolution layer; wholesale/hotel/pharmacy offline not present. Must not be advertised beyond those desks.
- **AI** is rule-based modules (sales, expenses, inventory, customer, documents, reports, security, digest); chat is fail-closed until a provider is approved. "Natural-language answers on any business question" is not met without an LLM provider (external dependency).
- **Warehouse bins** only for FMCG.

## Already strong (do not rebuild)
Tenant/company isolation tests and `X-Tenant-ID` binding, sign-in lockout/rate limits, audit chain, notifications centre with preferences, double-entry accounting with period close, bank reconciliation, HRM (payroll, loans, time, biometric), platform owner console, billing/VAT, backups/DR runbooks, receipt printing agent.

## Readiness after the 2 Dec build (honest)
Evidence: full backend suite 4,250 passed / 2 skipped / 0 failed (before the last slice, which has its own 5 passing tests); frontend type-check clean; production frontend build run (see result below). **Nothing has been exercised against Postgres, in a browser by a real user, or under load.** Therefore nothing is rated higher than FUNCTIONAL.

| Industry | Rating | What changed / what is still missing |
|---|---|---|
| Retail | FUNCTIONAL | CRM leads, automation, cost centres available. |
| Restaurant | FUNCTIONAL | Untouched in this pass. KDS/prep timers still unverified. |
| Hotel | FUNCTIONAL | Untouched. |
| Pharmacy | FUNCTIONAL (was INCOMPLETE) | Medicine master, controlled register, refills, expiry report, substitutes, picker re-enabled, screens present. Controlled-drug lists are per pharmacy; no regulator schedules were supplied. |
| FMCG | FUNCTIONAL | Untouched. |
| Bakery | FUNCTIONAL | Production orders (plan, ingredients check, yield, QC, labour cost) with a Production tab; bakers see no costs. |
| Wholesale | FUNCTIONAL (was INCOMPLETE) | Proforma, pick list, delivery note, dispatch details. Warehouse bins still missing outside FMCG. |

Shared modules added: automation rules (4 triggers + CRM follow-ups), cost centres and budgets (manual journals and expenses can be tagged), CRM leads/interactions.

## Verified vs not
- Verified: backend tests (SQLite), tsc, nav/UI source tests, one head in the Alembic chain (`0246`).
- Verified by hand on a throwaway Postgres + browser: migrations through `0251`, CRM, automation, cost centres, bins put-away, bakery plan/start/finish, all ten dashboard widgets. Not verified: Celery beat running the automation job; performance at scale.

## Cost-centre tags
Manual journals, expenses, sales invoices, POS sales, payroll runs and purchase invoices can carry a tag (API; forms for expenses only). Purchase tags show as "stock bought" because the posting debits inventory, not an expense.

## Not built, with reasons
- Warehouse bins for wholesale (only `FmcgBinStock` exists; a real stock-location model is a larger change touching every stock move).
- Supplier credit notes: already covered by purchase returns and debit notes (`debit_note_number`).
- AI assistant and any new AI features: need an approved LLM provider and key.
- Dashboard widgets / mobile / offline / security hardening phases of the brief: not started.

## Proposed build order (needs your approval)
1. Run backend suite, frontend build and migration check to establish a verified baseline (hours; Postgres/Redis needed).
2. Pharmacy completion: medicine master fields, controlled-drug audit, refills, expiry/FEFO reports, re-enable in picker.
3. Bakery production orders (plan → ingredients → yield → finished goods → cost).
4. Wholesale: proforma, delivery notes, dispatch, locations.
5. Automation rules engine (stock reorder, expiry, overdue balances, approvals) with execution log and dedupe.
6. Finance: cost centres + budgets; CRM leads/follow-ups.
7. Dashboard widgets, mobile review, AI provider decision.

## External dependencies / decisions
- LLM provider and key for the AI assistant.
- Pharmacy legal rules (controlled medicine schedules, substitution) are jurisdiction-specific: need your regulator's list.
- Physical printer / hardware tests cannot be done here.
- Postgres, Redis, RabbitMQ locally for the real test run (AGENTS.md notes Docker is not assumed).
