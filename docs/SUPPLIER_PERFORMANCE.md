# Supplier delivery record (4 December 2026)

Part of enterprise capability 4 (advanced inventory and supply chain), for retail and wholesale.

## Where it is

- **Purchasing, Suppliers**: the record under the supplier list, for the last 365 days.
- **Reports, Purchases, By supplier**: the same record, following the report's dates, store and warehouse.
- **Purchase orders**: an optional **Expected delivery** date when creating or amending.
- API: `GET /api/v1/purchasing/supplier-performance` (`supplier_id`, `from_date`, `to_date`, `store_id`,
  `warehouse_id`). Needs `purchasing:read`.

The screens show it for retail and wholesale only. The API itself is not limited by industry.

## What is measured

| Measure | How |
| --- | --- |
| First delivery | Days from sending the order to its first goods receipt (typical = median, with shortest and longest) |
| Complete | Days to the receipt that brought in the last of what was ordered. A later return does not change it |
| On time | Only orders with an expected delivery date: complete by that date. An open order past its date is late |
| Filled | Quantity accepted into stock as a share of quantity ordered, averaged over order lines. Counted once an order is complete, past its expected date, or 30 days old |
| Rejected | Quantity refused on receipt as a share of quantity delivered, averaged over delivery lines |
| Returns | Posted purchase returns against those orders, by reason, with value |
| Price changes | The latest unit price against the order before it, same product, unit and supplier |

Typical times and percentages need at least three orders. Nothing is combined into a single score.

If the expected date is moved after the order was sent, punctuality is still judged against the date
given first.

## What is left out

Drafts, cancelled orders and market lists.

## Who sees what

Own company only. A person assigned to particular stores sees only orders for those stores'
warehouses; an order with no warehouse is not shown to them (the same rule as the purchases reports).
Record scope (own, branch, all) applies as it does to the order list.

## Stock planning

For retail and wholesale, the stock forecast (`/ai/inventory/...`) now uses the measured delivery time
of a product's usual supplier (most orders) once that supplier has delivered it at least three times
in the past year, with a recorded sending date. Those rows carry `lead_time_source`. Every other
product keeps the system default (`AI_INVENTORY_DEFAULT_LEAD_DAYS`, 7).

## Orders raised before this change

There was no sending time stored. The record uses, in order: the issue or email entry in the audit
log, the time it was emailed, then the date the order was created. Orders using the creation date are
marked on screen and are never used for stock planning. They have no expected date, so they are not
judged for punctuality.

## Known limits

- The purchase order printed or emailed to a supplier still shows **Needed by** from the order's
  payment due date, which is filled from the supplier's payment terms when the order is sent. The new
  expected delivery date is not printed. Changing supplier documents was left for a decision.
- No supplier-stated standard lead time on the supplier record; times are measured, not promised.
- No export or scheduled email of this record.
- Not built here: landed cost outside FMCG, warehouse optimisation.

## Deploying

`alembic upgrade head` (migration `20261217_0274`, adds `purchase_orders.sent_at` and
`expected_date`) on the main database and every desk database, then restart the API and workers.
Other unmerged work also starts from `0252`: the customer portal (`0253`, `0254`) and the
enterprise controls pull request (`0260` to `0263`). Whichever merges later must point its first
migration at the head already merged.
