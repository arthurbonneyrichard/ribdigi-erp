# Competitor matrix: Retail, Restaurant, Hotel, FMCG, Bakery, Gym (3 Dec 2026)

Companion to `COMPETITOR_MATRIX_PHARMACY_WHOLESALE_2026-12-02.md`.

**How to read this.** Competitor claims come from vendor pages and review sites found by web search, so they are marketing claims, not tested. "Ribdigi status" is from file and route names plus the earlier structural audit (`ERP_INDUSTRY_AUDIT_2026-12-02.md`). No workflow was run for this document, so "present" means "the code exists", not "works for a customer". Some modules (bakery production, automation rules, cost centres, CRM) are uncommitted work from other sessions.

## Retail
Competitors: Lightspeed, Square, Loyverse, Shopify POS ([Lightspeed](https://www.lightspeedhq.com/products/retail/features/), [Loyverse](https://loyverse.com/llms.txt)).

| Feature | Competitors (claimed) | Ribdigi | Gap | Priority |
|---|---|---|---|---|
| Offline till | Lightspeed, Loyverse | Offline POS with queue and sync (`OFFLINE_POS.md`) | None known; needs a field test | done |
| Multi-store and transfers | Lightspeed, Loyverse | Stores, warehouses, transfers | None known | done |
| Loyalty | all four | `loyalty_gift.py`, retail offers, gift cards | Tiers and expiry not checked | MEDIUM |
| Forecasting / reorder | Lightspeed (own claim) | `ai_inventory.py` rule-based forecasts, reorder levels | Rule-based, not statistical; label as such | MEDIUM |
| Price lists | Lightspeed | Tiers, groups, seasons, retail opt-in (new) | Not a named-list object | LOW |
| Fast checkout, hold, returns, printer | all | Mature (lock, hold, layaway, serials, till returns, receipt printing) | Hardware test with the XP-80 still owed (project notes) | HIGH |

## Restaurant
Competitors: Toast, Lightspeed Restaurant, Square for Restaurants ([Toast](https://pos.toasttab.com/blog/best-restaurant-pos-software), [comparison](https://www.sourceforge.net/software/compare/Lightspeed-Restaurant-vs-Toast-POS)). Reviews put Lightspeed strongest on recipe costing; Square weakest.

| Feature | Competitors | Ribdigi | Gap | Priority |
|---|---|---|---|---|
| Kitchen display and station routing | Toast, Lightspeed, Square | Kitchen tickets, Kitchen/Bar till, per-station send (`restaurant_stations.ts`) | Kitchen screen already shows ticket age (warm at 10 min, late at 20); delayed-order alerts now possible through the automation trigger `delayed_kitchen_tickets` (tested, not browser-checked) | MEDIUM |
| Tables, reservations | Toast Tables | Tables, bookings, digital menu, QR table codes | Waitlist not found | MEDIUM |
| Recipe costing and ingredient deduction | Lightspeed | Recipes, `_deduct_or_restore`, restaurant cost and profit reports | Theoretical-vs-actual variance report not confirmed | MEDIUM |
| Split bills, tips | all | Split tender, split by dishes, tips share-out | None known | done |
| Offline | Toast | Restaurant offline queue | None known | done |
| Delivery orders | Toast, Square | Not confirmed | Verify | MEDIUM |

## Hotel
Competitors: Mews, Cloudbeds ([Mews vs Cloudbeds](https://www.mews.com/en/compare/mews-vs-cloudbeds)). Sources said little about night audit or RevPAR, so those rows are not benchmarked.

| Feature | Competitors | Ribdigi | Gap | Priority |
|---|---|---|---|---|
| Reservations, calendar, groups | both | Present (`hotel.py`, groups, rate plans) | None known | done |
| Housekeeping app | Mews | Housekeeping view, dirty-room rule | Dedicated mobile layout not checked | MEDIUM |
| Channel manager | Cloudbeds native, Mews via partner | iCal feeds only, 30-minute sync | No two-way booking-engine API; iCal can double-book briefly | HIGH |
| Folios, night audit, city ledger | both | Present, journals post as they happen | None known | done |
| Occupancy / RevPAR reporting | both | Occupancy code exists in `hotel.py` | Verify ADR and RevPAR on the dashboard | MEDIUM |
| Payments built in | Mews | Records payments; no gateway of its own | By design (see wording note) | n/a |

## FMCG
Competitors: Beatroute, StayinFront, Odoo distribution, Averro ([Beatroute](https://beatroute.io/platform/van-sales-automation-software/), [Odoo](https://apps.odoo.com/apps/modules/17.0/distribution_management)).

| Feature | Competitors | Ribdigi | Gap | Priority |
|---|---|---|---|---|
| Routes, territories, visits with GPS proof | all | Present, visits flagged far or weak GPS | None known | done |
| Van load, sell, return, day-end reconcile | all | Van loads, dispatch settle | None known | done |
| Trade promotions and schemes | Beatroute, StayinFront | Schemes exist (`fmcg_distributors.py` and related) | Photo and shelf compliance checks not built | MEDIUM |
| Rep targets and commission | several | Targets present; commission calculation unverified | Verify | MEDIUM |
| Offline field app | Averro | FMCG offline bar and queue | None known | done |
| Route optimisation | Averro, Beatroute | Not found | Needs a maps provider (external) | LOW |

## Bakery
Competitors: Wherefour, Cybake, Craftybase ([overview](https://www.restaurant365.com/blog/top-bakery-management-systems/)).

| Feature | Competitors | Ribdigi | Gap | Priority |
|---|---|---|---|---|
| Recipes, batches, waste | all | Present | None known | done |
| Production orders, yield, labour cost, quality | Wherefour, Cybake | `bakery_production.py` (uncommitted, tested) | Oven schedule (oven, start time, minutes; double-booking refused) and a printable batch sheet per bake are built, tested and browser-checked (migration 0252, unapplied). No oven temperature tracking or capacity per oven | done (basic) |
| Demand-based production plan | Restaurant365 claim | `GET /bakery/production/suggestions` and a "What to bake" panel: same-weekday average of recent sales less what is planned, in whole batches (tested; screen compiles, not browser-checked) | Rule of thumb only; no holidays or promotions | done (basic) |
| Lot traceability | Wherefour | Shelf life, allergens, safety checks | Full lot trace report not confirmed | MEDIUM |
| Standing and trade orders | several | Present | None known | done |

## Gym
Competitors: Glofox, Mindbody ([Glofox features](https://www.glofox.com/features/)). Trainer commission was not covered by the sources.

| Feature | Competitors | Ribdigi | Gap | Priority |
|---|---|---|---|---|
| Member app / portal, online booking | Glofox | `gym_portal.py` and API | Verify renewals and class booking in the portal | HIGH |
| Waitlists, class capacity | both | Waitlist code present | Verify | MEDIUM |
| Door access and check-in | Glofox (Kisi, Gantner) | `gym_door_api`, QR/door tab | Hardware vendors untested (external) | MEDIUM |
| Churn prediction | Glofox claim | `gym_insights.py` | Rule-based; label it so | MEDIUM |
| Trainer commission | not benchmarked | `gym_commissions.py` | Verify against real payout rules | MEDIUM |
| CRM and leads | Glofox | `GymLead`, `gym_crm_api` | None known | done |
| Equipment register and maintenance | not in the sources | `GymEquipment`, `GymMaintenance`, `gym_assets.py` + API exist | Correction: present in code. Downtime and inspection reports not confirmed | LOW |

## What this changes in the plan
Highest-value open items across these six: hotel two-way channel API (external), bakery batch sheets and oven schedule plus UI check, a browser check of every new screen. None is rated above FUNCTIONAL.
