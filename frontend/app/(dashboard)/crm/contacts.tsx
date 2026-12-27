'use client';

import { useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Drawer, Tag } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { CATEGORY_WORDS, CRM, SOURCE_WORDS, TICKET_STATUS_WORDS, cleaned, post, when, type Contact, type Conversation, type Staff, type Ticket } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';
import { TicketForm } from './tickets';

const SOURCES = ['phone', 'whatsapp', 'website', 'instagram', 'tiktok', 'facebook', 'field', 'referral', 'visit', 'email', 'other'];

type Full = Contact & { conversations: Conversation[]; tickets: Ticket[] };
type Props = { say: Say; caps: string[]; staff: Staff[]; initial: string; go: (next: Record<string, string>) => void };

export function Contacts({ say, caps, staff, initial, go }: Props) {
  const [q, setQ] = useState('');
  const [category, setCategory] = useState('');
  const [open, setOpen] = useState(initial);
  const [offset, setOffset] = useState(0);
  const params = new URLSearchParams({ limit: '50', offset: String(offset) });
  if (q.trim()) params.set('q', q.trim());
  if (category) params.set('category', category);
  const list = useLoad<{ total: number; items: Contact[] }>(`${CRM}/contacts?${params}`, say);
  const close = () => { setOpen(''); void list.reload(); };

  return (
    <>
      <div className="hcrm-toolbar">
        <input value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} placeholder="Search name, business, number or email" aria-label="Search customers" />
        <select value={category} onChange={(e) => { setCategory(e.target.value); setOffset(0); }} aria-label="Customer category">
          <option value="">Everyone</option>
          {Object.entries(CATEGORY_WORDS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button type="button" className="btn-primary" onClick={() => setOpen('new')}>Add customer</button>
      </div>
      {!list.data ? <p className="muted">Loading…</p> : null}
      {list.data && !list.data.items.length ? <EmptyState title="No customers match" /> : null}
      {list.data?.items.length ? (
        <div className="plat-table-wrap">
          <table className="table">
            <thead><tr><th>Name</th><th>Business</th><th>Phone</th><th>Category</th><th>How they found us</th><th>Last contact</th></tr></thead>
            <tbody>
              {list.data.items.map((c) => (
                <tr key={c.id}>
                  <td><button type="button" onClick={() => setOpen(c.id)}>{c.name}</button></td>
                  <td>{c.business_name || '—'}</td>
                  <td>{c.phone || '—'}</td>
                  <td>{CATEGORY_WORDS[c.category]} {c.opted_out ? <Tag tone="bad">No marketing</Tag> : null}</td>
                  <td>{SOURCE_WORDS[c.source] || c.source}</td>
                  <td>{when(c.last_contact_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {list.data && list.data.total > 50 ? (
        <div className="hcrm-toolbar">
          <button type="button" disabled={!offset} onClick={() => setOffset(offset - 50)}>Previous</button>
          <span className="muted">{offset + 1}–{offset + list.data.items.length} of {list.data.total}</span>
          <button type="button" disabled={offset + 50 >= list.data.total} onClick={() => setOffset(offset + 50)}>Next</button>
        </div>
      ) : null}
      {open === 'new' ? (
        <Drawer title="Add customer" closeLabel="Close new customer" onClose={close}>
          <ContactForm say={say} staff={staff} done={close} />
        </Drawer>
      ) : open ? (
        <Record key={open} id={open} say={say} caps={caps} staff={staff} go={go} close={close} openOther={setOpen} />
      ) : null}
    </>
  );
}

function ContactForm({ say, staff, contact, done }: { say: Say; staff: Staff[]; contact?: Contact; done: () => void }) {
  const [form, setForm] = useState<Record<string, string>>({
    name: contact?.name || '', business_name: contact?.business_name || '', phone: contact?.phone || '', alt_phone: contact?.alt_phone || '',
    email: contact?.email || '', location: contact?.location || '', address: contact?.address || '', industry: contact?.industry || '',
    category: contact?.category || 'prospect', source: contact?.source || 'phone', sales_owner_id: contact?.sales_owner_id || '',
    support_owner_id: contact?.support_owner_id || '', notes: contact?.notes || '',
  });
  const [consent, setConsent] = useState(contact?.marketing_consent || false);
  const { busy, run } = useAction(say);
  const input = (label: string, key: string, type = 'text') => (
    <label>{label}<input type={type} value={form[key]} required={key === 'name'} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} /></label>
  );
  const choose = (label: string, key: string, options: [string, string][]) => (
    <label>{label}
      <select value={form[key]} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
  const people = (cap: string): [string, string][] => [['', 'Nobody'], ...staff.filter((s) => s.capabilities.includes(cap)).map((s): [string, string] => [s.id, s.full_name])];

  return (
    <form
      className="hcrm-form"
      onSubmit={async (e) => {
        e.preventDefault();
        const body = cleaned(form, !!contact);
        if (consent !== (contact?.marketing_consent || false)) body.marketing_consent = consent;
        const path = contact ? `${CRM}/contacts/${contact.id}` : `${CRM}/contacts`;
        if (await run(() => api(path, post(body, contact ? 'PATCH' : 'POST')), 'Customer saved.')) done();
      }}
    >
      {input('Contact name', 'name')}
      {input('Business name', 'business_name')}
      {input('WhatsApp number (with country code)', 'phone', 'tel')}
      {input('Other phone', 'alt_phone', 'tel')}
      {input('Email', 'email', 'email')}
      {input('Town or area', 'location')}
      {input('Address', 'address')}
      {input('Industry', 'industry')}
      {choose('Category', 'category', Object.entries(CATEGORY_WORDS))}
      {choose('How they found us', 'source', SOURCES.map((s): [string, string] => [s, SOURCE_WORDS[s] || s]))}
      {choose('Salesperson', 'sales_owner_id', people('leads'))}
      {choose('Support representative', 'support_owner_id', people('tickets'))}
      <label>Notes<textarea rows={3} maxLength={4000} value={form.notes} onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))} /></label>
      <label className="hcrm-check"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} /> Agreed to receive marketing on WhatsApp</label>
      <button type="submit" className="btn-primary" disabled={busy}>Save</button>
    </form>
  );
}

function Record({ id, say, caps, staff, go, close, openOther }: { id: string; say: Say; caps: string[]; staff: Staff[]; go: Props['go']; close: () => void; openOther: (id: string) => void }) {
  const record = useLoad<Full>(`${CRM}/contacts/${id}`, say);
  const [mode, setMode] = useState<'view' | 'edit' | 'ticket' | 'merge'>('view');
  const [search, setSearch] = useState('');
  const matches = useLoad<{ items: Contact[] }>(mode === 'merge' && search.trim().length > 1 ? `${CRM}/contacts?limit=8&q=${encodeURIComponent(search.trim())}` : null, say);
  const { busy, run } = useAction(say);
  const c = record.data;
  const back = async () => { setMode('view'); await record.reload(); };

  return (
    <Drawer title={c?.name || 'Customer'} closeLabel="Close customer" onClose={close} busy={busy}>
      {!c ? <p className="muted">Loading…</p> : null}
      {c && mode === 'edit' ? <ContactForm say={say} staff={staff} contact={c} done={() => void back()} /> : null}
      {c && mode === 'ticket' ? <TicketForm say={say} contactId={c.id} done={back} /> : null}
      {c && mode === 'merge' ? (
        <div className="hcrm-form">
          <p>Move this record's conversations and tickets into another one. This cannot be undone.</p>
          <label>Find the record to keep<input value={search} onChange={(e) => setSearch(e.target.value)} /></label>
          {matches.data?.items.filter((x) => x.id !== c.id).map((x) => (
            <button key={x.id} type="button" disabled={busy} onClick={async () => {
              if (!window.confirm(`Merge ${c.name} into ${x.name}? This cannot be undone.`)) return;
              if (await run(() => api(`${CRM}/contacts/${c.id}/merge`, post({ into_id: x.id })), 'Records merged.')) openOther(x.id);
            }}>Keep {x.name} · {x.phone || x.email || x.business_name}</button>
          ))}
          <button type="button" onClick={() => setMode('view')}>Cancel</button>
        </div>
      ) : null}
      {c && mode === 'view' ? (
        <div className="hcrm-form">
          <dl>
            {[['Business', c.business_name], ['Phone', c.phone], ['Other phone', c.alt_phone], ['Email', c.email], ['Town or area', c.location], ['Address', c.address],
              ['Industry', c.industry], ['Category', CATEGORY_WORDS[c.category]], ['How they found us', SOURCE_WORDS[c.source] || c.source], ['Salesperson', c.sales_owner], ['Support representative', c.support_owner],
              ['Marketing', c.opted_out ? 'Opted out' : c.marketing_consent ? 'Agreed' : 'Not asked'], ['Notes', c.notes]]
              .filter(([, v]) => v)
              .map(([l, v]) => <div key={l as string}><dt>{l}</dt><dd>{v}</dd></div>)}
          </dl>
          <div className="hcrm-actions">
            <button type="button" onClick={() => setMode('edit')}>Edit</button>
            {caps.includes('tickets') ? <button type="button" onClick={() => setMode('ticket')}>New ticket</button> : null}
            {caps.includes('assign') ? <button type="button" onClick={() => setMode('merge')}>Merge duplicate</button> : null}
          </div>
          <h4>Conversations</h4>
          {!c.conversations.length ? <p className="muted">No WhatsApp conversation yet.</p> : null}
          <ul className="hcrm-mini hcrm-history">
            {c.conversations.map((x) => <li key={x.id}><button type="button" onClick={() => go({ tab: 'inbox', chat: x.id })}>Open chat</button> <span>{x.last_preview} · {when(x.last_message_at)}</span></li>)}
          </ul>
          {caps.includes('tickets') ? (
            <>
              <h4>Support history</h4>
              {!c.tickets.length ? <p className="muted">No tickets.</p> : null}
              <ul className="hcrm-mini hcrm-history">
                {c.tickets.map((t) => <li key={t.id}><button type="button" onClick={() => go({ tab: 'tickets', ticket: t.id })}>{t.reference}</button> <span>{t.subject} · {TICKET_STATUS_WORDS[t.status]}</span></li>)}
              </ul>
            </>
          ) : null}
        </div>
      ) : null}
    </Drawer>
  );
}
