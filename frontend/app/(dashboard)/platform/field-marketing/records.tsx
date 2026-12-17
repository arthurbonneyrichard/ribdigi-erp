'use client';

/** Attendance, prospects and leads (assign, transfer, convert), visit history and daily reports. */

import { useEffect, useState } from 'react';
import FormModal from '../../../../components/FormModal';
import { Drawer, Tag } from '../../../../components/PlatformUi';
import { downloadAttachment } from '../../../../lib/attachments';
import {
  ERP_CHOICES, INDUSTRIES, LEVELS, STATUSES, clock, dayWords, filled, flagWords, hoursMinutes, localToIso, mapLink, money, reportWords, statusTone, todayLocal, when, wordFor,
} from '../../../../lib/field';
import { eventWords } from '../../../field/leads';
import { TOTAL_WORDS } from '../../../field/more';
import { BASE, Field, Filters, MarketerPick, Panel, Table, post, useAction, useLoad, useRange, type Marketer, type Say } from './shared';

export function Attendance({ say, marketers }: { say: Say; marketers: Marketer[] }) {
  const range = useRange(7);
  const [who, setWho] = useState('');
  const rows = useLoad<any[]>(`${BASE}/attendance?${range.query}${who ? `&user_id=${who}` : ''}`, say);
  const tasks = useLoad<any[]>(`${BASE}/tasks?status=open`, say);
  return (
    <>
      <Filters>{range.fields}<MarketerPick marketers={marketers} value={who} onChange={setWho} /></Filters>
      <Panel title="Attendance">
        <Table head={['Marketer', 'Day', 'In', 'Out', 'Length', 'Check-in position', 'Noted']} empty="No attendance in this period"
          rows={rows.data ? rows.data.map((a) => ({ key: a.id, cells: [a.name, dayWords(a.work_date), clock(a.checked_in_at), a.checked_out_at ? `${clock(a.checked_out_at)}${a.closed_by === 'system' ? ' (automatic)' : a.closed_by === 'admin' ? ' (admin)' : ''}` : 'On duty', hoursMinutes(a.minutes),
            a.in_location ? <a key="m" href={mapLink(a.in_location) as string} target="_blank" rel="noreferrer">Map (±{Math.round(a.in_location.accuracy_m || 0)} m)</a> : '—', a.flags.map(flagWords).join(', ') || '—'] })) : null} />
      </Panel>
      <Panel title="Open follow-ups, demonstrations and meetings">
        <Table head={['Due', 'Type', 'Business', 'Marketer', 'State']} empty="Nothing open"
          rows={tasks.data ? tasks.data.filter((t) => !who || t.assigned_to === who).map((t) => ({ key: t.id, cells: [when(t.due_at), t.kind_label, t.business_name, t.assigned_to_name, <Tag key="s" tone={t.overdue ? 'bad' : 'info'}>{t.overdue ? 'Overdue' : 'Upcoming'}</Tag>] })) : null} />
      </Panel>
    </>
  );
}

export function Visits({ say, marketers }: { say: Say; marketers: Marketer[] }) {
  const range = useRange(7);
  const [who, setWho] = useState('');
  const [flagged, setFlagged] = useState(false);
  const rows = useLoad<any[]>(`${BASE}/visits?${range.query}${who ? `&user_id=${who}` : ''}${flagged ? '&flagged=true' : ''}&limit=500`, say);
  return (
    <>
      <Filters>
        {range.fields}
        <MarketerPick marketers={marketers} value={who} onChange={setWho} />
        <label className="fmk-inline"><input type="checkbox" checked={flagged} onChange={(e) => setFlagged(e.target.checked)} /> Only doubtful locations</label>
      </Filters>
      <Panel title="Visit history">
        <Table head={['Marketer', 'Business', 'Arrived', 'Length', 'Distance from pin', 'Outcome and notes', 'Location']} empty="No visits in this period"
          rows={rows.data ? rows.data.map((v) => ({ key: v.id, cells: [v.name, v.business_name, when(v.checked_in_at), v.checked_out_at ? hoursMinutes(v.duration_minutes) : 'In progress', v.distance_m == null ? '—' : `${v.distance_m} m`,
            <span key="o">{v.outcome_label || '—'}<span className="plat-small">{v.notes}</span></span>,
            <span key="l">{v.needs_review ? <Tag tone="warn">Check this</Tag> : v.in_location ? <Tag tone="ok">Consistent</Tag> : <Tag>—</Tag>}{v.in_location ? <a className="plat-small" href={mapLink(v.in_location) as string} target="_blank" rel="noreferrer">Map (±{Math.round(v.in_location.accuracy_m || 0)} m)</a> : null}<span className="plat-small">{v.flags.map(flagWords).join(', ')}</span></span>] })) : null} />
        <p className="plat-hint">A position supports a visit but does not prove it, and a poor signal does not disprove it. Confirm anything doubtful with the business.</p>
      </Panel>
    </>
  );
}

