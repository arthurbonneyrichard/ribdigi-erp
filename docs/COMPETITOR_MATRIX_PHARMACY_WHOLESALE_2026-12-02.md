# Competitor matrix: Pharmacy and Wholesale (2 Dec 2026)

Step 2 of the roadmap. Competitor claims come from vendor pages and marketplace listings found by web search. They are **unverified marketing claims**, not product tests. Ribdigi status comes from a read of route/model names on the working tree (uncommitted work included). Nothing here has been run end to end.

## Pharmacy

| Feature | Competitor capability (source) | Ribdigi status | Gap | Value | Priority |
|---|---|---|---|---|---|
| FEFO batch and expiry | Odoo pharmacy modules: lot/batch, FEFO, shortage alerts ([Odoo 18 module](https://apps.odoo.com/apps/modules/18.0/pharmacy_rx_dispensing_stock)) | Batches + FEFO in catalog; `GET /pharmacy/expiry-report` (uncommitted) | Verified by reading `catalog.stock_out_with_batch`: lots are taken earliest-expiry first and held or expired lots are skipped for pharmacies. Not covered by a dedicated dispense test | Safety | done (read-verified) |
| Controlled-drug register | Odoo module, Datascan and PrimeRx describe audit-ready registers ([PrimeRx](https://www.primerx.io/blog/controlled-substance-compliance-requirements-how-pharmacy-software-solves-critical-issues)) | `pharmacy_controlled_entries` append-only table, `GET /controlled-register` (uncommitted) | Needs workflow test; regulator report format is Ghana FDA specific and unverified | Compliance | CRITICAL |
| Generic/strength/dosage form, substitution | Odoo 18 "generic groups" | `medicine` master data, `GET /medicines/{id}/substitutes` (uncommitted) | No UI check done; substitution rules need a pharmacist's review | Safety | HIGH |
| Refills | PrimeRx, NRx list automated refills | `refills_allowed/used`, `POST .../refill` (uncommitted) | No refill reminders (could use the planned automation engine) | Retention | MEDIUM |
| Recall handling | Odoo 18 module lists recall | Batch holds of type `quarantine` or `recall`, with an Inventory screen (existing) | Correction: earlier draft said not found. No supplier-notification step | Safety | LOW |
| Near-expiry returns to supplier | Indian-market tools list it | Not found | Link expiry report to purchase return | Cost | MEDIUM |
| Pharmacy reports | Several vendors | Only expiry report found | Dispensing, controlled, margin reports | Insight | MEDIUM |
| e-prescribing, insurance claims | Large US vendors | Not present | External integrations; out of scope until a payer is chosen | n/a | LOW |

Not found by search: PioneerRx feature listing. Not benchmarked against it.

## Wholesale

| Feature | Competitor capability (source) | Ribdigi status | Gap | Value | Priority |
|---|---|---|---|---|---|
| Multiple price lists | NetSuite, ERPNext ([NetSuite](https://www.netsuite.com/portal/industries/wholesale.shtml), [ERPNext](https://frappe.io/erpnext/distribution/wholesale-distribution-software)) | Quantity tiers per product, optionally per customer group, now with season dates, an opt-in for the retail till, a per-group list screen and a group selector (migration 0245, unapplied) | Not a separately named list object; assignment is per customer group, not per customer | Core | done (via groups) |
| Credit limit enforcement | Turboly, Priority ([Turboly](https://turboly.com/en/feature/wholesale.html)) | Credit limit + override with reason (existing) | Already strong | Core | done |
| Proforma, pick list, delivery note | ERPNext delivery notes and packing slips | `GET /proforma`, `/pick-list`, `/delivery-note`, `PATCH /dispatch` (uncommitted) | Needs UI check; no multi-box packing | Core | HIGH |
| Warehouse bins and pick paths | Stok.ly, Aptean | Bins only in FMCG | No wholesale bins | Efficiency | MEDIUM |
| Proof of delivery | Priority | `POST /sales/orders/{id}/proof-of-delivery` (receiver name, notes; once only) and a Sales order action; printed on the delivery note | Signature capture and photos not built | Trust | done (basic) |
| Customer statements, returns as credit notes | Turboly | Statements and credit notes exist | None known | Core | done |

Search returned nothing on Odoo or Zoho wholesale features or on proforma invoices specifically.

## Suggested next implementation order (needs your approval)
1. Verify the uncommitted pharmacy and wholesale endpoints with workflow tests, then confirm their UI exists.
2. Named price lists (retail and wholesale both benefit).
3. Pharmacy reports and recall.
4. Wholesale bins and proof of delivery.

## Status after step 3 (same day)
Built and tested at API level, browser-checked on 3 Dec against a throwaway SQLite database (found and fixed: refill refusal was hidden behind the dialog; price-list columns clipped; search rows centred): pharmacy expiry and controlled register screens, medicine details editor, refill button; wholesale proforma, pick list, dispatch, delivery note and proof of delivery; seasonal and retail-shared price tiers; group price list; global search (Ctrl+K); CSV export on the new tables. Migrations 0245 and 0247 are unapplied.
