# Subscription and pricing restructure: audit and proposal

**Date:** 5 December 2026
**Status:** All recommendations (D1 to D11) approved by the owner on 5 Dec 2026. Built and tested in the `subscription-packages-2026-12` working copy; not committed or deployed. Prices were then set by the owner on 6 Dec 2026 (section 1.2). The approved matrices are implemented in `backend/app/features.py`; company exceptions are a JSON column on `tenants` (`feature_overrides`) rather than a separate table. Hotel, bakery, FMCG, gym and HRM tiers remain deferred (D10).
**Names:** Customer-facing package names (6 Dec 2026): Bronze = Starter, Silver = Professional, Gold = Enterprise. The codes `starter`, `professional` and `enterprise` are unchanged in the API, database and code; only the displayed names changed (`entitlements.BUILTIN_NAMES`, `packages.PACKAGES`, `saas_billing.PACKAGE_DISPLAY`, `lib/format.ts packageLabel`). Older text below may still use the old names.
**Scope:** Starter, Professional and Enterprise for single-store businesses. Multi-store pricing is out of scope.

## 0. Decisions needed from you

| # | Question | Recommendation |
|---|---|---|
| D1 | Existing Professional and Enterprise companies may add up to 5 / 10 stores. Keep that for them? | **Yes.** Copy each company's current allowance onto the company before the catalogue changes to 1 store. Nothing changes for them until multi-store pricing is decided. |
| D2 | Existing companies have access to features that move up a package. Keep it for them? | **Choose.** (a) *Keep all current access*, per company and feature, while they stay on the same package. Safest, but almost every existing Starter company keeps about a dozen features, so the new tiers only bite on new sign-ups and package changes. (b) *Keep only what a company has actually used*, per the assessment. The tiers apply sooner, but unused access disappears and some uses may not be detected. I recommend (b), with notice to affected companies. Either way, access that exists only through the gaps in 1.4 is kept only where the company has data in it. |
| D3 | Approve the matrices in sections 3 and 4? In particular: online store, restaurant website and online ordering, digital menu and boards, AI, API keys and webhooks become **Enterprise only**. | Approve, or mark the rows to move. |
| D4 | Prices. Keep today's GHS prices? What are the USD prices? | Keep GHS for existing companies. USD must be set by you as separate prices; no automatic conversion. Review the Professional price, because this matrix moves value out of Professional. |
| D5 | Which features does the free trial get? Today: the Professional set. | **Enterprise set**, so a trial can try everything on sale. |
| D6 | You asked to "configure trial periods". Today the trial is fixed at 14 days by an earlier rule. Make it editable? | Keep 14 days as the maximum; allow 0 to 14 per price, as now. Say if you want longer. |
| D7 | After a downgrade, what happens to records made with a locked feature? | Read and export them; no new use. Obligations to the customer's own buyers are still honoured (redeem a sold gift card, finish an open layaway, fulfil a paid online order). Locked analytics and reports are blocked completely. |
| D8 | "Clear upgrade option": a request that reaches you, or self-service upgrade with payment? | Request first. Self-service needs proration rules you have not set. |
| D9 | How is a company's billing currency decided? | Store a billing currency (GHS or USD) on the billing account, default GHS, set by you at assignment. Price lookup matches package, industry, term and that currency, and never falls back to the other one; a missing price is an error. Assigned amounts use this currency, not the company's trading currency. |
| D10 | Hotel, bakery, FMCG, gym and HRM tiers: defer? Your brief asks for industry-specific features. | **Defer** their matrices to a second round after Retail and Restaurant (section 5). Pharmacy is covered now with Retail. |
| D11 | Backup restore: all packages, or Professional and up (sold today as Professional)? | **All packages.** A company should be able to recover its own data. Only scheduled backups are premium. |

## 1. Audit of the existing architecture

### 1.1 What exists

