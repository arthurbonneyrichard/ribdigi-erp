'use client';

import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatWhen } from '../lib/format';

type Item = { id: string; label: string; detail: string; source_type?: string | null; source_id?: string | null };
type Finding = { code: string; severity: 'error' | 'warning'; title: string; advice: string; count: number; items: Item[] };
type Report = { checked_at: string; ok: boolean; errors: number; warnings: number; audit_entries_checked: number; findings: Finding[] };
type Trail = {
  source_type: string;
  number: string | null;
  status: string | null;
  entries: { id: string; entry_number: string; status: string; description: string; lines: { account_code: string; account_name: string; debit: number; credit: number }[] }[];
  stock_movements: { product: string; movement_type: string; quantity: number; at: string }[];
  history: { action: string; at: string }[];
};

const TRACEABLE = new Set([
  'sales_invoice', 'customer_payment', 'sales_return', 'purchase_invoice', 'supplier_payment',
  'purchase_return', 'grn', 'expense', 'pos_sale', 'cash_transfer',
]);

const words = (s: string) => s.replace(/_/g, ' ');

export default function BooksHealthPanel() {
  const [report, setReport] = useState<Report | null>(null);
  const [trail, setTrail] = useState<Trail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const run = useCallback(async () => {
    setBusy(true);
    setError('');
    setTrail(null);
    try {
      const res = await api('/integrity/check');
      setReport(res.data);
    } catch (e: any) {
      setError(e?.message || 'The check could not run.');
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void run();
  }, [run]);

  async function follow(item: Item) {
    setError('');
    try {
      const res = await api(`/integrity/trace?source_type=${item.source_type}&source_id=${item.source_id}`);
      setTrail(res.data);
    } catch (e: any) {
      setError(e?.message || 'Could not open the trail.');
    }
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="card" style={{ display: 'grid', gap: 8 }}>
        <h3>Books health check</h3>
        <p className="muted">
          Checks that entries balance, account totals match their entries, documents are booked once, stock is not below
          zero and the activity history is intact. It only reads. Nothing is changed or repaired.
        </p>
        <div>
          <button onClick={() => void run()} disabled={busy} aria-label="Run books health check">
            {busy ? 'Checking…' : 'Check now'}
          </button>
        </div>
        {error && <p className="erp-banner err" role="alert">{error}</p>}
        {report && !busy && (
          <p className={report.ok ? 'erp-banner ok' : 'erp-banner err'} role="status">
            {report.ok
              ? 'No problems found.'
              : `${report.errors} problem type${report.errors === 1 ? '' : 's'} and ${report.warnings} warning${report.warnings === 1 ? '' : 's'}.`}{' '}
            Checked {formatWhen(report.checked_at)}.
          </p>
        )}
      </div>

      {report?.findings.map((f) => (
        <div className="card" key={f.code}>
          <h3>
            {f.severity === 'error' ? 'Problem' : 'Warning'}: {f.title} ({f.count})
          </h3>
          <p className="muted">{f.advice}</p>
          <table className="table compact">
            <thead>
              <tr>
                <th>Record</th>
                <th>What is wrong</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {f.items.map((it) => (
                <tr key={`${f.code}-${it.id}`}>
                  <td>{it.label}</td>
                  <td>{it.detail}</td>
                  <td>
                    {it.source_type && it.source_id && TRACEABLE.has(it.source_type) && (
                      <button onClick={() => void follow(it)} aria-label={`Show trail for ${it.label}`}>
                        Show trail
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {f.count > f.items.length && <p className="muted">Showing the first {f.items.length}.</p>}
        </div>
      ))}

      {trail && (
        <div className="card" role="region" aria-label="Record trail">
          <h3>
            Trail: {words(trail.source_type)} {trail.number || ''} {trail.status ? `(${words(trail.status)})` : ''}
          </h3>
          {!trail.entries.length && <p className="muted">No ledger entry points at this record.</p>}
          {trail.entries.map((e) => (
            <div key={e.id}>
              <p>
                <strong>{e.entry_number}</strong> {e.description} ({e.status})
              </p>
              <table className="table compact">
                <thead>
                  <tr>
                    <th>Account</th>
                    <th className="col-num">Debit</th>
                    <th className="col-num">Credit</th>
                  </tr>
                </thead>
                <tbody>
                  {e.lines.map((ln, i) => (
                    <tr key={i}>
                      <td>{ln.account_code} {ln.account_name}</td>
                      <td className="col-num">{ln.debit ? ln.debit.toFixed(2) : ''}</td>
                      <td className="col-num">{ln.credit ? ln.credit.toFixed(2) : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
          {!!trail.stock_movements.length && (
            <ul>
              {trail.stock_movements.map((mv, i) => (
                <li key={i}>{mv.product}: {words(mv.movement_type)} {mv.quantity}, {formatWhen(mv.at)}</li>
              ))}
            </ul>
          )}
          {!!trail.history.length && (
            <p className="muted">History: {trail.history.map((h) => `${words(h.action)} (${formatWhen(h.at)})`).join(', ')}</p>
          )}
        </div>
      )}
    </div>
  );
}