function ConvertForm({ lead, marketers, say, close, saved }: { lead: any; marketers: Marketer[]; say: Say; close: () => void; saved: (d: any) => void }) {
  const [form, setForm] = useState<Record<string, string>>({
    converted_by: lead.assigned_to || lead.registered_by || '', converted_on: todayLocal(), industry: lead.industry && lead.industry !== 'other' ? lead.industry : 'retail',
    package_code: 'starter', billing_interval: 'month', value: '', customer_ref: '', notes: '',
  });
  const [q, setQ] = useState('');
  const companies = useLoad<any[]>(`${BASE}/companies${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`, say);
  const { busy, run } = useAction(say);
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const registrarIsMarketer = marketers.some((p) => p.user_id === form.converted_by);
  async function save() {
    const body = filled({ ...form, converted_by: registrarIsMarketer ? form.converted_by : '' });
    body.value = Number(form.value);
    const res = await run(() => post(`${BASE}/prospects/${lead.id}/convert`, body));
    if (res) { saved(res.data); close(); }
  }
  return (
    <FormModal title={`Record ${lead.business_name} as a paying customer`} onClose={close} dirty busy={busy}
      footer={<button type="button" className="btn-primary" disabled={busy || !(Number(form.value) > 0) || !registrarIsMarketer} onClick={() => void save()}>Record conversion</button>}>
      <p className="plat-note">This records who gets the credit. It does not create a company, change a subscription or pay a commission.</p>
      <div className="plat-form fmk-form">
        <MarketerPick marketers={marketers} value={registrarIsMarketer ? form.converted_by : ''} onChange={(v) => set('converted_by', v)} label="Marketer who converted them" blank="Choose…" />
        <Field label="Conversion date"><input type="date" value={form.converted_on} max={todayLocal()} onChange={(e) => set('converted_on', e.target.value)} /></Field>
        <Field label="Customer industry"><select value={form.industry} onChange={(e) => set('industry', e.target.value)}>{INDUSTRIES.filter(([k]) => k !== 'other').map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field label="Subscription package"><select value={form.package_code} onChange={(e) => set('package_code', e.target.value)}><option value="starter">Starter</option><option value="professional">Professional</option><option value="enterprise">Enterprise</option></select></Field>
        <Field label="Billed"><select value={form.billing_interval} onChange={(e) => set('billing_interval', e.target.value)}><option value="month">Monthly</option><option value="year">Yearly</option></select></Field>
        <Field label="Subscription value per period"><input type="number" min={0} value={form.value} onChange={(e) => set('value', e.target.value)} /></Field>
        <Field label="Find the registered company (optional)" full><input value={q} placeholder="Company name or code" onChange={(e) => setQ(e.target.value)} /></Field>
        <Field label="Registered company" full>
          <select value={form.customer_ref} onChange={(e) => set('customer_ref', e.target.value)}>
            <option value="">Not registered yet (link later)</option>
            {companies.data?.map((c) => <option key={c.id} value={c.id} disabled={c.already_linked}>{c.company_name} ({c.slug}){c.already_linked ? ', already linked' : ''}</option>)}
          </select>
        </Field>
        <Field label="Notes" full><input value={form.notes} maxLength={2000} onChange={(e) => set('notes', e.target.value)} /></Field>
      </div>
    </FormModal>
  );
}

function LeadDrawer({ id, say, marketers, close, changed }: { id: string; say: Say; marketers: Marketer[]; close: () => void; changed: () => void }) {
  const loaded = useLoad<any>(`${BASE}/prospects/${id}`, say);
  const [lead, setLead] = useState<any>(null);
  const [to, setTo] = useState('');
  useEffect(() => { if (loaded.data) setLead(loaded.data); }, [loaded.data]);
  useEffect(() => { setTo(lead?.assigned_to || ''); }, [lead?.assigned_to]);
  const [reason, setReason] = useState('');
  const [status, setStatus] = useState('');
  const [note, setNote] = useState('');
  const [due, setDue] = useState('');
  const [kind, setKind] = useState('follow_up');
  const [linkRef, setLinkRef] = useState('');
  const [converting, setConverting] = useState(false);
  const { busy, run } = useAction(say);
  const refresh = () => { void loaded.reload(); changed(); };

  return (
    <>
      <Drawer title={lead?.business_name || 'Lead'} subtitle={lead ? `${lead.reference} · ${lead.assigned_to_name || 'Unassigned'}` : ''} badge={lead ? <Tag tone={statusTone(lead.status)}>{lead.status_label}</Tag> : null} closeLabel="Close lead" onClose={close} busy={busy}>
        {!lead ? <p className="muted">Loading…</p> : (
          <>
            <Table head={['Field', 'Value']} empty="" rows={[
              ['Contact', [lead.contact_name, lead.contact_position].filter(Boolean).join(', ')], ['Phone', [lead.phone, lead.whatsapp !== lead.phone ? lead.whatsapp : null, lead.alt_phone].filter(Boolean).join(', ')], ['Email', lead.email],
              ['Address', [lead.physical_address, lead.location, lead.district, lead.region, lead.digital_address].filter(Boolean).join(', ')],
              ['Map', mapLink(lead.coordinates) ? <a key="m" href={mapLink(lead.coordinates) as string} target="_blank" rel="noreferrer">Open</a> : null],
              ['Industry and size', [wordFor(INDUSTRIES, lead.industry), lead.category, lead.business_size, lead.branch_count ? `${lead.branch_count} branches` : null].filter(Boolean).join(', ')],
              ['Interested in', [wordFor(ERP_CHOICES, lead.erp_interest), lead.interested_in].filter(Boolean).join('. ')], ['Uses now', lead.current_software], ['Challenges', lead.challenges], ['Requirements', lead.requirements],
              ['Priority and potential', [wordFor(LEVELS, lead.priority), wordFor(LEVELS, lead.potential), lead.potential_value != null ? money(lead.potential_value) : null].filter(Boolean).join(', ')],
              ['Website and social', [lead.website, lead.social_links].filter(Boolean).join(' · ')], ['Registered', `${when(lead.created_at)} by ${lead.registered_by_name}`], ['Last interaction', when(lead.last_interaction_at)], ['Next follow-up', when(lead.next_follow_up_at)],
            ].map(([k, v]) => ({ key: String(k), cells: [k, v || '—'] }))} />

            <h3>Assign or transfer</h3>
            <div className="plat-form fmk-form">
              <MarketerPick marketers={marketers} value={to} onChange={setTo} label="To" blank="No one (unassign)" activeOnly />
              <Field label="Reason (kept in history)"><input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></Field>
              <div className="plat-form-actions"><button type="button" disabled={busy || reason.trim().length < 2 || (to || null) === lead.assigned_to} onClick={async () => { if (await run(() => post(`${BASE}/prospects/assign`, { prospect_ids: [id], to_user_id: to || null, reason: reason.trim() }))) { setReason(''); refresh(); } }}>Move lead</button></div>
            </div>

            <h3>Conversion</h3>
            {lead.conversion ? (
              <>
                <p>Converted {lead.conversion.converted_on} by <strong>{lead.conversion.converted_by_name}</strong>; registered by <strong>{lead.conversion.registered_by_name}</strong>. {wordFor(INDUSTRIES, lead.conversion.industry)}, {lead.conversion.package_code}, {money(lead.conversion.value, lead.conversion.currency)} per {lead.conversion.billing_interval}. Company: {lead.conversion.customer_name ? `${lead.conversion.customer_name} (${lead.conversion.customer_slug})` : 'not linked yet'}.</p>
                <div className="plat-form-actions">
                  <input aria-label="Company code to link" placeholder="Company code" value={linkRef} onChange={(e) => setLinkRef(e.target.value)} />
                  <button type="button" disabled={busy || linkRef.trim().length < 2} onClick={async () => { const res = await run(() => post(`${BASE}/prospects/${id}/convert/link`, { customer_ref: linkRef.trim() })); if (res) { setLinkRef(''); setLead(res.data); changed(); } }}>Link company</button>
                  <button type="button" className="btn-danger" disabled={busy} onClick={async () => { const why = window.prompt('Why remove this conversion?'); if (!why || why.trim().length < 2) return; const res = await run(() => post(`${BASE}/prospects/${id}/convert/remove`, { reason: why.trim() })); if (res) { setLead(res.data); changed(); } }}>Remove conversion</button>
                </div>
              </>
            ) : (
              <div className="plat-form-actions"><button type="button" className="btn-ok" onClick={() => setConverting(true)}>Record as paying customer</button></div>
            )}

            {lead.status !== 'converted' ? (
              <>
                <h3>Status, note and next step</h3>
                <div className="plat-form fmk-form">
                  <Field label="Status"><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">No change</option>{STATUSES.filter(([k]) => k !== 'converted').map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
                  <Field label="Note"><input value={note} maxLength={4000} onChange={(e) => setNote(e.target.value)} /></Field>
                  <div className="plat-form-actions"><button type="button" disabled={busy || (!status && note.trim().length < 2)} onClick={async () => {
                    const ok = await run(() => status ? post(`${BASE}/prospects/${id}/status`, filled({ status, note: note.trim() })) : post(`${BASE}/prospects/${id}/interactions`, { kind: 'note', body: note.trim(), important: true }));
                    if (ok) { setStatus(''); setNote(''); refresh(); }
                  }}>{status ? 'Update status' : 'Send note to marketer'}</button></div>
                  <Field label="Schedule"><select value={kind} onChange={(e) => setKind(e.target.value)}><option value="follow_up">Follow-up</option><option value="demo">Demonstration</option><option value="meeting">Meeting</option></select></Field>
                  <Field label="Date and time"><input type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
                  <div className="plat-form-actions"><button type="button" disabled={busy || !due || !lead.assigned_to} onClick={async () => { if (await run(() => post(`${BASE}/tasks`, { prospect_id: id, kind, due_at: localToIso(due) }))) { setDue(''); refresh(); } }}>Schedule</button></div>
                </div>
              </>
            ) : null}

            <h3>Follow-ups</h3>
            <Table head={['Due', 'Type', 'State', 'Notes']} empty="None" rows={lead.tasks.map((t: any) => ({ key: t.id, cells: [when(t.due_at), t.kind_label, t.status, [t.notes, t.outcome].filter(Boolean).join(' → ') || '—'] }))} />
            <h3>Visits</h3>
            <Table head={['Marketer', 'When', 'Outcome', 'Noted']} empty="None" rows={lead.visits.map((v: any) => ({ key: v.id, cells: [v.name, when(v.checked_in_at), v.outcome_label || '—', v.flags.map(flagWords).join(', ') || '—'] }))} />
            <h3>Files</h3>
            <Table head={['File', 'Type', '']} empty="None" rows={lead.attachments.map((f: any) => ({ key: f.id, cells: [f.caption || f.filename, f.kind.replace(/_/g, ' '), <button key="d" type="button" onClick={() => void run(() => downloadAttachment(`${BASE}/attachments/${f.id}`, f.filename), 'Downloaded')}>Download</button>] }))} />
            <h3>History</h3>
            <Table head={['When', 'Who', 'What', 'Detail']} empty="Nothing" rows={lead.events.map((e: any) => ({ key: e.id, cells: [when(e.at), e.by, `${eventWords(e.kind)}${e.kind === 'status_change' ? `: ${wordFor(STATUSES, e.to)}` : ''}${e.kind === 'assignment' ? `: ${e.from} to ${e.to}` : ''}`, e.body || ''] }))} />
          </>
        )}
      </Drawer>
      {converting && lead ? <ConvertForm lead={lead} marketers={marketers} say={say} close={() => setConverting(false)} saved={(d) => { setLead(d); changed(); }} /> : null}
    </>
  );
}

function NewLead({ say, marketers, close, saved }: { say: Say; marketers: Marketer[]; close: () => void; saved: () => void }) {
  const [f, setF] = useState<Record<string, string>>({ business_name: '', industry: '', contact_name: '', phone: '', email: '', district: '', region: '', physical_address: '', assigned_to: '', source: 'referral', note: '' });
  const [confirm, setConfirm] = useState(false);
  const { busy, run } = useAction(say);
  const input = (k: string, label: string, type = 'text') => <Field label={label}><input type={type} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>;
  return (
    <FormModal title="New lead" onClose={close} dirty busy={busy}
      footer={<button type="button" className="btn-primary" disabled={busy || f.business_name.trim().length < 2} onClick={async () => {
        const res = await run(async () => {
          try { return await post(`${BASE}/prospects`, { ...filled(f), confirm_not_duplicate: confirm }); }
          catch (err) { if ((err as any)?.detail?.code === 'POSSIBLE_DUPLICATE') setConfirm(true); throw err; }
        });
        if (res) { saved(); close(); }
      }}>{confirm ? 'Create anyway' : 'Create lead'}</button>}>
      <div className="plat-form fmk-form">
        {input('business_name', 'Business name')}
        <Field label="Industry"><select value={f.industry} onChange={(e) => setF({ ...f, industry: e.target.value })}><option value="">Choose…</option>{INDUSTRIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        {input('contact_name', 'Contact person')}{input('phone', 'Phone', 'tel')}{input('email', 'Email', 'email')}{input('region', 'Region')}{input('district', 'District')}{input('physical_address', 'Address')}
        <MarketerPick marketers={marketers} value={f.assigned_to} onChange={(v) => setF({ ...f, assigned_to: v })} label="Assign to" blank="Leave unassigned" activeOnly />
        {input('note', 'Note')}
      </div>
    </FormModal>
  );
}

export function Prospects({ say, marketers, initialUnassigned, initialLead }: { say: Say; marketers: Marketer[]; initialUnassigned: boolean; initialLead: string }) {
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [who, setWho] = useState(initialUnassigned ? 'none' : '');
  const [picked, setPicked] = useState<string[]>([]);
  const [to, setTo] = useState('');
  const [reason, setReason] = useState('');
  const [open, setOpen] = useState(initialLead);
  const [creating, setCreating] = useState(false);
  const [offset, setOffset] = useState(0);
  const { busy, run } = useAction(say);
  useEffect(() => { const t = window.setTimeout(() => { setQ(typed.trim()); setOffset(0); }, 350); return () => window.clearTimeout(t); }, [typed]);
  const params = new URLSearchParams({ limit: '50', offset: String(offset) });
  if (q) params.set('q', q);
  if (status) params.set('status', status);
  if (who === 'none') params.set('unassigned', 'true'); else if (who) params.set('assigned_to', who);
  const { data, reload } = useLoad<{ items: any[]; total: number }>(`${BASE}/prospects?${params}`, say);
  return (
    <>
      <Filters>
        <Field label="Search"><input value={typed} maxLength={100} placeholder="Business, contact, phone, area" onChange={(e) => setTyped(e.target.value)} /></Field>
        <Field label="Status"><select value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}><option value="">All</option>{STATUSES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field label="Held by"><select value={who} onChange={(e) => { setWho(e.target.value); setOffset(0); setPicked([]); }}><option value="">Anyone</option><option value="none">No one</option>{marketers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></Field>
        <button type="button" className="btn-primary" onClick={() => setCreating(true)}>New lead</button>
      </Filters>
      <Panel title={`Prospects and leads${data ? ` (${data.total})` : ''}`}>
        <Table head={['', 'Business', 'Contact', 'Status', 'Held by', 'Next follow-up', '']} empty="No leads match"
          rows={data ? data.items.map((r) => ({ key: r.id, cells: [
            <input key="c" type="checkbox" aria-label={`Select ${r.business_name}`} checked={picked.includes(r.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, r.id] : picked.filter((x) => x !== r.id))} />,
            <span key="b"><span className="plat-co">{r.business_name}</span><span className="plat-small">{[r.reference, r.district, wordFor(INDUSTRIES, r.industry)].filter(Boolean).join(' · ')}</span></span>,
            <span key="p">{r.contact_name || '—'}<span className="plat-small">{r.phone || r.email}</span></span>,
            <Tag key="s" tone={statusTone(r.status)}>{r.status_label}</Tag>, r.assigned_to_name || <Tag key="u" tone="warn">Unassigned</Tag>, when(r.next_follow_up_at),
            <button key="o" type="button" onClick={() => setOpen(r.id)}>Open</button>] })) : null} />
        {data && data.total > 50 ? (
          <div className="plat-form-actions">
            <button type="button" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</button>
            <span className="muted">{offset + 1} to {Math.min(offset + 50, data.total)} of {data.total}</span>
            <button type="button" disabled={offset + 50 >= data.total} onClick={() => setOffset(offset + 50)}>Next</button>
          </div>
        ) : null}
      </Panel>
      {picked.length ? (
        <Panel title={`Assign ${picked.length} selected`}>
          <div className="plat-form fmk-form">
            <MarketerPick marketers={marketers} value={to} onChange={setTo} label="To" blank="Choose…" activeOnly />
            <Field label="Reason"><input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></Field>
            <div className="plat-form-actions"><button type="button" className="btn-primary" disabled={busy || !to || reason.trim().length < 2} onClick={async () => { if (await run(() => post(`${BASE}/prospects/assign`, { prospect_ids: picked, to_user_id: to, reason: reason.trim() }))) { setPicked([]); setReason(''); void reload(); } }}>Assign</button></div>
          </div>
        </Panel>
      ) : null}
      {open ? <LeadDrawer key={open} id={open} say={say} marketers={marketers} close={() => setOpen('')} changed={() => void reload()} /> : null}
      {creating ? <NewLead say={say} marketers={marketers} close={() => setCreating(false)} saved={() => void reload()} /> : null}
    </>
  );
}

export function Customers({ say, marketers }: { say: Say; marketers: Marketer[] }) {
  const [who, setWho] = useState('');
  const { data } = useLoad<any[]>(`${BASE}/conversions${who ? `?user_id=${who}` : ''}`, say);
  return (
    <>
      <Filters><MarketerPick marketers={marketers} value={who} onChange={setWho} label="Converted by" /></Filters>
      <Panel title="Customers acquired by the field team">
        <Table head={['Business', 'Converted', 'Registered by', 'Converted by', 'Industry', 'Package', 'Value', 'Company', 'Paid so far']} empty="No conversions yet"
          rows={data ? data.map((c) => ({ key: c.id, cells: [c.business_name, c.converted_on, c.registered_by_name, c.converted_by_name, wordFor(INDUSTRIES, c.industry), c.package_code, `${money(c.value, c.currency)} / ${c.billing_interval}`, c.customer_name || 'Not linked', c.paid_to_date == null ? '—' : money(c.paid_to_date, c.currency)] })) : null} />
      </Panel>
    </>
  );
}

function ReportDrawer({ id, say, close, changed }: { id: string; say: Say; close: () => void; changed: () => void }) {
  const loaded = useLoad<any>(`${BASE}/reports/${id}`, say);
  const [note, setNote] = useState('');
  const { busy, run } = useAction(say);
  const r = loaded.data;
  async function decide(decision: string) {
    if (await run(() => post(`${BASE}/reports/${id}/review`, filled({ decision, note: note.trim() })))) { setNote(''); void loaded.reload(); changed(); }
  }
  return (
    <Drawer title={r?.name || 'Daily report'} subtitle={r ? `${dayWords(r.report_date)} · version ${r.version}${r.late ? ' · sent late' : ''}` : ''} badge={r ? <Tag tone={reportWords(r.status)[1]}>{reportWords(r.status)[0]}</Tag> : null} closeLabel="Close report" onClose={close} busy={busy}>
      {!r ? <p className="muted">Loading…</p> : (
        <>
          <Table head={['Recorded by the system', '']} empty="" rows={TOTAL_WORDS.map(([k, l]) => ({ key: k, cells: [l, r.totals[k] ?? 0] }))} />
          {[['challenges', 'Challenges'], ['feedback', 'Customer feedback'], ['observations', 'Observations'], ['next_day_plan', 'Plans for the next day']].map(([k, l]) => (<div key={k}><h3>{l}</h3><p style={{ whiteSpace: 'pre-wrap' }}>{r[k]}</p></div>))}
          <h3>Attachments</h3>
          <Table head={['File', 'Type', '']} empty="None" rows={r.attachments.map((f: any) => ({ key: f.id, cells: [f.caption || f.filename, f.kind.replace(/_/g, ' '), <button key="d" type="button" onClick={() => void run(() => downloadAttachment(`${BASE}/attachments/${f.id}`, f.filename), 'Downloaded')}>Download</button>] }))} />
          {r.status === 'submitted' ? (
            <>
              <Field label="Note (needed to reject or ask for corrections)"><input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} /></Field>
              <div className="plat-form-actions">
                <button type="button" className="btn-ok" disabled={busy} onClick={() => void decide('approve')}>Approve</button>
                <button type="button" disabled={busy || note.trim().length < 2} onClick={() => void decide('request_changes')}>Ask for corrections</button>
                <button type="button" className="btn-danger" disabled={busy || note.trim().length < 2} onClick={() => void decide('reject')}>Reject</button>
              </div>
            </>
          ) : r.review_note ? <p className="plat-note">{r.reviewed_by_name}: {r.review_note}</p> : null}
          <h3>History</h3>
          <Table head={['When', 'Who', 'Action', 'Note']} empty="" rows={r.history.map((h: any, i: number) => ({ key: String(i), cells: [when(h.at), h.by, h.action.replace(/_/g, ' '), h.note || (h.snapshot ? `Version ${h.snapshot.version}: ${h.snapshot.feedback}` : '')] }))} />
        </>
      )}
    </Drawer>
  );
}

export function Reports({ say, marketers, initial }: { say: Say; marketers: Marketer[]; initial: string }) {
  const range = useRange(14);
  const [who, setWho] = useState('');
  const [status, setStatus] = useState('');
  const [open, setOpen] = useState(initial);
  const { data, reload } = useLoad<any[]>(`${BASE}/reports?${range.query}${who ? `&user_id=${who}` : ''}${status ? `&status=${status}` : ''}`, say);
  return (
    <>
      <Filters>
        {range.fields}
        <MarketerPick marketers={marketers} value={who} onChange={setWho} />
        <Field label="Status"><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option><option value="submitted">Waiting for review</option><option value="approved">Approved</option><option value="changes_requested">Needs corrections</option><option value="rejected">Rejected</option></select></Field>
      </Filters>
      <Panel title="Daily reports">
        <Table head={['Day', 'Marketer', 'Visits', 'New leads', 'Demos', 'Converted', 'Status', '']} empty="No reports in this period"
          rows={data ? data.map((r) => ({ key: r.id, cells: [dayWords(r.report_date), r.name, r.totals.visits, r.totals.new_businesses, r.totals.demos_conducted, r.totals.customers_converted, <Tag key="s" tone={reportWords(r.status)[1]}>{reportWords(r.status)[0]}</Tag>, <button key="o" type="button" onClick={() => setOpen(r.id)}>Open</button>] })) : null} />
      </Panel>
      {open ? <ReportDrawer key={open} id={open} say={say} close={() => setOpen('')} changed={() => void reload()} /> : null}
    </>
  );
}