| Area | Where | How it works |
|---|---|---|
| Packages | `backend/app/packages.py` `PACKAGES` | Hardcoded dictionary: trial, starter, professional, enterprise. Each lists modules and `max_stores`. |
| Module gate | `backend/app/security.py` `require_permission` | Refuses a module not in the company's list: 403 `PACKAGE_FEATURE_DISABLED`. Platform roles bypass. |
| Feature locks | `backend/app/restaurant_plan.py` | A second system: path patterns that apply only when the package is literally `starter`, for retail/wholesale and restaurant. 403 `PACKAGE_UPGRADE_REQUIRED`. Reads are never blocked. |
| Industry filter | `packages.resolve_enabled_modules` | Package (or custom list) filtered by the industry allowlist. |
| Prices | `platform_billing_plans`, `saas_billing.py` | One row per price: package, industry (blank = all), month or year, amount, currency GHS or USD. Owner can create, edit, delete. |
| Company billing | `tenant_billing_accounts`, `_invoices`, `_attempts`, `_events` | Assigned plan, optional price override, consent, auto-renew, retries, grace, VAT, gateways. |
| Term | columns on `tenants` | Package, term in months or years, start, end. |
| Owner console | `/platform`, `/platform/billing`, `/platform/tenants`, `/platform/reports` | Assign package and term, module override, store override, companies by package, renewals, trials. |

The billing side (consent, VAT, invoices, renewals, webhooks) is sound for this purpose and should be kept. The restructure is about **entitlements**.

### 1.2 Current package definitions

| | Trial | Starter | Professional | Enterprise |
|---|---|---|---|---|
| Stores | 1 | 1 | 5 | 10 |
| Core: inventory, sales, POS, accounting, expenses, reports, customers, suppliers, users, printers, company | Yes | Yes | Yes | Yes |
| Industry desk and HR | Yes | Yes | Yes | Yes |
| Purchasing, credit, tax, stores, audit, backup, AI, online store | Yes | **No** | Yes | Yes |

Professional and Enterprise effectively grant the same modules today. They differ by store allowance and price.

Prices set by the owner on 6 Dec 2026 (GHS per month, yearly = 10 months). **Your live prices may differ.**

| Industry | Starter | Professional | Enterprise |
|---|---|---|---|
| Retail, wholesale | 149 | 189 | 229 |
| Restaurant | 179 | 199 | 239 |
| Hotel | 179 | 199 | 239 |
| FMCG | 199 | 239 | 279 |
| Bakery | 99 | 129 | 159 |
| Gym, HRM | 99 | 129 | 159 |
| Pharmacy (general prices) | 149 | 189 | 229 |

### 1.3 How store limits are enforced

`store_entitlements.py`: company override `max_stores_override`, else the package's `max_stores`; a company's own `store_limit` can only lower it. Checked on store create and reactivate with a lock. Downgrades never delete stores. Companies created as "single" carry override 1; created as "multi", override 5 or more. This mechanism is good and needs no redesign.

### 1.4 Enforcement gaps (confirmed by test)

A temporary test against a **retail Starter** company, calling the API directly:

| Call | Result |
|---|---|
| `GET /backup` | 200 (backup is sold as Professional) |
| `GET` and `POST /api-keys` | 200, key created |
| `GET` and `POST /webhooks` | 200, webhook created |
| `GET /automation/rules`, `GET /reports/schedules` | 200 |
| `GET /sales/coupons`, `GET /crm/leads` | 200 |
| AI insights, purchasing, stores, tax | 403, correctly refused |

Causes and other gaps:

- Routes guarded by role only (`require_roles`) never reach the package check.
- Premium features filed under a basic module (coupons and CRM under `sales`) cannot be separated by a module list.
- The restaurant digital menu and board have no package check.
- Scheduled jobs (report emails, automation) do not check the package.
- The frontend has no upgrade prompt. A package refusal shows only as a line of error text, with no upgrade action.
- A customer cannot upgrade or request an upgrade from inside the product; only the assigned plan is shown.

### 1.5 Hardcoded restrictions to replace

