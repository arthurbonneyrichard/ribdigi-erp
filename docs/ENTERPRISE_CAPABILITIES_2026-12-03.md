# Enterprise capabilities: status, 3 December 2026

Branch `enterprise-integrity-controls`, from `main` at `9020659840`, pull request #315. Nothing here is on `main` or
`production`. The approval queue was added on 4 December.

**How to read this.** "Built now" was written and tested on this branch. "Existing" was found by reading the code
(file, model and route names, and searches); it was not re-tested for this report. "Not built" means exactly that.
A capability is only partly done unless it says otherwise.

## Summary

| # | Capability | Status |
|---|---|---|
| 1 | Data integrity and continuity | Largely built now, with limits below |
| 2 | Fraud detection and internal controls | First version built now, with an approval queue |
| 3 | Workflow automation engine | Partial; approval queue built now, no general engine |
| 4 | Inventory and supply chain | Partial (existing); no change |
| 5 | Report builder | Not built |
| 6 | Multi-branch management | Partial (existing); no consolidation |
| 7 | Document and records management | Not built as a module (attachments exist) |
| 8 | CRM and loyalty | Partial (existing); no change |
| 9 | Communication centre | Partial (existing); no unified centre |
| 10 | Observability and operations | Largely existing; job and connection checks built now |
| 11 | Data migration and onboarding | Partial; customer and supplier import built now |
| 12 | Configuration and extensibility | Partial (existing); custom fields only in HR |

## 1. Data integrity and business continuity

**Built now**
- Retry protection (`app/idempotency.py`, table `idempotency_records`, migration `20261203_0260`) on 33 payment,
  document and stock routes. The key commits in the same transaction as the work. The web app sends it
  (`frontend/lib/retryKey.ts`) and reuses it for 15 minutes when no clear answer arrived.
- Books health check (`app/integrity.py`, `GET /integrity/check`): unbalanced entries, account balance drift,
  documents booked twice, documents with no entry, entries whose document is gone, stock below zero, saves that
  did not confirm, audit chain verification. Read-only. Nightly job `run_integrity_checks` tells administrators and
  accountants about errors, once per distinct set per week.
- Trace from a document to its ledger entries, stock movements and history (`GET /integrity/trace`), shown on
  Accounting, Books health.

**Existing:** hash-chained audit log that refuses edits, period close, per-tenant backups with verify and restore,
offline sale idempotency (`client_request_id`, `offline_ref`), webhook retries, isolated per-company job failures.

**Limits**
- The retry key is optional. API clients that do not send it are not protected.
- A retry protects the same request for the same person. It cannot tell that two separately entered, identical
  payments are one.
- If something saved and then failed, the key is marked unconfirmed and a person must check. Nothing recovers
  automatically.
- "Documents with no entry" covers shared sales, purchasing, expense and POS documents. Restaurant, bakery, hotel,
  gym, FMCG and HRM documents are covered only by the ledger checks.
- GRNs, cash transfers, opening stock and cheque events are not checked for a missing entry.
- A route that rolls back and retries inside itself records its key after the work, without the race protection.
- No new disaster-recovery drill was run.

## 2. Fraud detection and internal controls

**Built now** (`app/controls.py`, migration `20261203_0261`, Audit page, Activity review)
- Review items from: large returns, many till returns by one person in a day, high POS and invoice discounts, stock
  written off, till count differences, large selling price changes, access and role changes, new administrators,
  unposted ledger entries, changes to these settings.
- Review states with a required note; steps are only ever added. Nobody decides an item about themselves, except a
  sole reviewer, and that is marked in the log. Accountants do not see items about themselves.
- Optional approval limits: stock write-off (cost value), manual journal total, till refund. All start at 0 (off).
  Above a limit only an administrator or a listed approver role can enter the action.
- Wording is "needs review". Nothing is blocked or reported automatically on the strength of an item.

- Approval queue (`app/approvals.py`, migration `20261203_0263`): someone over a limit can send the write-off, manual
  journal or till refund for approval, with a reason. An administrator, or an approver role that also has write
  permission for that work, never the author (nor the account signed in on the till the author used), approves or
  rejects with a note. Write-offs and journals are entered
  at approval, in the author's name, with the author's account and permission checked again and today's stock and
  period rules applied; if that fails, the request stays waiting. A till refund is only authorised: the cashier gives
  it from their own open shift within 72 hours, once, for no more than the approved amount. Waiting requests expire
  after 14 days. Screens: the refused form, Alerts (all kinds), Inventory, Accounting (ledger tab), till Return.

