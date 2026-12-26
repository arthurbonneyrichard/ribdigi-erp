'use client';

/** Message templates (reviewed by Meta) and campaigns (approved by a second person). */

import { useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Drawer, Metric, Tabs, Tag } from '../../../components/PlatformUi';
import { api, apiFetch, formatApiError } from '../../../lib/api';
import { CATEGORY_WORDS, CRM, money, post, when, words } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type NumberRow = { id: string; label: string; display_phone: string | null; waba_id: string };
type Template = {
  id: string; waba_id: string; name: string; language: string; category: string; header_format: string | null; header_text: string | null;
  body: string; footer: string | null; examples: string[]; status: string; reason: string | null; editable: boolean;
};
type Segment = { categories?: string[]; industries?: string[]; tags?: string[]; location?: string | null; quiet_days?: number | null; sources?: string[] };
type Campaign = {
  id: string; name: string; category: string; status: string; number_id: string; template_name: string; template_language: string; params: string[];
  segment: Segment; media_name: string | null; scheduled_at: string | null; unit_cost: number | null; last_error: string | null;
  created_by: string | null; approved_by: string | null; recipients: number; queue: Record<string, number>;
};
type Results = Record<'recipients' | 'sent' | 'delivered' | 'read' | 'failed' | 'skipped' | 'replies' | 'opt_outs' | 'leads' | 'sales' | 'sales_value' | 'billable', number> & { cost: number | null };
type Detail = Campaign & { currency: string; results: Results; problems: { name: string; status: string; error: string }[] };
type Preview = { recipients: number; left_out: Record<string, number>; template_category: string; text: string; sample_name: string | null };

