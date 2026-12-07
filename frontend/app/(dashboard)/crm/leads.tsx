'use client';

/** The same leads the field team registers, seen as a sales pipeline. */

import { useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Drawer, Tabs, Tag } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { CRM, LEAD_STAGES, cleaned, post, when, type Staff } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type Lead = {
  id: string; reference: string; business_name: string; contact_name: string | null; phone: string | null; status: string;
  assigned_to: string | null; assigned_to_name?: string | null; potential_value: number | null; next_follow_up_at: string | null; interested_in: string | null;
};
type Task = { id: string; prospect_id: string; business_name?: string; kind: string; due_at: string; notes: string | null; overdue?: boolean };

const SERVICES = ['Ribdigi ERP', 'Website development', 'IT support', 'IT consultancy', 'CCTV installation', 'Cybersecurity', 'Cloud services', 'Software development', 'Network installation', 'Hardware and IT equipment', 'Other'];

export function Leads({ say, caps, staff }: { say: Say; caps: string[]; staff: Staff[] }) {
  const [view, setView] = useState('board');
  const [q, setQ] = useState('');
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Lead | null>(null);
  const leads = useLoad<{ items: Lead[]; total: number }>(`${CRM}/leads?limit=200${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ''}`, say);
  const tasks = useLoad<Task[]>(`${CRM}/follow-ups`, say);
  const reload = () => { void leads.reload(); void tasks.reload(); };
  const rows = leads.data?.items || [];
  const won = rows.filter((r) => r.status === 'converted').length;
  const lost = rows.filter((r) => r.status === 'lost' || r.status === 'not_interested').length;

  return (
    <>
      <div className="hcrm-toolbar">
        <Tabs tabs={[{ key: 'board', label: 'Pipeline' }, { key: 'table', label: 'Table' }, { key: 'tasks', label: 'Follow-ups', count: tasks.data?.length ?? null }]} active={view} onChange={setView} label="Lead views" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search leads" aria-label="Search leads" />
        <button type="button" className="btn-primary" onClick={() => setAdding(true)}>New lead</button>
      </div>
      {leads.data ? (
        <p className="muted">
          {leads.data.total} leads{leads.data.total > rows.length ? ` (showing ${rows.length}; search to narrow)` : ''} · {won} won · {lost} closed without a sale
          {won + lost ? ` · ${Math.round((won / (won + lost)) * 100)}% of closed leads won` : ''}
        </p>
      ) : <p className="muted">Loading…</p>}
      {view === 'board' ? (
        <div className="hcrm-board">
          {LEAD_STAGES.map(([key, label]) => (
            <section key={key} aria-label={label}>
              <h4>{label} <small>{rows.filter((r) => r.status === key).length}</small></h4>
              {rows.filter((r) => r.status === key).map((r) => (
                <button key={r.id} type="button" onClick={() => setOpen(r)}>
                  <strong>{r.business_name}</strong>
                  <small>{r.contact_name || r.phone}</small>
                  {r.potential_value ? <small>GHS {r.potential_value.toLocaleString()}</small> : null}
                </button>
              ))}
            </section>
          ))}
        </div>
      ) : null}
      {view === 'table' ? (
        rows.length ? (
          <div className="plat-table-wrap">
            <table className="table">
              <thead><tr><th>Business</th><th>Contact</th><th>Phone</th><th>Interested in</th><th>Stage</th><th>Next follow-up</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td><button type="button" onClick={() => setOpen(r)}>{r.business_name}</button></td>
                    <td>{r.contact_name || '—'}</td>
                    <td>{r.phone || '—'}</td>
                    <td>{r.interested_in || '—'}</td>
                    <td>{LEAD_STAGES.find(([k]) => k === r.status)?.[1] || r.status}</td>
                    <td>{when(r.next_follow_up_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="No leads yet" />
      ) : null}
      {view === 'tasks' ? <Tasks say={say} tasks={tasks.data} leads={rows} reload={reload} /> : null}
      {adding ? (
        <Drawer title="New lead" closeLabel="Close new lead" onClose={() => setAdding(false)}>
          <LeadForm say={say} done={() => { setAdding(false); reload(); }} />
        </Drawer>
      ) : null}
      {open ? <LeadPanel key={open.id} lead={open} say={say} caps={caps} staff={staff} close={() => { setOpen(null); reload(); }} /> : null}
    </>
  );
}

function Tasks({ say, tasks, leads, reload }: { say: Say; tasks: Task[] | null; leads: Lead[]; reload: () => void }) {
  const { busy, run } = useAction(say);
  const [closing, setClosing] = useState('');
  const [note, setNote] = useState('');
  if (!tasks) return <p className="muted">Loading…</p>;
  if (!tasks.length) return <EmptyState title="No follow-ups waiting" />;
  const now = Date.now();
  const name = (t: Task) => t.business_name || leads.find((l) => l.id === t.prospect_id)?.business_name || 'Lead';
  const group = (t: Task) => (new Date(t.due_at).getTime() < now ? 'Overdue' : new Date(t.due_at).toDateString() === new Date().toDateString() ? 'Due today' : 'Upcoming');
  return (
    <>
      {['Overdue', 'Due today', 'Upcoming'].map((heading) => {
        const items = tasks.filter((t) => group(t) === heading);
        if (!items.length) return null;
        return (
          <section key={heading}>
            <h4>{heading}</h4>
            <ul className="hcrm-mini">
              {items.map((t) => (
                <li key={t.id}>
                  <strong>{name(t)}</strong> · {when(t.due_at)} {heading === 'Overdue' ? <Tag tone="bad">Overdue</Tag> : null}
                  {t.notes ? <p>{t.notes}</p> : null}
                  {closing === t.id ? (
                    <div className="hcrm-inline">
                      <input autoFocus value={note} onChange={(e) => setNote(e.target.value)} placeholder="What happened?" aria-label={`What happened with ${name(t)}`} maxLength={4000} />
                      <button type="button" className="btn-ok" disabled={busy || note.trim().length < 2} onClick={async () => {
                        if (await run(() => api(`${CRM}/follow-ups/${t.id}/close`, post({ note: note.trim() })), 'Follow-up done.')) { setClosing(''); reload(); }
                      }}>Save</button>
                      <button type="button" onClick={() => setClosing('')}>Cancel</button>
                    </div>
                  ) : (
                    <button type="button" onClick={() => { setClosing(t.id); setNote(''); }}>Mark done</button>
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </>
  );
}

function LeadForm({ say, done }: { say: Say; done: () => void }) {
  const [form, setForm] = useState<Record<string, string>>({ business_name: '', contact_name: '', phone: '', email: '', location: '', interested_in: 'Ribdigi ERP', potential_value: '', note: '' });
  const { busy, run } = useAction(say);
  const input = (label: string, key: string, type = 'text') => (
    <label>{label}<input type={type} value={form[key]} required={key === 'business_name'} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} /></label>
  );
  return (
    <form className="hcrm-form" onSubmit={async (e) => {
      e.preventDefault();
      const body = cleaned(form, false);
      if (body.potential_value) body.potential_value = Number(body.potential_value);
      if (await run(() => api(`${CRM}/leads`, post(body)), 'Lead added.')) done();
    }}>
      {input('Business name', 'business_name')}
      {input('Contact person', 'contact_name')}
      {input('Phone', 'phone', 'tel')}
      {input('Email', 'email', 'email')}
      {input('Town or area', 'location')}
      <label>Interested in<select value={form.interested_in} onChange={(e) => setForm((f) => ({ ...f, interested_in: e.target.value }))}>{SERVICES.map((s) => <option key={s}>{s}</option>)}</select></label>
      {input('Estimated value (GHS)', 'potential_value', 'number')}
      <label>Notes<textarea rows={3} value={form.note} onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))} /></label>
      <button type="submit" className="btn-primary" disabled={busy}>Add lead</button>
    </form>
  );
}

function LeadPanel({ lead, say, caps, staff, close }: { lead: Lead; say: Say; caps: string[]; staff: Staff[]; close: () => void }) {
  const [status, setStatus] = useState(lead.status);
  const [owner, setOwner] = useState(lead.assigned_to || '');
  const [note, setNote] = useState('');
  const [due, setDue] = useState('');
  const { busy, run } = useAction(say);
  const sellers = staff.filter((s) => s.capabilities.includes('leads'));
  return (
    <Drawer title={lead.business_name} closeLabel="Close lead" onClose={close} busy={busy}>
      <div className="hcrm-form">
        <p>{lead.reference} · {lead.contact_name || ''} {lead.phone || ''}</p>
        {lead.status === 'converted' ? <p className="muted">Won: recorded as a paying customer in Field marketing.</p> : (
          <>
            <label>Stage
              <select value={status} onChange={(e) => setStatus(e.target.value)}>
                {LEAD_STAGES.filter(([k]) => k !== 'converted').map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <label>Note (needed when closing a lead)<textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} /></label>
            <button type="button" className="btn-primary" disabled={busy || (status === lead.status && !note.trim())} onClick={async () => {
              if (await run(() => api(`${CRM}/leads/${lead.id}/status`, post({ status, note: note.trim() || null })), 'Lead updated.')) close();
            }}>Save stage</button>
            <label>Next follow-up<input type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} /></label>
            <button type="button" disabled={busy || !due} onClick={async () => {
              if (await run(() => api(`${CRM}/follow-ups`, post({ prospect_id: lead.id, due_at: new Date(due).toISOString(), notes: note.trim() || null })), 'Follow-up scheduled.')) close();
            }}>Schedule follow-up</button>
          </>
        )}
        {caps.includes('assign') ? (
          <label>Assigned to
            <select value={owner} disabled={busy} onChange={async (e) => {
              const next = e.target.value;
              if (await run(() => api(`${CRM}/leads/${lead.id}/assign`, post({ assigned_to: next || null })), 'Assigned.')) setOwner(next);
            }}>
              <option value="">Unassigned</option>
              {owner && !sellers.some((s) => s.id === owner) ? <option value={owner}>{lead.assigned_to_name || 'Field marketer'}</option> : null}
              {sellers.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
            </select>
          </label>
        ) : null}
      </div>
    </Drawer>
  );
}
