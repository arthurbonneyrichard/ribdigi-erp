'use client';

import { useCallback, useEffect, useState } from 'react';
import FormModal from '../../../../components/FormModal';
import PageHeader from '../../../../components/PageHeader';
import { api } from '../../../../lib/api';
import { formatMoney } from '../../../../lib/format';

type Lead = {
  id: string;
  name: string;
  company_name?: string | null;
  phone?: string | null;
  email?: string | null;
  source: string;
  status: string;
  expected_value: number;
  next_follow_up?: string | null;
  follow_up_overdue?: boolean;
  notes?: string | null;
  lost_reason?: string | null;
  customer_id?: string | null;
};
type Stage = { status: string; count: number; value: number };
type Interaction = { id: string; kind: string; summary: string; occurred_at: string };

const SOURCES = ['walk_in', 'referral', 'social', 'website', 'event', 'phone', 'other'];
const KINDS = ['call', 'visit', 'email', 'whatsapp', 'meeting', 'note'];
const NEXT_STAGE: Record<string, string> = { new: 'contacted', contacted: 'qualified', qualified: 'proposal' };
const label = (s: string) => s.replace('_', ' ').replace(/^./, (c) => c.toUpperCase());

export default function Page() {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [stages, setStages] = useState<Stage[]>([]);
  const [pipe, setPipe] = useState<any>(null);
  const [filter, setFilter] = useState('open');
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState({ name: '', company_name: '', phone: '', email: '', source: 'other', expected_value: '', next_follow_up: '', notes: '' });
  const [active, setActive] = useState<Lead | null>(null);
  const [history, setHistory] = useState<Interaction[]>([]);
  const [log, setLog] = useState({ kind: 'call', summary: '', follow_up_date: '' });
  const [lostReason, setLostReason] = useState('');

  const refresh = useCallback(async () => {
    const q = new URLSearchParams();
    if (filter) q.set('status', filter);
    if (search.trim()) q.set('q', search.trim());
    const [l, p] = await Promise.all([api(`/crm/leads?${q}`), api('/crm/pipeline')]);
    setLeads(l.data || []);
    setPipe(p.data || null);
    setStages(p.data?.stages || []);
  }, [filter, search]);

  useEffect(() => {
    refresh().catch((e) => setError(e.message));
  }, [refresh]);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await fn();
    } catch (e: any) {
      setError(e.message || 'Something went wrong');
    } finally {
      setBusy(false);
    }
  }

  async function open(lead: Lead) {
    setActive(lead);
    setLostReason('');
    setLog({ kind: 'call', summary: '', follow_up_date: '' });
    try {
      const r = await api(`/crm/interactions?lead_id=${lead.id}`);
      setHistory(r.data || []);
    } catch (e: any) {
      setError(e.message);
    }
  }

  const create = () =>
    run(async () => {
      const body: Record<string, unknown> = { name: form.name.trim(), source: form.source };
      if (form.company_name.trim()) body.company_name = form.company_name.trim();
      if (form.phone.trim()) body.phone = form.phone.replace(/[\s-]/g, '');
      if (form.email.trim()) body.email = form.email.trim();
      if (form.expected_value.trim()) body.expected_value = Number(form.expected_value);
      if (form.next_follow_up) body.next_follow_up = form.next_follow_up;
      if (form.notes.trim()) body.notes = form.notes.trim();
      await api('/crm/leads', { method: 'POST', body: JSON.stringify(body) });
      setAddOpen(false);
      setForm({ name: '', company_name: '', phone: '', email: '', source: 'other', expected_value: '', next_follow_up: '', notes: '' });
      setMessage('Lead added');
      await refresh();
    });

  const patch = (lead: Lead, body: Record<string, unknown>, done: string) =>
    run(async () => {
      const r = await api(`/crm/leads/${lead.id}`, { method: 'PATCH', body: JSON.stringify(body) });
      setMessage(done);
      setActive(r.data);
      await refresh();
    });

  const logContact = () =>
    run(async () => {
      if (!active) return;
      const body: Record<string, unknown> = { lead_id: active.id, kind: log.kind, summary: log.summary.trim() };
      if (log.follow_up_date) body.follow_up_date = log.follow_up_date;
      await api('/crm/interactions', { method: 'POST', body: JSON.stringify(body) });
      setMessage('Contact logged');
      setLog({ kind: 'call', summary: '', follow_up_date: '' });
      const [h, one] = await Promise.all([api(`/crm/interactions?lead_id=${active.id}`), api(`/crm/leads/${active.id}`)]);
      setHistory(h.data || []);
      setActive(one.data);
      await refresh();
    });

  const convert = (lead: Lead) =>
    run(async () => {
      const r = await api(`/crm/leads/${lead.id}/convert`, { method: 'POST' });
      setMessage('Lead is now a customer');
      setActive(r.data.lead);
      await refresh();
    });

  const isOpen = (s: string) => ['new', 'contacted', 'qualified', 'proposal'].includes(s);

  return (
    <div className="work">
      <PageHeader
        title="Leads and follow-ups"
        subtitle="Keep track of people who might buy, log every call or visit, and never miss a follow-up. When a lead says yes, turn them into a customer in one click."
        actions={
          <button type="button" className="list-btn-primary" onClick={() => setAddOpen(true)} aria-label="Add a lead">
            Add a lead
          </button>
        }
      />
      {error && <p className="erp-banner err" role="alert">{error}</p>}
      {message && <p className="erp-banner ok" role="status">{message}</p>}

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Pipeline</h3>
        <p className="muted">
          {pipe ? `${pipe.open_count} open · expected value ${formatMoney(pipe.open_value)}` : '…'}
          {pipe?.win_rate_pct != null ? ` · win rate ${pipe.win_rate_pct}%` : ''}
        </p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {stages.map((s) => (
            <button
              key={s.status}
              type="button"
              onClick={() => setFilter(s.status)}
              aria-label={`Show ${s.status} leads`}
              style={{ minWidth: 110, fontWeight: filter === s.status ? 700 : 400 }}
            >
              {label(s.status)}: {s.count}
              <br />
              <small>{formatMoney(s.value)}</small>
            </button>
          ))}
        </div>
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
        <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Lead status filter">
          <option value="open">All open</option>
          <option value="">Everything</option>
          {stages.map((s) => (
            <option key={s.status} value={s.status}>{label(s.status)}</option>
          ))}
        </select>
        <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, company or phone" aria-label="Search leads" />
      </div>

      <table className="table">
        <thead>
          <tr><th>Lead</th><th>Contact</th><th>Stage</th><th>Value</th><th>Next follow-up</th><th></th></tr>
        </thead>
        <tbody>
          {leads.length === 0 && <tr><td colSpan={6} className="muted">No leads here yet.</td></tr>}
          {leads.map((l) => (
            <tr key={l.id}>
              <td>{l.name}{l.company_name ? ` — ${l.company_name}` : ''}</td>
              <td>{l.phone || l.email || '—'}</td>
              <td>{label(l.status)}</td>
              <td>{formatMoney(l.expected_value)}</td>
              <td>
                {l.next_follow_up || '—'}
                {l.follow_up_overdue ? ' (overdue)' : ''}
              </td>
              <td>
                <button type="button" onClick={() => open(l)} aria-label={`Open lead ${l.name}`}>Open</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {addOpen && (
        <FormModal
          title="Add a lead"
          busy={busy}
          dirty={Boolean(form.name.trim())}
          onClose={() => setAddOpen(false)}
          footer={
            <button type="button" className="btn-ok" onClick={create} disabled={busy || !form.name.trim()} aria-label="Save lead">
              Save lead
            </button>
          }
        >
          <div style={{ display: 'grid', gap: 8 }}>
            <label>Name<input aria-label="Lead name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label>Company<input aria-label="Lead company" value={form.company_name} onChange={(e) => setForm({ ...form, company_name: e.target.value })} /></label>
            <label>Phone<input aria-label="Lead phone" placeholder="+233 24 123 4567" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></label>
            <label>Email<input aria-label="Lead email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
            <label>Where did they come from?
              <select aria-label="Lead source" value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })}>
                {SOURCES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
              </select>
            </label>
            <label>Expected value<input aria-label="Lead expected value" inputMode="decimal" value={form.expected_value} onChange={(e) => setForm({ ...form, expected_value: e.target.value })} /></label>
            <label>Follow up on<input type="date" aria-label="Lead first follow-up date" value={form.next_follow_up} onChange={(e) => setForm({ ...form, next_follow_up: e.target.value })} /></label>
            <label>Notes<textarea aria-label="Lead notes" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></label>
          </div>
        </FormModal>
      )}

      {active && (
        <FormModal title={active.name} busy={busy} onClose={() => setActive(null)}>
          <p className="muted">
            {label(active.status)} · {formatMoney(active.expected_value)} · {label(active.source)}
            {active.next_follow_up ? ` · follow up ${active.next_follow_up}` : ''}
          </p>
          {active.lost_reason && <p>Lost because: {active.lost_reason}</p>}
          {active.customer_id && <p>This lead is now a customer.</p>}

          {isOpen(active.status) && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
              {NEXT_STAGE[active.status] && (
                <button type="button" disabled={busy} aria-label={`Move lead to ${NEXT_STAGE[active.status]}`} onClick={() => patch(active, { status: NEXT_STAGE[active.status] }, 'Stage updated')}>
                  Move to {NEXT_STAGE[active.status]}
                </button>
              )}
              <button type="button" className="btn-ok" disabled={busy} aria-label="Convert lead to customer" onClick={() => convert(active)}>
                Won — make a customer
              </button>
            </div>
          )}
          {isOpen(active.status) && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
              <input aria-label="Reason the lead was lost" placeholder="Why was it lost?" value={lostReason} onChange={(e) => setLostReason(e.target.value)} />
              <button type="button" className="btn-danger" disabled={busy || !lostReason.trim()} aria-label="Mark lead lost" onClick={() => patch(active, { status: 'lost', lost_reason: lostReason.trim() }, 'Marked lost')}>
                Lost
              </button>
            </div>
          )}
          {active.status === 'lost' && (
            <button type="button" disabled={busy} aria-label="Reopen lead" onClick={() => patch(active, { status: 'new' }, 'Lead reopened')}>
              Reopen
            </button>
          )}

          {isOpen(active.status) && (
            <div className="card" style={{ marginBottom: 12 }}>
              <h4>Log a contact</h4>
              <div style={{ display: 'grid', gap: 8 }}>
                <select aria-label="Contact type" value={log.kind} onChange={(e) => setLog({ ...log, kind: e.target.value })}>
                  {KINDS.map((k) => <option key={k} value={k}>{label(k)}</option>)}
                </select>
                <textarea aria-label="What was said" placeholder="What was said or agreed?" value={log.summary} onChange={(e) => setLog({ ...log, summary: e.target.value })} />
                <label>Next follow-up<input type="date" aria-label="Next follow-up date" value={log.follow_up_date} onChange={(e) => setLog({ ...log, follow_up_date: e.target.value })} /></label>
                <button type="button" className="btn-ok" disabled={busy || log.summary.trim().length < 2} aria-label="Save contact" onClick={logContact}>
                  Save contact
                </button>
              </div>
            </div>
          )}

          <h4>History</h4>
          {history.length === 0 ? (
            <p className="muted">Nothing logged yet.</p>
          ) : (
            <ul>
              {history.map((h) => (
                <li key={h.id}>
                  <strong>{label(h.kind)}</strong> · {h.occurred_at.slice(0, 10)} — {h.summary}
                </li>
              ))}
            </ul>
          )}
        </FormModal>
      )}
    </div>
  );
}
