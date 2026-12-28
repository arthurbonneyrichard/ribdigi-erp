'use client';

import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { downloadCsv } from '../lib/tableExport';

type ExpiryItem = {
  batch_id: string;
  batch_number?: string | null;
  product_name: string;
  quantity: number;
  expiry_date: string;
  days_left: number;
  status: 'expired' | 'expiring';
  on_hold: boolean;
  cost_at_risk: number;
};
type ExpiryReport = {
  days: number;
  expired_count: number;
  expiring_count: number;
  expired_cost: number;
  expiring_cost: number;
  items: ExpiryItem[];
};
type RegisterRow = {
  id: string;
  product_name: string;
  rx_number?: string | null;
  prescriber_name?: string | null;
  quantity: number;
  dispensed_by?: string | null;
  dispensed_by_name?: string | null;
  at?: string | null;
};
type Register = { count: number; total_quantity: number; items: RegisterRow[] };

const money = (n: number) => Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 2 });

/** Expiry report and controlled-medicine register for the pharmacy desk. Read only. */
export default function PharmacyCompliance() {
  const [days, setDays] = useState('90');
  const [expiry, setExpiry] = useState<ExpiryReport | null>(null);
  const [register, setRegister] = useState<Register | null>(null);
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const d = Math.min(365, Math.max(1, Math.floor(Number(days) || 90)));
      const q = new URLSearchParams();
      if (from.trim()) q.set('from_date', from.trim());
      if (to.trim()) q.set('to_date', to.trim());
      const [e, r] = await Promise.all([
        api(`/pharmacy/expiry-report?days=${d}`),
        api(`/pharmacy/controlled-register${q.toString() ? `?${q}` : ''}`),
      ]);
      setExpiry(e.data as ExpiryReport);
      setRegister(r.data as Register);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not load the pharmacy reports');
    } finally {
      setLoading(false);
    }
  }, [days, from, to]);

  useEffect(() => {
    void load();
    // First load only; filters apply with the Refresh button.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <section className="card" style={{ marginBottom: 16 }} aria-label="Pharmacy compliance">
      <h2 style={{ marginTop: 0 }}>Expiry and controlled medicines</h2>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'flex-end' }}>
        <label className="muted">
          Expiring within (days)
          <input
            type="number"
            min={1}
            max={365}
            value={days}
            aria-label="Expiry report days"
            onChange={(e) => setDays(e.target.value)}
          />
        </label>
        <label className="muted">
          Register from
          <input type="date" value={from} aria-label="Controlled register from date" onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="muted">
          Register to
          <input type="date" value={to} aria-label="Controlled register to date" onChange={(e) => setTo(e.target.value)} />
        </label>
        <button type="button" onClick={() => void load()} disabled={loading} aria-label="Refresh pharmacy reports">
          {loading ? 'Loading…' : 'Refresh'}
        </button>
      </div>
      {error ? <p style={{ color: 'var(--danger)' }}>{error}</p> : null}

      <h3 style={{ marginTop: 20 }}>Batches to act on</h3>
      {!expiry ? null : expiry.items.length === 0 ? (
        <p className="muted">No batches expired or expiring within {expiry.days} days.</p>
      ) : (
        <>
          <p className="muted">
            Expired {expiry.expired_count} (cost {money(expiry.expired_cost)}) · Expiring {expiry.expiring_count} (cost{' '}
            {money(expiry.expiring_cost)})
          </p>
          <button
            type="button"
            aria-label="Export expiry report CSV"
            onClick={() =>
              downloadCsv('expiry-report', expiry.items, [
                { header: 'Medicine', value: (i) => i.product_name },
                { header: 'Batch', value: (i) => i.batch_number },
                { header: 'Quantity', value: (i) => i.quantity },
                { header: 'Expiry date', value: (i) => i.expiry_date },
                { header: 'Days left', value: (i) => i.days_left },
                { header: 'Status', value: (i) => i.status },
                { header: 'On hold', value: (i) => (i.on_hold ? 'yes' : 'no') },
                { header: 'Cost at risk', value: (i) => i.cost_at_risk },
              ])
            }
          >
            Export CSV
          </button>
          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Medicine</th>
                  <th>Batch</th>
                  <th>Qty</th>
                  <th>Expiry</th>
                  <th>Days left</th>
                  <th>Status</th>
                  <th>Cost at risk</th>
                </tr>
              </thead>
              <tbody>
                {expiry.items.map((i) => (
                  <tr key={i.batch_id}>
                    <td>{i.product_name}</td>
                    <td>{i.batch_number || '—'}</td>
                    <td>{i.quantity}</td>
                    <td>{i.expiry_date}</td>
                    <td>{i.days_left}</td>
                    <td>
                      {i.status === 'expired' ? 'Expired' : 'Expiring soon'}
                      {i.on_hold ? ' · On hold' : ''}
                    </td>
                    <td>{money(i.cost_at_risk)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <h3 style={{ marginTop: 20 }}>Controlled medicine register</h3>
      {!register ? null : register.items.length === 0 ? (
        <p className="muted">No controlled medicine has been dispensed in this period.</p>
      ) : (
        <>
          <p className="muted">
            {register.count} {register.count === 1 ? 'entry' : 'entries'} · {register.total_quantity} units
          </p>
          <button
            type="button"
            aria-label="Export controlled register CSV"
            onClick={() =>
              downloadCsv('controlled-register', register.items, [
                { header: 'When', value: (r) => r.at },
                { header: 'Medicine', value: (r) => r.product_name },
                { header: 'Rx number', value: (r) => r.rx_number },
                { header: 'Prescriber', value: (r) => r.prescriber_name },
                { header: 'Quantity', value: (r) => r.quantity },
                { header: 'Dispensed by', value: (r) => r.dispensed_by_name },
              ])
            }
          >
            Export CSV
          </button>
          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Medicine</th>
                  <th>Rx</th>
                  <th>Prescriber</th>
                  <th>Qty</th>
                  <th>Dispensed by</th>
                </tr>
              </thead>
              <tbody>
                {register.items.map((r) => (
                  <tr key={r.id}>
                    <td>{r.at ? new Date(r.at).toLocaleString() : '—'}</td>
                    <td>{r.product_name}</td>
                    <td>{r.rx_number || '—'}</td>
                    <td>{r.prescriber_name || '—'}</td>
                    <td>{r.quantity}</td>
                    <td>{r.dispensed_by_name || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