`PACKAGES`, `_STARTER`, `_PROFESSIONAL`; `LOCKED_ON_STARTER*` and the literal `"starter"` checks; `upgrade_to: "professional"`; `require_serials_allowed`; `site_allowed`; the package code literals in request schemas and `VALID_PACKAGE_CODES`; package options typed into the platform screens.

### 1.6 Billing problems that affect GHS and USD

- `pick_industry_plan` chooses among matching prices by code and **ignores currency**. Adding USD prices beside GHS ones could bill the wrong currency.
- An owner-assigned amount is stored with the company's trading currency, which need not be GHS or USD.
- Changing package clears a company's custom module list.

### 1.7 Dependencies between modules

| Feature | Needs |
|---|---|
| Sales, POS | Inventory; ledger posting (runs for every package even where accounting screens are limited) |
| Purchasing | Inventory, suppliers, ledger |
| Credit | Sales and purchasing |
| Online store | Inventory, sales |
| Restaurant desk | Products and recipes (inventory), till, ledger |
| Tax returns | Sales and purchase records |
| Payroll and tips | HR, ledger |

Rule: a lock removes a customer-facing capability, never the bookkeeping behind a sale.

### 1.8 Database layout

Desks can each have their own database (`DESK_DATABASE_URLS`, empty by default). From reading the code (not tested), when it is set, a company's requests run on its desk's database, billing tables included, and each database seeds its own price list if empty. A price you edit on one database would then not reach companies on another.

**Please confirm whether production sets this variable.** If it does, the package catalogue and prices must be read from the main database, and existing desk price rows must be compared and reconciled first. If it does not, one database holds everything, and the new code will still read the catalogue from the main database.

## 2. Features available in every package

Products and services; stock in, out, adjustment, counts, movements, low stock, expiry and batches; selling at the till and by invoice, returns, shifts, offline selling; receipts and receipt printing; recording any payment method; customers and suppliers; basic purchasing (orders, receiving, supplier bills, supplier payments, returns); expenses; ledger, profit and loss, trial balance; VAT and tax; basic reports with CSV export; user accounts with built-in roles; security and 2FA; notifications; company settings and the single store's settings; support, billing, privacy; export of the company's own data, manual backup and restore (D11).

Changes from today that **add** to Starter: purchasing, tax, store settings, manual backup and restore, and held sales.

## 3. Retail matrix (also wholesale and pharmacy)

S = Starter, P = Professional, E = Enterprise. "Today" is the lowest package that includes it now. "All (gap)" means reachable by anyone only because it is not enforced.

| Feature | S | P | E | Today |
|---|:-:|:-:|:-:|---|
| Everything in section 2 | ✓ | ✓ | ✓ | mixed |
| Scan and enter barcodes | ✓ | ✓ | ✓ | S |
| Generate and print barcode labels; weighing-scale barcodes | | ✓ | ✓ | S |
| Serial-number tracking | | ✓ | ✓ | P |
| Extra warehouses and stock transfers | | ✓ | ✓ | S |
| Quantity and group price tiers (always on for wholesale) | | ✓ | ✓ | S |
| Warehouse bins | | | ✓ | S |
| Purchase requests, approval chains, reorder suggestions | | ✓ | ✓ | P |
| Customer credit, ageing, statements | | ✓ | ✓ | P |
| Coupons, offers, promotions | | ✓ | ✓ | All |
| Loyalty points and gift cards | | ✓ | ✓ | P |
| Layaway; Mobile Money prompts | | ✓ | ✓ | P |
| CRM leads and follow-ups | | ✓ | ✓ | S |
| Detailed reports (staff, customer, department, balance sheet, cash flow), Excel and PDF export | | ✓ | ✓ | S |
| Scheduled report emails; scheduled backups | | ✓ | ✓ | All (gap) |
| Bank reconciliation and feeds, cheques, budgets | | ✓ | ✓ | S |
| Cost centres | | | ✓ | S |
| Custom roles and record scopes | | ✓ | ✓ | S |
| Audit trail screen | | ✓ | ✓ | P |
| HR: staff files, attendance, leave | ✓ | ✓ | ✓ | S |
| HR: payroll and loans | | ✓ | ✓ | S |
| HR: advanced (performance, lifecycle, biometric and card devices) | | | ✓ | S |
| Automation rules | | | ✓ | All (gap) |
| AI insights, predictions, report generator, security monitor | | | ✓ | P |
| API keys and webhooks | | | ✓ | All (gap) |
| Online store: design, domains, gateway, shoppers, orders, connectors | | | ✓ | P |

