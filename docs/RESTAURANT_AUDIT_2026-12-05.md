# Restaurant ERP: tutorial, audit and readiness record

**Date:** 5 December 2026. **Filmed on:** the live-site code, `production` at `5d23b16771`. **Fixes:** branch `restaurant-market-ready` (from `main` at `cb19a4ed5e`), not pushed, not deployed.

**Verdict: not yet ready to be called market-ready.** The restaurant flows tested here work, but the open items at the end are not closed.

Related documents: `docs/INDUSTRY_ARCHITECTURE_AND_RELEASES.md` (boundaries, per-industry tests, release and rollback).

## Tutorial

45 guides, about 33 minutes, `ERP VIDEO\Tutorials\Restaurant 2026-12`. The 39 earlier guides were filmed again with narration cut by about half (their running time fell from about 33 to 28 minutes, because the on-screen actions set much of the length). New: R40 split a bill and pay two ways, R41 extras, R42 happy hours and set meals, R43 tips, R44 market shopping list, R45 discounts and comps. The videos show a demo company.

| Requested area | Guides | Note |
| --- | --- | --- |
| Dashboard, sign-in | R01 | |
| Company, staff and roles, passcodes | R02, R03, R37 | |
| Tables, dine-in, takeaway, delivery | R04, R10, R11 | |
| Menu, sections, extras (modifiers) | R05, R16, R36, R41 | |
| Orders, kitchen screen, tickets, status | R12, R14, R39 | |
| Split bills, split payment | R13, R40 | cash and card shown |
| Customers, online orders, bookings | R20 to R23 | |
| Discounts and promotions | R42, R45 | |
| Payments recorded | R13, R40 | see "Not shown" |
| Till shifts, refunds, day end, bills | R09, R15, R17 to R19 | |
| Receipts and printers | R34, R39 | printer setup; no paper output shown |
| Stock, recipes, counts, waste | R06, R07, R26, R27 | |
| Purchasing and suppliers | R08, R24, R25, R29, R44 | |
| Expenses, money, profit, tax, reports | R28, R30 to R33, R38 | |
| Tips, help, digital menu | R35, R36, R43 | |

