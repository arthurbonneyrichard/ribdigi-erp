'use client';

import { useCallback, useEffect, useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Drawer, Tag } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { CRM, PRIORITY_WORDS, TICKET_STATUS_WORDS, post, when, type Contact, type Staff, type Ticket } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type Detail = {
  ticket: Ticket & { description: string };
  contact: Contact | null;
  tenant: { company_name?: string; status?: string; industry?: string } | null;
  messages: { id: string; body: string; visibility: string; author?: { full_name?: string } | null; created_at: string }[];
};

export function TicketForm({ say, contactId, conversationId, description = '', done }: { say: Say; contactId: string; conversationId?: string; description?: string; done: () => Promise<void> | void }) {
  const categories = useLoad<{ code: string; label: string }[]>(`${CRM}/tickets/categories`, say);
  const [form, setForm] = useState({ subject: '', description, category: 'erp_technical', priority: 'normal', source: conversationId ? 'whatsapp' : 'phone' });
  const { busy, run } = useAction(say);
  const set = (key: string) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));
  return (
    <form
      className="hcrm-form"
      onSubmit={async (e) => {
        e.preventDefault();
        const made = await run(() => api(`${CRM}/tickets`, post({ ...form, contact_id: contactId, conversation_id: conversationId || null })));
        if (made) {
          say('ok', `Ticket ${made.data.reference} created.`);
          await done();
        }
      }}
    >
      <label>Subject<input required minLength={2} maxLength={200} value={form.subject} onChange={set('subject')} /></label>
      <label>What happened<textarea required minLength={2} maxLength={8000} rows={6} value={form.description} onChange={set('description')} /></label>
      <label>Category<select value={form.category} onChange={set('category')}>{(categories.data || []).map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}</select></label>
      <label>Priority<select value={form.priority} onChange={set('priority')}>{Object.entries(PRIORITY_WORDS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label>Came in by<select value={form.source} onChange={set('source')}>{[['whatsapp', 'WhatsApp'], ['phone', 'Phone'], ['email', 'Email'], ['website', 'Website'], ['staff', 'Noticed by staff']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <button type="submit" className="btn-primary" disabled={busy}>Create ticket</button>
    </form>
  );
}

export function Tickets({ say, caps, staff, initial, initialView, go }: { say: Say; caps: string[]; staff: Staff[]; initial: string; initialView?: string; go: (next: Record<string, string>) => void }) {
  const [view, setView] = useState(initialView || 'open');
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(initial);
  const [limit, setLimit] = useState(50);
  const params = new URLSearchParams({ view, limit: String(limit) });
  if (q.trim()) params.set('q', q.trim());
  const list = useLoad<{ total: number; items: Ticket[] }>(`${CRM}/tickets?${params}`, say);

  return (
    <>
      <div className="hcrm-toolbar">
        <select value={view} onChange={(e) => setView(e.target.value)} aria-label="Ticket view">
          {[['open', 'Open tickets'], ['mine', 'Assigned to me'], ['unassigned', 'Unassigned'], ['overdue', 'Overdue'], ['critical', 'Critical'], ['done', 'Resolved and closed'], ['all', 'All tickets']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search reference or subject" aria-label="Search tickets" />
        <span className="muted">New tickets start from a customer or a WhatsApp chat.</span>
      </div>
      {!list.data ? <p className="muted">Loading…</p> : null}
      {list.data && !list.data.items.length ? <EmptyState title="No tickets here" /> : null}
      {list.data?.items.length ? (
        <div className="plat-table-wrap">
          <table className="table">
            <thead><tr><th>Reference</th><th>Customer</th><th>Subject</th><th>Priority</th><th>Status</th><th>Technician</th><th>Resolve by</th></tr></thead>
            <tbody>
              {list.data.items.map((t) => (
                <tr key={t.id}>
                  <td><button type="button" onClick={() => setOpen(t.id)}>{t.reference}</button></td>
                  <td>{t.customer || '—'}</td>
                  <td>{t.subject}<br /><small className="muted">{t.category_label}</small></td>
                  <td>{PRIORITY_WORDS[t.priority]}</td>
                  <td>{TICKET_STATUS_WORDS[t.status]} {t.escalated ? <Tag tone="warn">Escalated</Tag> : null}</td>
                  <td>{t.assignee || '—'}</td>
                  <td>{when(t.resolution_due_at)} {t.overdue ? <Tag tone="bad">Overdue</Tag> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {list.data && list.data.total > list.data.items.length && limit < 100 ? <button type="button" onClick={() => setLimit(100)}>Show more</button> : null}
      {open ? <TicketPanel id={open} say={say} caps={caps} staff={staff} go={go} close={() => { setOpen(''); void list.reload(); }} /> : null}
    </>
  );
}

function TicketPanel({ id, say, caps, staff, go, close }: { id: string; say: Say; caps: string[]; staff: Staff[]; go: (next: Record<string, string>) => void; close: () => void }) {
  const detail = useLoad<Detail>(`${CRM}/tickets/${id}`, say);
  const [text, setText] = useState('');
  const { busy, run } = useAction(say);
  const t = detail.data?.ticket;
  const reload = detail.reload;
  const act = useCallback(async (path: string, body: unknown, method: 'POST' | 'PATCH', message: string) => {
    const ok = await run(() => api(`${CRM}/tickets/${id}${path}`, post(body, method)), message);
    if (ok) await reload();
    return ok;
  }, [id, run, reload]);
  useEffect(() => setText(''), [id]);
  const technicians = staff.filter((s) => s.capabilities.includes('tickets'));

  return (
    <Drawer title={t ? `${t.reference} · ${t.subject}` : 'Ticket'} closeLabel="Close ticket" onClose={close} busy={busy}>
      {!detail.data || !t ? <p className="muted">Loading…</p> : (
        <div className="hcrm-form">
          <p>
            {detail.data.contact ? (
              <>
                <strong>{detail.data.contact.business_name || detail.data.contact.name}</strong> · {detail.data.contact.name} · {detail.data.contact.phone || detail.data.contact.email}
                {t.contact_id && caps.includes('contacts') ? <> <button type="button" onClick={() => go({ tab: 'contacts', contact: t.contact_id! })}>Open customer</button></> : null}
              </>
            ) : (
              <><strong>{detail.data.tenant?.company_name || t.customer}</strong> · raised inside the ERP</>
            )}
          </p>
          <p className="hcrm-pre">{t.description}</p>
          <p className="muted">
            Reply due {when(t.response_due_at)}{t.first_response_at ? ` (replied ${when(t.first_response_at)})` : ''} · Resolve by {when(t.resolution_due_at)}
            {t.overdue ? ' · Overdue' : ''}
          </p>
          <label>Status
            <select value={t.status} disabled={busy} onChange={(e) => void act('', { status: e.target.value }, 'PATCH', 'Status changed.')}>
              {Object.entries(TICKET_STATUS_WORDS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <label>Priority
            <select value={t.priority} disabled={busy} onChange={(e) => void act('', { priority: e.target.value }, 'PATCH', 'Priority changed.')}>
              {Object.entries(PRIORITY_WORDS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <label>Technician
            <select value={t.assignee_user_id || ''} disabled={busy} onChange={(e) => void act('', { assignee_user_id: e.target.value || null }, 'PATCH', 'Assigned.')}>
              <option value="">Unassigned</option>
              {technicians.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
            </select>
          </label>
          {t.status === 'resolved' || t.status === 'closed' ? (
            <label>Customer's satisfaction (recorded by staff)
              <select value={t.satisfaction_rating || ''} disabled={busy} onChange={(e) => e.target.value && void act('', { satisfaction_rating: Number(e.target.value) }, 'PATCH', 'Rating recorded.')}>
                <option value="">Not recorded</option>
                {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} of 5</option>)}
              </select>
            </label>
          ) : null}
          <h4>Updates</h4>
          {!detail.data.messages.length ? <p className="muted">Nothing yet.</p> : null}
          <ul className="hcrm-mini">
            {detail.data.messages.map((m) => (
              <li key={m.id} className={m.visibility === 'internal' ? 'is-internal' : undefined}>
                <small>{m.author?.full_name || 'Staff'} · {when(m.created_at)}{m.visibility === 'internal' ? ' · internal' : ''}</small>
                <p className="hcrm-pre">{m.body}</p>
              </li>
            ))}
          </ul>
          <label>Write an update<textarea rows={4} maxLength={8000} value={text} onChange={(e) => setText(e.target.value)} /></label>
          <p className="muted">
            {t.source === 'erp' ? 'A reply is shown to the company in their Support page.' : 'A reply is recorded on the ticket. It is not sent on WhatsApp; use the inbox for that.'}
          </p>
          <div className="hcrm-actions">
            <button type="button" className="btn-primary" disabled={busy || text.trim().length < 2} onClick={async () => { if (await act('/replies', { body: text.trim() }, 'POST', 'Reply recorded.')) setText(''); }}>Reply</button>
            <button type="button" disabled={busy || text.trim().length < 2} onClick={async () => { if (await act('/notes', { body: text.trim() }, 'POST', 'Note added.')) setText(''); }}>Internal note</button>
            <button type="button" disabled={busy || text.trim().length < 2 || t.status === 'resolved' || t.status === 'closed'} onClick={async () => { if (await act('/escalate', { body: text.trim() }, 'POST', 'Escalated to supervisors.')) setText(''); }}>Escalate with this reason</button>
          </div>
        </div>
      )}
    </Drawer>
  );
}
