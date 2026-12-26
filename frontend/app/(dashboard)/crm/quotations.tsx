'use client';

/** Quotations made by the ERP's own quotation engine, sent as a PDF on WhatsApp. */

import { useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Drawer, Tag } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { fetchAttachment } from '../../../lib/attachments';
import { CRM, money, post, sendRef, when, type Contact } from '../../../lib/crm';
import { errorText } from '../../../lib/field';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type Item = { id: string; name: string; sku: string; price: number; currency: string };
type Row = {
  currency: string;
  id: string; number: string; customer: string; status: string; total: number; valid_until: string | null; created_by: string | null;
  created_at: string; sent_at: string | null; delivery: string | null; order_id: string | null; rejection_reason: string | null;
};
type Detail = Row & {
  subtotal: number; tax_amount: number; discount_amount: number; notes: string | null;
  lines: { product: string; quantity: number; unit_price: number; discount: number | null; total: number }[];
};
type DocTemplate = { name: string; language: string; body: string };

const STATUS: Record<string, [string, 'ok' | 'info' | 'warn' | 'bad' | 'none']> = {
  draft: ['Draft', 'none'], sent: ['Sent', 'info'], accepted: ['Accepted', 'ok'], converted: ['Sales order made', 'ok'],
  rejected: ['Rejected', 'bad'], expired: ['Expired', 'warn'],
};
const label = (row: Row) => (row.status === 'sent' && row.delivery === 'read' ? 'Viewed' : STATUS[row.status]?.[0] || row.status);

