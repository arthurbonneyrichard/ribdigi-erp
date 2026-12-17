'use client';

import { Fragment, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatDate } from '../lib/format';

type Typical = { orders: number; typical_days: number | null; shortest_days: number | null; longest_days: number | null };
type Row = {
  supplier_id: string; name: string; orders_sent: number;
  first_delivery: Typical; complete_delivery: Typical;
  on_time: { judged: number; on_time: number; late: number; not_due_yet: number; no_expected_date: number; percent: number | null };
  filled_percent: number | null; filled_lines: number; rejected_percent: number | null; received_lines: number;
  returns: { count: number; value: number; by_reason: Record<string, number> };
  overdue: { po_number: string; expected_date: string; days_late: number; part_received: boolean }[];
  price_changes: { product: string; before: number; after: number; change_pct: number; on: string; po_number: string }[];
  recent_orders: {
    po_number: string; sent_on: string; sent_date_from: string; expected_date: string | null;
    days_to_first_delivery: number | null; days_to_complete: number | null;
  }[];
  estimated_dates: number;
};
type Report = { from_date: string; to_date: string; enough_orders: number; suppliers: Row[] };

export const showsSupplierPerformance = (industry: string | null | undefined) =>
  ['retail', 'wholesale', 'retail_wholesale'].includes(String(industry || ''));

const days = (n: number) => `${n} ${n === 1 ? 'day' : 'days'}`;

function typical(t: Typical) {
  if (!t.orders) return 'No deliveries';
  if (t.typical_days === null) {
    return t.shortest_days === t.longest_days ? `${days(t.shortest_days!)} so far` : `${t.shortest_days}–${days(t.longest_days!)} so far`;
  }
  return `${days(t.typical_days)} (${t.shortest_days}–${t.longest_days})`;
}

function onTime(o: Row['on_time']) {
  if (o.percent !== null) return `${o.percent}% (${o.on_time} of ${o.judged})`;
  if (o.judged) return `${o.on_time} of ${o.judged} so far`;
  return o.not_due_yet ? 'Not due yet' : 'No expected date';
}

/** Delivery record per supplier. `reloadKey` refetches when the surrounding report is run again. */
export default function SupplierPerformance({
  fromDate = '',
  toDate = '',
  storeId = '',
  warehouseId = '',
  reloadKey,
}: {
  fromDate?: string;
  toDate?: string;
  storeId?: string;
  warehouseId?: string;
  reloadKey?: unknown;
}) {
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState('');

  useEffect(() => {
    let live = true;
    const query = new URLSearchParams();
    if (fromDate) query.set('from_date', fromDate);
    if (toDate) query.set('to_date', toDate);
    if (storeId) query.set('store_id', storeId);
    if (warehouseId) query.set('warehouse_id', warehouseId);
    const suffix = query.toString();
    // This panel shows its own message and stays hidden without access, so no pop-up.
    api(`/purchasing/supplier-performance${suffix ? `?${suffix}` : ''}`, { errorDialog: false })
      .then((r) => {
        if (!live) return;
        setData(r.data);
        setError('');
      })
      .catch((e: any) => {
        if (!live) return;
        setData(null);
        // Someone without purchasing access simply does not see this section.
        setError(e?.status === 403 ? '' : e?.message || 'Supplier delivery records could not be loaded.');
      });
    return () => {
      live = false;
    };
    // The surrounding screen decides when filters apply.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reloadKey]);

  if (error) return <p role="alert" style={{ color: 'var(--danger, #b42318)' }}>{error}</p>;
  if (!data) return null;

  return (
    <section className="card" aria-label="Supplier delivery record" style={{ marginTop: 16, display: 'grid', gap: 8 }}>
      <h3 style={{ margin: 0 }}>Supplier delivery record</h3>
      <p className="muted" style={{ margin: 0 }}>
        Orders sent {formatDate(data.from_date)} to {formatDate(data.to_date)}. Typical times and percentages
        appear once there are {data.enough_orders} to judge. On time counts only orders with an expected delivery date.
        Market lists are not included.
      </p>
      {!data.suppliers.length ? (
        <p className="muted" style={{ margin: 0 }}>No orders were sent to a supplier in this period.</p>
      ) : (
        <div className="list-table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Supplier</th><th>Orders</th><th>First delivery</th><th>Complete</th>
                <th>On time</th><th>Filled</th><th>Rejected</th><th>Returns</th>
              </tr>
            </thead>
            <tbody>
              {data.suppliers.map((s) => (
                <Fragment key={s.supplier_id}>
                  <tr>
                    <td data-label="Supplier">
                      <button type="button" aria-expanded={open === s.supplier_id}
                        aria-label={`Delivery details for ${s.name}`}
                        onClick={() => setOpen(open === s.supplier_id ? '' : s.supplier_id)}>
                        {s.name}
                      </button>
                    </td>
                    <td data-label="Orders">{s.orders_sent}</td>
                    <td data-label="First delivery">{typical(s.first_delivery)}</td>
                    <td data-label="Complete">{typical(s.complete_delivery)}</td>
                    <td data-label="On time">{onTime(s.on_time)}</td>
                    <td data-label="Filled">{s.filled_percent === null ? 'Too few yet' : `${s.filled_percent}%`}</td>
                    <td data-label="Rejected">{s.rejected_percent === null ? 'Too few yet' : `${s.rejected_percent}%`}</td>
                    <td data-label="Returns">{s.returns.count}</td>
                  </tr>
                  {open === s.supplier_id ? (
                    <tr>
                      <td colSpan={8}>
                        {s.overdue.length ? (
                          <p style={{ margin: '4px 0' }}>
                            <strong>Late and still open:</strong>{' '}
                            {s.overdue.map((o) => `${o.po_number} (${days(o.days_late)}${o.part_received ? ', part received' : ''})`).join(', ')}
                          </p>
                        ) : null}
                        {s.price_changes.length ? (
                          <p style={{ margin: '4px 0' }}>
                            <strong>Latest price changes:</strong>{' '}
                            {s.price_changes.map((c) => `${c.product} ${c.before} → ${c.after} (${c.change_pct > 0 ? '+' : ''}${c.change_pct}%)`).join('; ')}
                          </p>
                        ) : null}
                        {s.returns.count ? (
                          <p style={{ margin: '4px 0' }}>
                            <strong>Returned:</strong> {s.returns.value.toLocaleString(undefined, { minimumFractionDigits: 2 })} ·{' '}
                            {Object.entries(s.returns.by_reason).map(([r, n]) => `${r.replace(/_/g, ' ')} ${n}`).join(', ')}
                          </p>
                        ) : null}
                        <ul style={{ margin: '4px 0', paddingLeft: 18 }}>
                          {s.recent_orders.map((o) => (
                            <li key={o.po_number}>
                              {o.po_number}: sent {formatDate(o.sent_on)}
                              {o.sent_date_from === 'order date' ? ' (order date; sending date not recorded)' : ''}
                              {o.expected_date ? `, expected ${formatDate(o.expected_date)}` : ''}
                              {o.days_to_first_delivery === null ? ', nothing received yet' : `, first delivery after ${days(o.days_to_first_delivery)}`}
                              {o.days_to_complete === null ? '' : `, complete after ${days(o.days_to_complete)}`}
                            </li>
                          ))}
                        </ul>
                        <p className="muted" style={{ margin: '4px 0' }}>
                          Filled is the share of ordered quantity accepted into stock. Rejected is the share of delivered
                          quantity refused on receipt.
                        </p>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