**Existing:** expense and purchase request approval levels with self-approval blocked, sign-in security alerts.

**Limits and not built**
- The queue covers only these three actions, and only where a limit is set. Stock counts, desk-only refunds and voids,
  cash transfers and price changes do not go through it. One approval is enough; there are no levels.
- Approvers are told through Alerts (and email, as their settings say). Nothing escalates a request that waits.
- Desk-only activity (restaurant voids and refunds, bakery, hotel, gym, FMCG) is not scanned.
- Review points are plain amounts in the company's currency; the defaults need tuning per business.
- Each scan looks back 30 days.

## 3. Workflow automation

**Existing:** `app/automation.py` (admin-configured conditions: low stock, expiring batches, overdue receivables,
pending expense approvals, delayed kitchen tickets, CRM follow-ups; notify roles, cooldown, run history, auto-off
after failures); expense and purchase approval matrices; HR approval cover and escalation; recurring expenses;
scheduled reports.

**Not built:** no-code multi-step workflows, event-triggered actions, workflow deadlines across modules, actions
other than notifying. This pass did not replace the working approval matrices.

## 4. Inventory and supply chain

**Existing:** reorder levels and low-stock suggestions to draft purchase requests; batches, lots, expiry; serial
numbers (`ProductSerial`); sales order reservations; stock transfers; warehouse bins; AI demand and low-stock
predictions; FMCG forecasting and landed cost.

**Not built:** supplier performance scoring, supplier lead-time records for retail and wholesale, landed cost outside
FMCG, warehouse optimisation.

## 5. Reporting and analytics

**Existing:** fixed reports with CSV, Excel and PDF export, email schedules, saved table filters, AI report prompts
and templates, drill links from journals to sources.

**Not built:** a report builder (choose source, columns, grouping, totals; save and share).

## 6. Multi-branch management

**Existing:** branches, stores, departments, per-user store access and record scope, transfers, central catalogue,
branch and store filters on reports, cost centres with budgets. Menus follow the company's enabled modules.

**Not built:** consolidated multi-company statements, intercompany accounting (a company is a tenant; there is no
group above it), branch price lists, central purchasing on behalf of branches.

## 7. Documents and records

**Existing:** attachments on expenses, journals and purchase invoices; HR documents with typed-name acceptance and
confidential flag; gym files; versioned platform legal pages.

**Not built:** a document library with categories, versions, expiry reminders, search and retention rules.

## 8. CRM and loyalty

**Existing:** leads and interactions (`crm.py`), customer groups and discounts, loyalty points and gift cards booked
as liabilities, gym campaigns and feedback, restaurant feedback, FMCG complaints.

**Not built:** general customer segments, complaints and feedback outside those desks, retail campaigns, per-customer
channel preferences.

## 9. Communication

**Existing:** in-app notifications with per-user preferences, branded email, SMS through Twilio, WhatsApp order and
booking alerts through the company's Twilio account (`online_alerts.py`), platform bulk email with history and retry
of failures.

**Not built:** one place with every message, templates, scheduling, delivery status and retries across channels.

## 10. Observability and operations

**Existing:** `/platform/monitor` (processor, memory, disk, databases, Redis, workers, scheduler, response time,
server errors, backups, website, certificate; alerts to platform staff), metrics, request logs, the Jobs console.

**Built now** (`app/ops_status.py`; Server health, Health tab)
- Every job run records when it ran, when it last failed, how many runs in a row failed and for how many companies.
  Three failed runs in a row raise a server alert.
- Counts of webhook deliveries not getting through (24 hours), and of bank feeds, online shop connectors and booking
  calendars whose last sync failed, across the main and desk databases. These show as a warning, not an alert.
- Counts only: no company names, addresses, tokens, payloads or error text.

**Limits and not built**
- Job results are kept in Redis (in memory without it, which the worker and API do not share). They start empty
  after Redis is cleared, and keep the latest state, not a history of every run.
- A job that stops running altogether is caught only by the existing scheduler check.
- A job counts as failed when it crashes, as a whole or for a company. A company's failed backup is reported by the
  existing Backups check instead. All 26 jobs ran once on a fresh company with default settings; none counted as
  failed.
- Payment gateways, email and SMS sending are not checked, and RabbitMQ has no check of its own.