export function Quotations({ say }: { say: Say }) {
  const [status, setStatus] = useState('');
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState('');
  const list = useLoad<{ items: Row[]; total: number }>(`${CRM}/quotations?limit=100${status ? `&status=${status}` : ''}`, say);
  const rows = list.data?.items;

  return (
    <>
      <div className="hcrm-toolbar">
        <select aria-label="Quotation status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All quotations</option>
          <option value="draft">Draft</option>
          <option value="sent">Sent</option>
          <option value="accepted">Accepted</option>
          <option value="converted">Sales order made</option>
          <option value="rejected">Rejected</option>
          <option value="expired">Expired</option>
        </select>
        <button type="button" className="btn-primary" onClick={() => setAdding(true)}>New quotation</button>
      </div>
      {!rows ? <p className="muted">Loading…</p> : !rows.length ? <EmptyState title="No quotations here" /> : (
        <div className="plat-table-wrap">
          <table className="table">
            <thead><tr><th>Number</th><th>Customer</th><th>Total</th><th>Status</th><th>Valid until</th><th>By</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><button type="button" onClick={() => setOpen(r.id)}>{r.number}</button></td>
                  <td>{r.customer}</td>
                  <td>{money(r.total, r.currency)}</td>
                  <td><Tag tone={STATUS[r.status]?.[1]}>{label(r)}</Tag></td>
                  <td>{r.valid_until ? new Date(r.valid_until).toLocaleDateString() : '—'}</td>
                  <td>{r.created_by || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.data && list.data.total > (rows?.length || 0) ? <p className="muted">Showing the newest {rows?.length} of {list.data.total}.</p> : null}
      {adding ? <NewQuote say={say} close={() => setAdding(false)} done={(id) => { setAdding(false); setOpen(id); void list.reload(); }} /> : null}
      {open ? <QuotePanel key={open} id={open} say={say} close={() => { setOpen(''); void list.reload(); }} /> : null}
    </>
  );
}

type Line = { product_id: string; quantity: string; unit_price: string; tax_rate: string; discount: string };
const blank: Line = { product_id: '', quantity: '1', unit_price: '', tax_rate: '', discount: '' };

function NewQuote({ say, close, done }: { say: Say; close: () => void; done: (id: string) => void }) {
  const [q, setQ] = useState('');
  const [contact, setContact] = useState('');
  const [lines, setLines] = useState<Line[]>([{ ...blank }]);
  const [days, setDays] = useState('14');
  const [terms, setTerms] = useState('');
  const [notes, setNotes] = useState('');
  const [item, setItem] = useState<{ name: string; price: string } | null>(null);
  const contacts = useLoad<{ items: Contact[] }>(`${CRM}/contacts?limit=50${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ''}`, say);
  const items = useLoad<Item[]>(`${CRM}/quote-items`, say);
  const { busy, run } = useAction(say);
  const set = (index: number, key: keyof Line, value: string) => setLines((all) => all.map((line, i) => (i === index ? { ...line, [key]: value } : line)));

  return (
    <Drawer title="New quotation" closeLabel="Close new quotation" onClose={close} busy={busy}>
      <form className="hcrm-form" onSubmit={async (e) => {
        e.preventDefault();
        const body = {
          contact_id: contact,
          valid_days: Number(days),
          payment_terms: terms.trim() || null,
          notes: notes.trim() || null,
          lines: lines.map((l) => ({
            product_id: l.product_id,
            quantity: Number(l.quantity),
            ...(l.unit_price ? { unit_price: Number(l.unit_price) } : {}),
            ...(l.tax_rate ? { tax_rate: Number(l.tax_rate) } : {}),
            discount: Number(l.discount || 0),
          })),
        };
        const result = await run(() => api(`${CRM}/quotations`, post(body)), 'Quotation saved.');
        if (result) done(result.data.id);
      }}>
        <label>Find a customer<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or phone" /></label>
        <label>Customer
          <select required value={contact} onChange={(e) => setContact(e.target.value)}>
            <option value="">Choose…</option>
            {(contacts.data?.items || []).map((c) => <option key={c.id} value={c.id}>{c.business_name ? `${c.business_name} (${c.name})` : c.name}</option>)}
          </select>
        </label>
        {lines.map((line, i) => (
          <fieldset key={i}>
            <legend>Line {i + 1}</legend>
            <label>Service or product
              <select required value={line.product_id} onChange={(e) => set(i, 'product_id', e.target.value)}>
                <option value="">Choose…</option>
                {(items.data || []).map((p) => <option key={p.id} value={p.id}>{p.name} — {money(p.price, p.currency)}</option>)}
              </select>
            </label>
            <div className="hcrm-inline">
              <label>Quantity<input type="number" min="0.01" step="any" required value={line.quantity} onChange={(e) => set(i, 'quantity', e.target.value)} /></label>
              <label>Unit price<input type="number" min="0" step="0.01" value={line.unit_price} onChange={(e) => set(i, 'unit_price', e.target.value)} placeholder="Usual" /></label>
              <label>Tax %<input type="number" min="0" max="100" step="0.01" value={line.tax_rate} onChange={(e) => set(i, 'tax_rate', e.target.value)} placeholder="Usual" /></label>
              <label>Discount<input type="number" min="0" step="0.01" value={line.discount} onChange={(e) => set(i, 'discount', e.target.value)} placeholder="None" /></label>
              {lines.length > 1 ? <button type="button" onClick={() => setLines((all) => all.filter((_, x) => x !== i))}>Remove</button> : null}
            </div>
          </fieldset>
        ))}
        <div className="hcrm-actions">
          <button type="button" onClick={() => setLines((all) => [...all, { ...blank }])}>Add a line</button>
          <button type="button" onClick={() => setItem({ name: '', price: '' })}>New service or product</button>
        </div>
        {item ? (
          <div className="hcrm-inline">
            <input value={item.name} onChange={(e) => setItem({ ...item, name: e.target.value })} aria-label="New item name" placeholder="Name" maxLength={200} />
            <input type="number" min="0" step="0.01" value={item.price} onChange={(e) => setItem({ ...item, price: e.target.value })} aria-label="New item price" placeholder="Price" />
            <button type="button" disabled={busy || item.name.trim().length < 2 || !item.price} onClick={async () => {
              if (await run(() => api(`${CRM}/quote-items`, post({ name: item.name.trim(), price: Number(item.price) })), 'Added.')) { setItem(null); void items.reload(); }
            }}>Add</button>
            <button type="button" onClick={() => setItem(null)}>Cancel</button>
          </div>
        ) : null}
        <label>Valid for (days)<input type="number" min="1" max="365" required value={days} onChange={(e) => setDays(e.target.value)} /></label>
        <label>Payment terms<input value={terms} onChange={(e) => setTerms(e.target.value)} maxLength={300} /></label>
        <label>Notes and description<textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={1000} /></label>
        <button type="submit" className="btn-primary" disabled={busy}>Save quotation</button>
      </form>
    </Drawer>
  );
}

function QuotePanel({ id, say, close }: { id: string; say: Say; close: () => void }) {
  const detail = useLoad<Detail>(`${CRM}/quotations/${id}`, say);
  const templates = useLoad<DocTemplate[]>(`${CRM}/quote-templates`, say);
  const [template, setTemplate] = useState('');
  const [params, setParams] = useState<string[]>([]);
  const [reason, setReason] = useState('');
  const [ref, setRef] = useState(sendRef);
  const { busy, run } = useAction(say);
  const q = detail.data;
  const chosen = (templates.data || []).find((t) => `${t.name}|${t.language}` === template);
  const wanted = chosen ? new Set(chosen.body.match(/\{\{\d+\}\}/g) || []).size : 0;

  async function download() {
    try {
      const file = await fetchAttachment(`${CRM}/quotations/${id}/pdf`);
      const url = URL.createObjectURL(file.blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${q?.number || 'quotation'}.pdf`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (err) {
      say('err', errorText(err, 'Could not get the PDF.'));
    }
  }

  async function send() {
    const body = { client_ref: ref, template_name: chosen?.name || null, template_language: chosen?.language || null, template_params: params.slice(0, wanted) };
    const result = await run(() => api(`${CRM}/quotations/${id}/send`, post(body)));
    if (!result) return;
    setRef(sendRef());
    say(result.data.sent ? 'ok' : 'err', result.data.sent ? 'Sent on WhatsApp.' : result.data.error || 'WhatsApp did not accept it.');
    void detail.reload();
  }

  async function act(path: string, body: unknown, message: string) {
    if (await run(() => api(`${CRM}/quotations/${id}/${path}`, post(body)), message)) await detail.reload();
  }

  return (
    <Drawer title={q?.number || 'Quotation'} closeLabel="Close quotation" onClose={close} busy={busy}>
      {!q ? <p className="muted">Loading…</p> : (
        <div className="hcrm-form">
          <p>{q.customer} · <Tag tone={STATUS[q.status]?.[1]}>{label(q)}</Tag>{q.sent_at ? ` · sent ${when(q.sent_at)}` : ''}</p>
          <div className="plat-table-wrap">
            <table className="table">
              <thead><tr><th>Item</th><th>Qty</th><th>Price</th><th>Discount</th><th>Total</th></tr></thead>
              <tbody>{q.lines.map((l, i) => <tr key={i}><td>{l.product}</td><td>{l.quantity}</td><td>{money(l.unit_price)}</td><td>{l.discount ? money(l.discount) : '—'}</td><td>{money(l.total)}</td></tr>)}</tbody>
            </table>
          </div>
          <p>Subtotal {money(q.subtotal, q.currency)} · Tax {money(q.tax_amount, q.currency)}{q.discount_amount ? ` · Discount ${money(q.discount_amount, q.currency)}` : ''} · <strong>Total {money(q.total, q.currency)}</strong></p>
          {q.notes ? <p className="hcrm-pre">{q.notes}</p> : null}
          <button type="button" onClick={() => void download()}>Download PDF</button>
          {q.status === 'draft' || q.status === 'sent' ? (
            <>
              <label>How to send
                <select value={template} onChange={(e) => { setTemplate(e.target.value); setParams([]); }}>
                  <option value="">Just the PDF (customer wrote in the last 24 hours)</option>
                  {(templates.data || []).map((t) => <option key={`${t.name}|${t.language}`} value={`${t.name}|${t.language}`}>With template “{t.name}” ({t.language})</option>)}
                </select>
              </label>
              {chosen ? <p className="muted">{chosen.body}</p> : null}
              {Array.from({ length: wanted }, (_, i) => (
                <label key={i}>Value {i + 1}<input value={params[i] || ''} onChange={(e) => setParams((all) => Object.assign([...all], { [i]: e.target.value }))} maxLength={200} /></label>
              ))}
              <button type="button" className="btn-primary" disabled={busy || params.slice(0, wanted).filter((p) => p?.trim()).length < wanted} onClick={() => void send()}>Send on WhatsApp</button>
              <div className="hcrm-actions">
                <button type="button" className="btn-ok" disabled={busy} onClick={() => void act('decision', { accept: true }, 'Marked as accepted.')}>Customer accepted</button>
              </div>
              <div className="hcrm-inline">
                <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why it was rejected" aria-label="Rejection reason" maxLength={400} />
                <button type="button" className="btn-danger" disabled={busy || reason.trim().length < 2} onClick={() => void act('decision', { accept: false, reason: reason.trim() }, 'Marked as rejected.')}>Customer rejected</button>
              </div>
            </>
          ) : null}
          {q.status === 'accepted' ? <button type="button" className="btn-ok" disabled={busy} onClick={() => void act('order', {}, 'Sales order created.')}>Make sales order</button> : null}
          {q.status === 'converted' ? <p className="muted">A draft sales order is in Sales, in the Ribdigi House workspace.</p> : null}
          {q.rejection_reason ? <p className="muted">Rejected: {q.rejection_reason}</p> : null}
        </div>
      )}
    </Drawer>
  );
}