**Not shown:** the Mobile Money phone prompt (needs the company's own Paystack account); wallet, gift cards and loyalty points; bank transfer and credit (the restaurant bill has no button for either); offline selling (tested, not filmed); QR ordering from the table; delivery zones; moving and merging tables; a printed paper receipt or ticket. In R13 and R40 no printer is linked, so the till's "Printer unavailable" notice appears and is closed on screen.

## Found and fixed (on the branch)

| Fault | Effect | Test |
| --- | --- | --- |
| VAT claimed from supplier orders included orders only *sent*, and left out *part-delivered* ones (used when no supplier bills are recorded; all industries) | wrong input VAT on the return | `tests/test_tax_input_from_orders.py` |
| Split-the-bill tick boxes sat detached above their dishes | easy to tick the wrong dish | before/after in browser, phone and laptop |
| End-of-day Print button cut off on a narrow phone | could not print from a phone | checked on phone width |
| Expenses tab row cut off on a phone | tab unreachable | checked on phone width |
| Manager opening Staff by address saw a bare error | confusing | checked in browser |
| Help page said a bill is paid one way (the till splits bills and payments); the order editor pointed to a till credit option that does not exist | staff told the wrong thing | help checked in browser |
| A happy-hour price appeared only after sending, with nothing on the unsent ticket | cashier could quote the menu price | `tests/test_restaurant_till_happy_note.py`, checked in browser |
| `opentelemetry-api` 1.46.0 broke every request under the pinned FastAPI | a rebuild could take the API down | pinned to 1.45.3 |
| No guard against one industry breaking another | | isolation tests, menu snapshot, per-industry CI, release gate, safe rollback |

The videos were filmed on the live code, so they do not show these fixes. R40 shows the old tick-box layout.

## Test results

Backend suite on the final code (commit `6b2bb3d3a8`): **4,318 passed, 0 failed, 5 skipped** (1,112 test files, 55 minutes). An earlier run found 2 failures caused by the first version of the VAT fix (a rounding-style source check); the code was changed, the tests were not.

| Industry (its own test files, from `ops/industry/industries.json`) | Files | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- |
| Retail | 49 | 213 | 0 | 0 |
| Wholesale | 4 | 13 | 0 | 0 |
| Pharmacy | 2 | 8 | 0 | 0 |
| Restaurant | 22 | 222 | 0 | 0 |
| Hotel | 11 | 187 | 0 | 0 |
| Bakery | 9 | 76 | 0 | 0 |
| FMCG | 24 | 256 | 0 | 0 |
| Gym | 15 | 78 | 0 | 0 |
| HRM | 31 | 120 | 0 | 0 |
| Shared set run with every industry (isolation, ledger, backup) | 7 | 64 | 0 | 3 |

The remaining files are general tests of the shared back office; they ran in the same full run.

| Other check | Result |
| --- | --- |
| Web tests and type check, final code | 67 of 67 passed, type check clean |
| Web production build, final web code | built; happy-hour note and help text checked in the browser, no page errors |
| Browser walk, live code | 37 screens at desktop, laptop, tablet and phone widths: 148 loads, no console errors or failed API calls for the owner |
| Staff roles, live code | waiter, cashier and kitchen saw only their pages; manager pages worked |
| Print drill, live code, real till agent, stand-in network printers | 7 of 7: kitchen and bar tickets split correctly; receipt with change; no second copy on repeat; reprint marked; printer off fails the job and keeps the payment; retry prints once |
| Offline drill, live code, Chrome | takeaway cash sale queued with the network cut; till reopened offline; booked exactly once with a journal on reconnect; no page errors |
| CI on GitHub, pull request #326 at `e8d49266de` | push run all passed; the pull request run failed one sign-in test on first attempt and passed when rerun |

## Two unreliable tests (changed with the owner's approval)

* `test_simultaneous_wrong_tries_lock_once` failed at random on GitHub and 1 in 20 times locally. The SQLite test database is one connection shared by every session, so simultaneous requests broke each other's transactions. On Postgres it passed 40 of 40.
* `test_c1_capacity_evidence_artifact` failed once on GitHub (dashboard 95th percentile 21.7 s). That stall was not reproduced or explained; the same shared connection produced dozens of swallowed sign-in errors per run, and none on Postgres. Run alone, it also always failed because a new process builds its route handlers on the first request (8 to 19 s here).
* Both now run in a CI `postgres` job that the release gate requires, and are skipped in the SQLite jobs. The load test makes one untimed request first. No limit or assertion was changed. Locally: the three files in that job 40 passed, 1 skipped (needs Redis); the load test 10 of 10; the lockout test still fails if the already-locked guard is removed.

## Seen, not changed

* Faults already fixed in open PR #318 (till "Open bills" cut off and a blank search button on phones) are still on the live site.
* Branches page offers "Create store" to a manager who may only read. Left because the page is shared by every industry; the server refuses the action.
* On a till with no receipt printer, every payment shows a "Printer unavailable" card over the change amount. Turning off automatic printing for that till (Printers) stops it. Left because the card is shared by every desk's till.
* The unsent ticket's total still shows menu prices during a happy hour; it now carries a note. A happy hour that starts or ends while the till is idle updates at the next refresh.
* Extras, set meals, happy hours and discounts sit in the "full order editor", reached through an order's "More details". The discount controls are crowded.
* VAT from supplier orders is dated by the order, not the delivery; and if any supplier bill exists in the period, orders and market runs without a bill are not counted. An accountant should confirm the rule.

## Isolation and deployment

Industries are **not** separately deployable: one backend, one web app, one Compose file. What the branch adds is detection and control inside that single deployment. See `INDUSTRY_ARCHITECTURE_AND_RELEASES.md` for shared-component risks. Branch protection requiring the release gate is not switched on.

## After release

The VAT correction applies to every industry and to past periods: re-running an old period that relied on supplier orders can give a different input VAT. Tell anyone who has already filed from it. The figure shown in R33 is unaffected (every order counted there had been delivered).

The November tutorial folder (`Tutorials\Restaurant`) is outdated but has been kept; replace any published copies.

## Open before "market-ready"

1. Review and merge pull request #326; let the new `postgres` job pass on GitHub; release with owner approval.
2. External penetration test.
3. Production backup restore drill.
4. Real printer test on site (80 mm and 58 mm, cutter, paper out, Retry).
5. Load test against a running staging server (only the in-process capacity test in the suite ran).
6. Real phone and tablet check by a person (only emulated widths were used).
7. Merge or decide on PR #318 and the other open pull requests.
8. Accountant's confirmation of the VAT rule above.

## Rollback

No migration is added by this branch. `python ops/release/release.py rollback --to <previous>` (see the architecture document). Dry runs only so far.