Wholesale has no online store today because the desk does not offer it. That stays.

## 4. Restaurant matrix

| Feature | S | P | E | Today |
|---|:-:|:-:|:-:|---|
| Everything in section 2 | ✓ | ✓ | ✓ | mixed |
| Menu, categories, modifiers, combos, sold-out | ✓ | ✓ | ✓ | S |
| Tables, floor, staff-taken bookings | ✓ | ✓ | ✓ | S |
| Orders, split bills, till, shifts, offline | ✓ | ✓ | ✓ | S |
| Kitchen and bar board, tickets, printing, sound alert | ✓ | ✓ | ✓ | S |
| Recipes and waste | ✓ | ✓ | ✓ | S |
| Basic restaurant reports | ✓ | ✓ | ✓ | S |
| Happy hours, gift cards, loyalty, tips share-out | | ✓ | ✓ | P |
| Delivery zones, riders, Mobile Money prompts | | ✓ | ✓ | P |
| Order and booking alerts (email, WhatsApp) | | ✓ | ✓ | P |
| Coupons and promotions | | ✓ | ✓ | All |
| Detailed reports and exports; scheduled report emails | | ✓ | ✓ | S / gap |
| Credit accounts; bank reconciliation; budgets; custom roles; audit screen; purchase approvals | | ✓ | ✓ | as retail |
| HR | as retail | | | S |
| Website, online ordering, online booking, QR table ordering | | | ✓ | P |
| Digital menu and display boards | | | ✓ | All |
| AI; API keys and webhooks; automation; cost centres; bins | | | ✓ | as retail |

Your brief also names "advanced table management", "advanced menu management" and "advanced order management". The product has no separate advanced tier of these, so they stay complete in Starter instead of being cut apart.

**Enterprise** = every registered feature for the industry. The only exclusions are technical: a restaurant uses its own website and ordering rather than the retail online store, and hotel, gym and other desk features belong to their own industries.

### Where this departs from your brief

| Brief | This proposal | Why |
|---|---|---|
| Advanced stock adjustment and monitoring in Professional | Adjustment, counts, movements, low stock and expiry in every package | A shop cannot keep stock right without them |
| Kitchen printing management in Professional | All kitchen printing in every package | No separate advanced tier exists, and kitchens need it |
| Advanced table, menu and order management in Professional | Complete in Starter | No separate advanced tier exists |
| Discount management in Professional | Till and invoice discounts in every package; coupons and promotions from Professional | Discounts are daily selling |
| Basic purchase management, basic financial summaries in Starter | Also supplier payments, returns, ledger, trial balance and tax in Starter | Needed for correct books and VAT |
| Additional integrations in Professional | Mobile Money prompts, alerts and bank feeds in Professional; API keys and webhooks in Enterprise | Keeps developer access premium |

## 5. Other industries (hotel, bakery, FMCG, gym, HRM)

First release (D10): no new tiers. Their current access moves into the new system unchanged.

- Features that have a package module today (backup, audit, AI, online store and so on) are enforced as that module is defined, including on role-only routes. So a Starter company loses direct API access to the audit screen, subject to D2; backup follows D11.
- Features with no module today (API keys, webhooks, automation, report emails, coupons, CRM) stay available on every package for these desks until their matrices are agreed.

A tiered matrix for each can follow without code restructuring.

## 6. Proposed entitlement architecture

One system replaces both existing ones.