## 11. Data migration and onboarding

**Built now** (`app/party_import.py`, migration `20261203_0262`; Sales, Customers and Purchasing, Suppliers)
- Customer and supplier import from CSV or Excel, with templates. Common column headings are recognised and each
  field can be pointed at another column.
- Check first: errors and possible duplicates are listed by row number and can be downloaded. Rows follow the same
  rules as adding one record. Any error stops the whole import.
- Possible duplicates (same name, email or phone) are skipped unless asked for. A code already in use is an error.
  The same file cannot be imported twice while its first import stands.
- History of imports, and undo with a reason. Undo is refused, and deletes nothing, once any of the records has a
  balance, loyalty points or appears on another record. Needs `sales:write` or `purchasing:write`.

**Existing:** product and user CSV import with templates and validation, bank statement import, opening stock,
opening account balances, onboarding checklist.

**Limits and not built**
- Balances and loyalty points are not imported; opening balances are posted in Accounting.
- Contact people are not imported. Import only adds; it does not update existing records.
- Phone numbers need the international form, or a default country code for numbers starting with 0. Excel drops
  leading zeros from cells typed as numbers; the template formats the first 500 rows as text.
- Up to 2,000 rows and 5 MB per file, first sheet only. Imports do not send `customer.created` or
  `supplier.created` webhooks.
- Employee and historical transaction import, Excel for products and users, undo for those imports.

## 12. Configuration and extensibility

**Existing:** document numbering, custom roles, approval matrices, report schedules, notification preferences, email,
invoice and receipt design, industry configuration, HR custom fields.

**Built now:** review points and approval limits per company.

**Not built:** custom fields outside HR, user-defined business rules.

## Evidence

- Approval queue: 9 tests pass on SQLite; 8 of them also ran on Postgres (before the approver permission check was
  added), including two approvals arriving together entering the
  write-off once); browser walk-through of all three kinds as officer, accountant, cashier and administrator.
- Full backend suite (SQLite) on commit `38e93a6b6b`, the latest code: 4,308 passed, 7 skipped, 1 failed
  (`test_c1_capacity_evidence_artifact`, a load timing test). On its own it also failed (health reply about 8 s
  against a 2 s target), and it failed the same way on the untouched base commit `9020659840` on the same machine at
  the same time. It had passed there earlier the same day. Run it again on a quiet machine or in CI.
- Postgres: the migration chain from empty to head; five concurrent payments with one key booked once; the
  activity review tests (6) and the import tests (8) pass.
- Dry run of both nightly jobs on a copy of the local demo database (28 companies, about 650 ledger entries; retail,
  restaurant, hotel and bakery): no health findings, 4 access-change review items. Demo data only. The review scan
  looks back 30 days, so it says little about how many items a busy company would get. Run `GET /integrity/check`
  for a few real companies before relying on the nightly notice.
- Frontend: type check clean, offline library tests 67 of 67.
- Browser walk-through (Chrome, throwaway Postgres): Activity review scan, open, close with a note, save limits;
  Books health on a deliberately unposted expense, findings and record trail. No page errors, no failed calls.
- Import walk-through (Chrome, temporary Postgres): a bad customer file refused, a good one imported and
  undone, a supplier file imported, template downloaded. No page errors, no failed calls.
- Server health walk-through: two jobs run from the console appear with their results.
- Not done: no production build, no walk-through on a phone-sized screen.

## Deploy notes

- Run `alembic upgrade head` (and the same for each desk database if `DESK_DATABASE_URLS` is set), then restart the
  API, Celery worker and beat.
- The customer portal work (not committed when this was written) adds `20261203_0253` and `20261203_0254`, chained
  from `0252`. This branch's `20261203_0260` (revises `0252`) to `0263` use different numbers on purpose. Whichever
  merges second must change one `down_revision` so there is a single head: for this branch, point `0260` at `0254`.
- `tests/test_celery_jobs.py` and `tests/test_celery_reliability_r1.py` list every job name; the two new jobs were
  added to those lists.

- The uncommitted portal work also edits `models.py`, `backup.py`, `sales.py` and `purchasing.py`. This branch adds
  to the end of `models.py` and to `DATASET_SPECS` in `backup.py`, so expect small text conflicts there.

## Suggested order for what is left

1. Supplier lead time and performance for retail and wholesale (4).
2. Report builder (5), document library (7), communication centre (9): each is a project of its own.