const KINDS: [string, string][] = [
  ['erp_promotion', 'ERP promotion'], ['product_announcement', 'Product announcement'], ['service_promotion', 'Service promotion'], ['new_features', 'New features'],
  ['special_offer', 'Special offer'], ['appreciation', 'Customer appreciation'], ['renewal_reminder', 'Renewal reminder'], ['educational', 'Educational'], ['event', 'Event or launch'],
];
const STATUS: Record<string, [string, 'ok' | 'info' | 'warn' | 'bad' | 'none']> = {
  draft: ['Draft', 'none'], pending_approval: ['Waiting for approval', 'warn'], scheduled: ['Scheduled', 'info'], running: ['Sending', 'info'],
  paused: ['Paused', 'warn'], done: ['Finished', 'ok'], cancelled: ['Cancelled', 'bad'],
};
const variables = (text: string) => new Set(text.match(/\{\{\d+\}\}/g) || []).size;
/** A stored time as the value of a date-and-time box, in this device's own time. */
function localTime(value: string | null | undefined): string {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
const list = (value: string) => value.split(',').map((v) => v.trim()).filter(Boolean);

export function Campaigns({ say, caps }: { say: Say; caps: string[] }) {
  const [view, setView] = useState('campaigns');
  const numbers = useLoad<NumberRow[]>(`${CRM}/numbers`, say);
  const templates = useLoad<Template[]>(`${CRM}/templates`, say);
  if (!numbers.data) return <p className="muted">Loading…</p>;
  if (!numbers.data.length) return <EmptyState title="Connect a WhatsApp number first" detail="Campaigns and templates need a connected WhatsApp Business number." />;
  return (
    <>
      <Tabs tabs={[{ key: 'campaigns', label: 'Campaigns' }, { key: 'templates', label: 'Message templates' }]} active={view} onChange={setView} label="Campaign views" />
      {view === 'campaigns'
        ? <CampaignList say={say} caps={caps} numbers={numbers.data} templates={templates.data || []} />
        : <Templates say={say} numbers={numbers.data} templates={templates.data} reload={templates.reload} />}
    </>
  );
}

function CampaignList({ say, caps, numbers, templates }: { say: Say; caps: string[]; numbers: NumberRow[]; templates: Template[] }) {
  const rows = useLoad<Campaign[]>(`${CRM}/campaigns`, say);
  const [open, setOpen] = useState('');
  const [editing, setEditing] = useState<Campaign | 'new' | null>(null);
  return (
    <>
      <div className="hcrm-toolbar">
        <button type="button" className="btn-primary" onClick={() => setEditing('new')}>New campaign</button>
        <button type="button" onClick={() => void rows.reload()}>Refresh</button>
      </div>
      {!rows.data ? <p className="muted">Loading…</p> : !rows.data.length ? <EmptyState title="No campaigns yet" /> : (
        <div className="plat-table-wrap">
          <table className="table">
            <thead><tr><th>Campaign</th><th>Kind</th><th>Status</th><th>People</th><th>When</th><th>By</th></tr></thead>
            <tbody>
              {rows.data.map((c) => (
                <tr key={c.id}>
                  <td><button type="button" onClick={() => setOpen(c.id)}>{c.name}</button></td>
                  <td>{KINDS.find(([k]) => k === c.category)?.[1] || c.category}</td>
                  <td><Tag tone={STATUS[c.status]?.[1]}>{STATUS[c.status]?.[0] || c.status}</Tag></td>
                  <td>{c.recipients || '—'}</td>
                  <td>{when(c.scheduled_at)}</td>
                  <td>{c.created_by || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing ? (
        <CampaignForm say={say} numbers={numbers} templates={templates} campaign={editing === 'new' ? null : editing}
          close={() => setEditing(null)} done={(id) => { setEditing(null); setOpen(id); void rows.reload(); }} />
      ) : null}
      {open ? <CampaignPanel key={open} id={open} say={say} caps={caps} templates={templates} numbers={numbers} edit={(c) => { setOpen(''); setEditing(c); }} close={() => { setOpen(''); void rows.reload(); }} /> : null}
    </>
  );
}

function CampaignForm({ say, numbers, templates, campaign, close, done }: { say: Say; numbers: NumberRow[]; templates: Template[]; campaign: Campaign | null; close: () => void; done: (id: string) => void }) {
  const s = campaign?.segment || {};
  const [form, setForm] = useState({
    name: campaign?.name || '', category: campaign?.category || 'service_promotion', number_id: campaign?.number_id || numbers[0].id,
    template: campaign ? `${campaign.template_name}|${campaign.template_language}` : '', industries: (s.industries || []).join(', '), tags: (s.tags || []).join(', '),
    location: s.location || '', quiet_days: s.quiet_days ? String(s.quiet_days) : '', unit_cost: campaign?.unit_cost != null ? String(campaign.unit_cost) : '',
    scheduled_at: localTime(campaign?.scheduled_at),
  });
  const [categories, setCategories] = useState<string[]>(s.categories || []);
  const [params, setParams] = useState<string[]>(campaign?.params || []);
  const { busy, run } = useAction(say);
  const waba = numbers.find((n) => n.id === form.number_id)?.waba_id;
  const approved = templates.filter((t) => t.status === 'APPROVED' && t.waba_id === waba);
  const chosen = approved.find((t) => `${t.name}|${t.language}` === form.template);
  const wanted = chosen ? variables(chosen.body) : 0;
  const set = (key: keyof typeof form, value: string) => setForm((f) => ({ ...f, [key]: value }));

  return (
    <Drawer title={campaign ? 'Change campaign' : 'New campaign'} closeLabel="Close campaign form" onClose={close} busy={busy}>
      <form className="hcrm-form" onSubmit={async (e) => {
        e.preventDefault();
        if (!chosen) return;
        const body = {
          name: form.name.trim(), category: form.category, number_id: form.number_id, template_name: chosen.name, template_language: chosen.language,
          params: params.slice(0, wanted),
          segment: { categories, industries: list(form.industries), tags: list(form.tags), location: form.location.trim() || null, quiet_days: form.quiet_days ? Number(form.quiet_days) : null },
          scheduled_at: form.scheduled_at ? new Date(form.scheduled_at).toISOString() : null,
          unit_cost: form.unit_cost ? Number(form.unit_cost) : null,
        };
        const result = await run(() => api(campaign ? `${CRM}/campaigns/${campaign.id}` : `${CRM}/campaigns`, post(body, campaign ? 'PUT' : 'POST')), 'Campaign saved.');
        if (result) done(result.data.id);
      }}>
        <label>Name<input required minLength={2} maxLength={120} value={form.name} onChange={(e) => set('name', e.target.value)} /></label>
        <label>Kind<select value={form.category} onChange={(e) => set('category', e.target.value)}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label>Send from<select value={form.number_id} onChange={(e) => set('number_id', e.target.value)}>{numbers.map((n) => <option key={n.id} value={n.id}>{n.label} {n.display_phone}</option>)}</select></label>
        <label>Approved template
          <select required value={form.template} onChange={(e) => { set('template', e.target.value); setParams([]); }}>
            <option value="">Choose…</option>
            {approved.map((t) => <option key={t.id} value={`${t.name}|${t.language}`}>{t.name} ({t.language}, {t.category.toLowerCase()})</option>)}
          </select>
        </label>
        {!approved.length ? <p className="muted">No approved templates for this number. Open “Message templates” and sync.</p> : null}
        {chosen ? <p className="hcrm-pre muted">{chosen.body}</p> : null}
        {Array.from({ length: wanted }, (_, i) => (
          <label key={i}>Value {i + 1} (you may write {'{first_name}'}, {'{name}'} or {'{business_name}'})
            <input required value={params[i] || ''} maxLength={200} onChange={(e) => setParams((all) => Object.assign([...all], { [i]: e.target.value }))} />
          </label>
        ))}
        <fieldset>
          <legend>Who receives it (leave blank for everyone eligible)</legend>
          {Object.entries(CATEGORY_WORDS).map(([key, word]) => (
            <label key={key} className="hcrm-check">
              <input type="checkbox" checked={categories.includes(key)} onChange={(e) => setCategories((all) => (e.target.checked ? [...all, key] : all.filter((c) => c !== key)))} /> {word}
            </label>
          ))}
          <label>Industries (separate with commas)<input value={form.industries} onChange={(e) => set('industries', e.target.value)} /></label>
          <label>Tags (separate with commas)<input value={form.tags} onChange={(e) => set('tags', e.target.value)} /></label>
          <label>Town or area<input value={form.location} onChange={(e) => set('location', e.target.value)} /></label>
          <label>Not contacted for (days)<input type="number" min="1" max="730" value={form.quiet_days} onChange={(e) => set('quiet_days', e.target.value)} /></label>
        </fieldset>
        <label>Send at (blank: as soon as approved)<input type="datetime-local" value={form.scheduled_at} onChange={(e) => set('scheduled_at', e.target.value)} /></label>
        <label>Meta’s price per message, if you know it<input type="number" min="0" step="0.0001" value={form.unit_cost} onChange={(e) => set('unit_cost', e.target.value)} /></label>
        <button type="submit" className="btn-primary" disabled={busy || !chosen}>Save draft</button>
      </form>
    </Drawer>
  );
}

function CampaignPanel({ id, say, caps, templates, numbers, edit, close }: { id: string; say: Say; caps: string[]; templates: Template[]; numbers: NumberRow[]; edit: (c: Campaign) => void; close: () => void }) {
  const detail = useLoad<Detail>(`${CRM}/campaigns/${id}`, say);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [reason, setReason] = useState('');
  const { busy, run } = useAction(say);
  const c = detail.data;
  const waba = numbers.find((n) => n.id === c?.number_id)?.waba_id;
  const header = templates.find((t) => t.waba_id === waba && t.name === c?.template_name && t.language === c?.template_language)?.header_format;
  const needsFile = header === 'IMAGE' || header === 'VIDEO' || header === 'DOCUMENT';

  async function act(path: string, body: unknown, message: string) {
    if (await run(() => api(`${CRM}/campaigns/${id}/${path}`, post(body)), message)) { setPreview(null); await detail.reload(); }
  }
  async function upload(file: File) {
    const form = new FormData();
    form.set('file', file);
    await run(async () => {
      const res = await apiFetch(`${CRM}/campaigns/${id}/media`, { method: 'POST', body: form });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(formatApiError(body, res.status));
      return body;
    }, 'File attached.');
    await detail.reload();
  }

  const r = c?.results;
  return (
    <Drawer title={c?.name || 'Campaign'} closeLabel="Close campaign" onClose={close} busy={busy}>
      {!c || !r ? <p className="muted">Loading…</p> : (
        <div className="hcrm-form">
          <p><Tag tone={STATUS[c.status]?.[1]}>{STATUS[c.status]?.[0] || c.status}</Tag> · {c.template_name} ({c.template_language}){c.approved_by ? ` · approved by ${c.approved_by}` : ''}</p>
          {c.last_error ? <p className="erp-banner err">{c.last_error}</p> : null}
          {c.status === 'draft' && needsFile ? (
            <label>{c.media_name ? `Attached: ${c.media_name}. Choose another` : `Attach the ${header?.toLowerCase()} this template shows`}
              <input type="file" accept={header === 'IMAGE' ? 'image/jpeg,image/png' : header === 'VIDEO' ? 'video/mp4' : 'application/pdf'} onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
            </label>
          ) : null}
          <button type="button" disabled={busy} onClick={async () => { const res = await run(() => api(`${CRM}/campaigns/${id}/preview`)); if (res) setPreview(res.data); }}>Preview</button>
          {preview ? (
            <div>
              <p className="hcrm-pre">{preview.text}</p>
              <p className="muted">
                {preview.recipients} people{preview.sample_name ? ` (shown for ${preview.sample_name})` : ''}. Left out: {preview.left_out.opted_out} opted out, {preview.left_out.no_consent} without consent, {preview.left_out.no_phone} without a phone.
              </p>
            </div>
          ) : null}
          <div className="hcrm-actions">
            {c.status === 'draft' ? <><button type="button" onClick={() => edit(c)}>Change</button><button type="button" className="btn-primary" disabled={busy} onClick={() => void act('submit', {}, 'Sent for approval.')}>Submit for approval</button></> : null}
            {c.status === 'pending_approval' && caps.includes('approve') ? <button type="button" className="btn-ok" disabled={busy} onClick={() => void act('decision', { approve: true }, 'Approved.')}>Approve</button> : null}
            {c.status === 'scheduled' || c.status === 'running' ? <button type="button" disabled={busy} onClick={() => void act('control?action=pause', {}, 'Paused.')}>Pause</button> : null}
            {c.status === 'paused' ? <button type="button" className="btn-ok" disabled={busy} onClick={() => void act('control?action=resume', {}, 'Resumed.')}>Resume</button> : null}
            {c.status !== 'done' && c.status !== 'cancelled' ? <button type="button" className="btn-danger" disabled={busy} onClick={() => void act('control?action=cancel', {}, 'Cancelled.')}>Cancel campaign</button> : null}
          </div>
          {c.status === 'pending_approval' && caps.includes('approve') ? (
            <div className="hcrm-inline">
              <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="What to change" aria-label="Reason for sending back" maxLength={300} />
              <button type="button" disabled={busy || reason.trim().length < 2} onClick={() => void act('decision', { approve: false, reason: reason.trim() }, 'Sent back.')}>Send back</button>
            </div>
          ) : null}
          <div className="hcrm-metrics">
            <Metric label="People" value={r.recipients} note={`${r.skipped} left out`} />
            <Metric label="Sent" value={r.sent} note={`${r.failed} failed`} />
            <Metric label="Delivered" value={r.delivered} />
            <Metric label="Read" value={r.read} />
            <Metric label="Replied" value={r.replies} note="within 7 days" />
            <Metric label="Opted out" value={r.opt_outs} note="within 7 days" />
            <Metric label="New leads" value={r.leads} note="within 30 days" />
            <Metric label="Accepted quotations" value={r.sales} note={money(r.sales_value, c.currency)} />
            <Metric label="Cost" value={r.cost == null ? '—' : r.cost.toLocaleString()} note={`${r.billable} billable messages, in the currency of the price you typed`} />
          </div>
          {c.problems.length ? <ul className="hcrm-mini">{c.problems.map((p, i) => <li key={i}>{p.name}: {p.error}</li>)}</ul> : null}
        </div>
      )}
    </Drawer>
  );
}

function Templates({ say, numbers, templates, reload }: { say: Say; numbers: NumberRow[]; templates: Template[] | null; reload: () => Promise<void> }) {
  const [number, setNumber] = useState(numbers[0].id);
  const [editing, setEditing] = useState<Template | 'new' | null>(null);
  const { busy, run } = useAction(say);
  const waba = numbers.find((n) => n.id === number)?.waba_id;
  const rows = templates?.filter((t) => t.waba_id === waba);

  async function act(work: () => Promise<unknown>, message: string) {
    if (await run(work, message)) await reload();
  }

  return (
    <>
      <div className="hcrm-toolbar">
        <select aria-label="WhatsApp number" value={number} onChange={(e) => setNumber(e.target.value)}>{numbers.map((n) => <option key={n.id} value={n.id}>{n.label}</option>)}</select>
        <button type="button" disabled={busy} onClick={() => void act(() => api(`${CRM}/templates/sync`, post({ number_id: number })), 'Up to date with WhatsApp.')}>Sync with WhatsApp</button>
        <button type="button" className="btn-primary" onClick={() => setEditing('new')}>New template</button>
      </div>
      {!rows ? <p className="muted">Loading…</p> : !rows.length ? <EmptyState title="No templates yet" /> : (
        <ul className="hcrm-mini">
          {rows.map((t) => (
            <li key={t.id}>
              <strong>{t.name}</strong> ({t.language}, {t.category.toLowerCase()}) <Tag tone={t.status === 'APPROVED' ? 'ok' : t.status === 'REJECTED' ? 'bad' : t.status === 'DRAFT' ? 'none' : 'warn'}>{words(t.status)}</Tag>
              {t.header_text ? <p><strong>{t.header_text}</strong></p> : t.header_format && t.header_format !== 'TEXT' ? <p className="muted">Shows a {t.header_format.toLowerCase()}</p> : null}
              <p className="hcrm-pre">{t.body}</p>
              {t.footer ? <small>{t.footer}</small> : null}
              {t.reason ? <p className="muted">Meta’s reason: {t.reason}</p> : null}
              {t.editable ? (
                <div className="hcrm-actions">
                  <button type="button" onClick={() => setEditing(t)}>Change</button>
                  <button type="button" className="btn-primary" disabled={busy} onClick={() => void act(() => api(`${CRM}/templates/${t.id}/submit`, post({ number_id: number })), 'Sent to Meta for review.')}>Submit to Meta</button>
                  <button type="button" className="btn-danger" disabled={busy} onClick={() => void act(() => api(`${CRM}/templates/${t.id}`, { method: 'DELETE' }), 'Deleted.')}>Delete draft</button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {editing ? <TemplateForm say={say} number={number} template={editing === 'new' ? null : editing} close={() => setEditing(null)} done={() => { setEditing(null); void reload(); }} /> : null}
    </>
  );
}

function TemplateForm({ say, number, template, close, done }: { say: Say; number: string; template: Template | null; close: () => void; done: () => void }) {
  const [form, setForm] = useState({
    name: template?.name || '', language: template?.language || 'en', category: template?.category || 'UTILITY', header_text: template?.header_text || '',
    body: template?.body || '', footer: template?.footer || '',
  });
  const [examples, setExamples] = useState<string[]>(template?.examples || []);
  const { busy, run } = useAction(say);
  const wanted = variables(form.body);
  const set = (key: keyof typeof form, value: string) => setForm((f) => ({ ...f, [key]: value }));
  return (
    <Drawer title={template ? 'Change template' : 'New template'} closeLabel="Close template" onClose={close} busy={busy}>
      <form className="hcrm-form" onSubmit={async (e) => {
        e.preventDefault();
        const body = { ...form, number_id: number, header_text: form.header_text.trim() || null, footer: form.footer.trim() || null, examples: examples.slice(0, wanted) };
        if (await run(() => api(template ? `${CRM}/templates/${template.id}` : `${CRM}/templates`, post(body, template ? 'PUT' : 'POST')), 'Draft saved.')) done();
      }}>
        <label>Name (small letters, numbers, underscores)<input required pattern="[a-z0-9_]+" maxLength={120} value={form.name} onChange={(e) => set('name', e.target.value)} /></label>
        <label>Language code<input required value={form.language} onChange={(e) => set('language', e.target.value)} maxLength={8} /></label>
        <label>Category<select value={form.category} onChange={(e) => set('category', e.target.value)}><option value="UTILITY">Utility (about something the customer did)</option><option value="MARKETING">Marketing</option></select></label>
        <label>Heading (optional)<input value={form.header_text} onChange={(e) => set('header_text', e.target.value)} maxLength={60} /></label>
        <label>Message. Write values as {'{{1}}'}, {'{{2}}'}<textarea rows={5} required maxLength={1024} value={form.body} onChange={(e) => set('body', e.target.value)} /></label>
        {Array.from({ length: wanted }, (_, i) => (
          <label key={i}>Example for {`{{${i + 1}}}`}<input required maxLength={200} value={examples[i] || ''} onChange={(e) => setExamples((all) => Object.assign([...all], { [i]: e.target.value }))} /></label>
        ))}
        <label>Footer (optional)<input value={form.footer} onChange={(e) => set('footer', e.target.value)} maxLength={60} /></label>
        <p className="muted">A template with a picture or document at the top is made in WhatsApp Manager; “Sync with WhatsApp” brings it here.</p>
        <button type="submit" className="btn-primary" disabled={busy}>Save draft</button>
      </form>
    </Drawer>
  );
}