**In code: the feature registry** (routes are code, so their mapping is too). Per feature: key, label, industries, routes and public surfaces, scheduled jobs, menu links, behaviour when locked (block all, or read-only), and the default package.

**In the database (main database):**

| Table | Purpose |
|---|---|
| `subscription_packages` | Code, name, description, rank, active, default store allowance. Owner can add packages; the three built-ins cannot be deleted. |
| `package_features` | Package × industry (blank = all) × feature, on or off. This is what the owner edits. |

**Per company (company's database):**

| Table | Purpose |
|---|---|
| `tenant_feature_overrides` | Company, feature, grant or deny, source (grandfathered or owner), expiry, note, who. |

Existing price, billing and term tables stay. The billing account gains a billing currency and price selection follows D9.

The sign-in check runs on every request, so the catalogue is cached in each process with a short expiry and cleared on change, as the platform email style already is (60 seconds). Other API and worker processes pick a change up when their copy expires.

**Resolution:** package grants for the industry, plus company grants, minus company denials, limited to features the industry supports. `enabled_modules` remains as the owner's whole-module override.

**Enforcement:**

1. One check run for every signed-in request, mapped by route, so role-only routes cannot skip it.
2. Explicit checks on public pages (online store, restaurant website, menu and board).
3. Checks in scheduled jobs and where a feature arrives as a field in a basic request (coupon at checkout, serials).
4. One refusal shape: 403 `PACKAGE_UPGRADE_REQUIRED` with `feature`, `feature_label`, `upgrade_to` (lowest package that has it).
5. `/me` returns the locked list. Menus show a lock, dashboard widgets are not loaded, and a single upgrade dialog names the feature and package and offers the upgrade action (D8). It must work on desktop, tablet and phone.

**Owner console:** packages and a feature grid per industry; prices in GHS and USD; trial days within D6; company list by package with status and renewal date; upgrade or downgrade with a preview of what the company gains and loses.

**Safe catalogue changes:** adding a feature to a package applies at once. Removing one asks whether current holders keep it (writes grandfather overrides) or lose it at renewal. Every change is audited. No change deletes data.

## 7. Existing customer migration

Production data has not been read. The counts that decide the impact come from `docs/sql/subscription_migration_assessment.sql` (SELECT only). Please run it on production, and on each desk database if used, or authorise how it should be run.

Steps, in this order:

1. Back up the database.
2. Run the assessment and review multi-store companies, feature usage, custom module lists and billing amounts.
3. Store allowance (D1): where a company has no override, write its current package allowance.
4. Grandfather overrides according to your D2 choice: all current access, or recorded use only.
5. Only then switch the catalogue to the new matrix and a 1-store default.
6. Run the assessment again and compare. No company should have lost a store or a feature in use.

Unchanged: package codes, agreed and consented amounts, renewal dates, invoices, gateway references. New prices apply only to new assignments unless you change a company's price, and the existing re-consent rule still applies.

Rollback: the new tables are additive; the old definitions stay in the code until the migrated state is verified.

## 8. Delivery plan after approval

| Phase | Content |
|---|---|
| 1 | Registry and single resolver reproducing today's rules; close the gaps with D2 protection |
| 2 | Catalogue tables, migration, owner console |
| 3 | New matrices, store allowance and grandfather migration |
| 4 | Upgrade prompts and responsive checks |
| 5 | Currency-aware pricing, USD prices |

**Testing:**

- A coverage test that fails when any company route is neither mapped to a feature nor declared available to all. This is what shows the API cannot be bypassed.
- Generated tests: every feature × package × industry, allowed or refused as the matrix says, including public pages and jobs.
- Migration tests on seeded multi-store, custom-module and consented-billing companies.
- Existing package, store-limit, restaurant-lock and billing tests kept; lock tests updated only where D3 changes the rule.
- Upgrade, downgrade, renewal and gateway webhook tests.
- Browser checks at desktop, tablet and phone widths.

**Branch note:** build from current `origin/main` in a separate worktree. The present working folder is behind `main` and holds another session's unfinished customer-portal work, including two migrations.
