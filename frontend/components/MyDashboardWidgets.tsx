'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatMoney } from '../lib/format';
import FormModal from './FormModal';

type Dash = Record<string, any>;

const LABELS: Record<string, string> = {
  sales_today: 'Sales today',
  sales_trend: 'Last 7 days',
  low_stock: 'Low stock',
  expiring_batches: 'Expiring soon',
  overdue_receivables: 'Money customers owe',
  payables_due: 'Money you owe suppliers',
  pending_approvals: 'Expenses waiting for approval',
  follow_ups_due: 'Lead follow-ups due',
  top_products: 'Top products',
  recent_activity: 'Recent sales',
};

/**
 * A personal strip of dashboard widgets. Until someone picks widgets, only a small
 * "Customise" link shows and the dashboard looks exactly as before. Figures come from the
 * dashboard data already loaded, plus two small lookups (approvals, follow-ups) that are
 * simply left out for people without access.
 */
export default function MyDashboardWidgets({ d }: { d: Dash }) {
  const [available, setAvailable] = useState<string[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const [customised, setCustomised] = useState(false);
  const [extra, setExtra] = useState<Record<string, number | null>>({});
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const r = await api('/me/dashboard-widgets');
    setAvailable(r.data?.available || []);
    setChosen(r.data?.widgets || []);
    setCustomised(Boolean(r.data?.customised));
  }, []);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  useEffect(() => {
    if (chosen.includes('pending_approvals')) {
      api('/expenses?status=pending')
        .then((r) => setExtra((e) => ({ ...e, pending_approvals: (r.data || []).length })))
        .catch(() => setExtra((e) => ({ ...e, pending_approvals: null })));
    }
    if (chosen.includes('follow_ups_due')) {
      api('/crm/follow-ups')
        .then((r) => setExtra((e) => ({ ...e, follow_ups_due: (r.data?.items || []).length })))
        .catch(() => setExtra((e) => ({ ...e, follow_ups_due: null })));
    }
  }, [chosen]);

  async function save(next: string[] | null) {
    setBusy(true);
    setError('');
    try {
      if (next === null) await api('/me/dashboard-widgets', { method: 'DELETE' });
      else await api('/me/dashboard-widgets', { method: 'PUT', body: JSON.stringify({ widgets: next }) });
      await load();
      setEditing(false);
    } catch (e: any) {
      setError(e.message || 'Could not save');
    } finally {
      setBusy(false);
    }
  }

  const n = (v: unknown) => Number(v || 0);
  const card = (key: string) => {
    const label = LABELS[key] || key;
    switch (key) {
      case 'sales_today':
        return { label, value: formatMoney(n(d.comparisons?.sales_today)), href: '/sales' };
      case 'low_stock':
        return { label, value: String(n(d.low_stock)), href: d.links?.low_stock || '/inventory?tab=lowstock' };
      case 'expiring_batches':
        return { label, value: String(n(d.expiring_soon)), href: d.links?.expiring || '/inventory?tab=expiry' };
      case 'overdue_receivables':
        return { label, value: formatMoney(n(d.ar_total_due)), href: '/credit?kind=receivable' };
      case 'payables_due':
        return { label, value: formatMoney(n(d.ap_total_due)), href: '/credit?kind=payable' };
      case 'pending_approvals':
        return extra.pending_approvals == null ? null : { label, value: String(extra.pending_approvals), href: '/expenses' };
      case 'follow_ups_due':
        return extra.follow_ups_due == null ? null : { label, value: String(extra.follow_ups_due), href: '/sales/crm' };
      default:
        return null;
    }
  };

  const toggle = (k: string) => setDraft((cur) => (cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k]));
  const shift = (k: string, dir: -1 | 1) =>
    setDraft((cur) => {
      const i = cur.indexOf(k);
      const j = i + dir;
      if (i < 0 || j < 0 || j >= cur.length) return cur;
      const next = [...cur];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });

  return (
    <div className="dash-mine" style={{ margin: '8px 0' }}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        {customised ? <h2 className="ws-section" style={{ margin: 0 }}>My dashboard</h2> : null}
        <button type="button" onClick={() => { setDraft(chosen); setEditing(true); }} aria-label="Customise my dashboard">
          {customised ? 'Change my widgets' : 'Customise my dashboard'}
        </button>
      </div>

      {customised && chosen.length > 0 ? (
        <div className="stat-grid" style={{ marginTop: 8 }}>
          {chosen.map((key) => {
            if (key === 'sales_trend') {
              return (
                <div className="stat" key={key}>
                  <div className="label">{LABELS[key]}</div>
                  {(d.daily_sales || []).slice(-7).map((x: any) => (
                    <p className="hint" key={x.label}>{x.label}: {formatMoney(n(x.sales))}</p>
                  ))}
                </div>
              );
            }
            if (key === 'top_products') {
              return (
                <div className="stat" key={key}>
                  <div className="label">{LABELS[key]}</div>
                  {(d.top_products_by_revenue || []).slice(0, 5).map((p: any) => (
                    <p className="hint" key={p.product_id}>{p.name}: {formatMoney(n(p.revenue))}</p>
                  ))}
                </div>
              );
            }
            if (key === 'recent_activity') {
              return (
                <div className="stat" key={key}>
                  <div className="label">{LABELS[key]}</div>
                  {(d.recent_sales || []).slice(0, 5).map((s: any) => (
                    <p className="hint" key={s.reference}>{s.reference} · {s.customer || 'Walk-in'} · {formatMoney(n(s.total))}</p>
                  ))}
                </div>
              );
            }
            const c = card(key);
            if (!c) return null;
            return (
              <Link className="stat" key={key} href={c.href} aria-label={`${c.label}: ${c.value}`}>
                <div className="label">{c.label}</div>
                <div className="val">{c.value}</div>
              </Link>
            );
          })}
        </div>
      ) : null}

      {editing ? (
        <FormModal
          title="Choose what you see first"
          busy={busy}
          onClose={() => setEditing(false)}
          footer={
            <>
              <button type="button" className="btn-ok" disabled={busy} onClick={() => save(draft)} aria-label="Save my dashboard widgets">Save</button>
              {customised ? <button type="button" disabled={busy} onClick={() => save(null)} aria-label="Reset my dashboard to the default">Reset to default</button> : null}
            </>
          }
        >
          {error ? <p className="erp-banner err" role="alert">{error}</p> : null}
          <p className="muted">Tick the widgets you want. Use the arrows to put them in order. This is only for you.</p>
          {available.map((k) => (
            <div key={k} style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 4 }}>
              <label style={{ flex: 1 }}>
                <input type="checkbox" checked={draft.includes(k)} onChange={() => toggle(k)} aria-label={`Show ${LABELS[k] || k}`} /> {LABELS[k] || k}
              </label>
              {draft.includes(k) ? (
                <>
                  <button type="button" onClick={() => shift(k, -1)} aria-label={`Move ${LABELS[k] || k} up`}>↑</button>
                  <button type="button" onClick={() => shift(k, 1)} aria-label={`Move ${LABELS[k] || k} down`}>↓</button>
                </>
              ) : null}
            </div>
          ))}
        </FormModal>
      ) : null}
    </div>
  );
}
