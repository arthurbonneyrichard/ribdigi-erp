'use client';

/** Marketer accounts, targets, territories and visit schedules. */

import dynamic from 'next/dynamic';
import { useState } from 'react';
import FormModal from '../../../../components/FormModal';
import { Drawer, Tag } from '../../../../components/PlatformUi';
import { api, apiFetch } from '../../../../lib/api';
import { METRICS, STATUSES, clock, dayWords, hoursMinutes, money, percent, reportWords, todayLocal, wordFor } from '../../../../lib/field';
import { BASE, Face, Field, Filters, MarketerPick, Panel, Table, post, useAction, useLoad, type Marketer, type Say, type Territory } from './shared';

const StaffMap = dynamic(() => import('../../../../components/StaffMap'), { ssr: false });

const EMPTY = { full_name: '', email: '', username: '', password: '', phone: '', region: '', home_address: '', emergency_contact: '', started_on: '', notes: '' };

function AccountForm({ marketer, territories, say, close, saved }: { marketer: Marketer | null; territories: Territory[]; say: Say; close: () => void; saved: () => void }) {
  const [form, setForm] = useState<Record<string, string>>(() => marketer ? Object.fromEntries(Object.keys(EMPTY).map((k) => [k, String((marketer as any)[k] ?? '')])) : { ...EMPTY });
  const [chosen, setChosen] = useState<string[]>(marketer?.territory_ids || []);
  const { busy, run } = useAction(say);
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const text = (k: string, label: string, extra: Record<string, unknown> = {}, full = false) => (
    <Field label={label} full={full}><input value={form[k]} onChange={(e) => set(k, e.target.value)} {...extra} /></Field>
  );
  const complete = form.full_name.trim() && form.email.trim() && form.username.trim() && (marketer || form.password);

  async function save() {
    const body: Record<string, unknown> = { territory_ids: chosen };
    for (const key of Object.keys(EMPTY)) {
      if (key === 'password' && marketer) continue;
      const value = form[key].trim();
      if (marketer) {
        if (value !== String((marketer as any)[key] ?? '')) body[key] = value === '' ? null : value;
      } else if (value) body[key] = value;
    }
    const res = await run(() => marketer ? api(`${BASE}/marketers/${marketer.user_id}`, { method: 'PATCH', body: JSON.stringify(body) }) : post(`${BASE}/marketers`, body));
    if (res) {
      if (!marketer && res.data?.welcome_email && !res.data.welcome_email.sent) say('ok', 'Account created. The welcome email was not sent; give them their username and password yourself.');
      saved();
      close();
    }
  }

  return (
    <FormModal title={marketer ? `Edit ${marketer.full_name}` : 'New field marketer'} onClose={close} dirty busy={busy}
      footer={<button type="button" className="btn-primary" disabled={busy || !complete} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</button>}>
      <div className="plat-form fmk-form">
        {text('full_name', 'Full name', { maxLength: 150 })}
        {text('phone', 'Phone', { type: 'tel', maxLength: 30 })}
        {text('email', 'Email', { type: 'email' })}
        {text('username', 'Username (they sign in with this)', { maxLength: 40, autoCapitalize: 'none', autoComplete: 'off' })}
        {!marketer ? text('password', 'First password (8+, upper, lower, number, symbol)', { type: 'password', autoComplete: 'new-password' }, true) : null}
        {text('region', 'Base region', { maxLength: 80 })}
        {text('started_on', 'Started on', { type: 'date' })}
        {text('home_address', 'Home address', { maxLength: 300 }, true)}
        {text('emergency_contact', 'Emergency contact', { maxLength: 160 }, true)}
        {text('notes', 'Notes', { maxLength: 2000 }, true)}
        <fieldset>
          <legend>Territories</legend>
          <div className="fmk-checks">
            {territories.map((t) => (
              <label key={t.id}><input type="checkbox" checked={chosen.includes(t.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, t.id] : chosen.filter((x) => x !== t.id))} /> {t.name}</label>
            ))}
            {!territories.length ? <span className="muted">Create territories first, or add them later.</span> : null}
          </div>
        </fieldset>
      </div>
    </FormModal>
  );
}

function MarketerDrawer({ id, say, close, changed, edit }: { id: string; say: Say; close: () => void; changed: () => void; edit: (m: Marketer) => void }) {
  const { data, reload } = useLoad<Record<string, any>>(`${BASE}/marketers/${id}`, say);
  const { busy, run } = useAction(say);
  const [password, setPassword] = useState('');
  const [photoVersion, setPhotoVersion] = useState(0);
  const profile: Marketer | undefined = data?.profile;

  async function photo(file: File) {
    const form = new FormData();
    form.append('file', file);
    const ok = await run(async () => {
      const res = await apiFetch(`${BASE}/marketers/${id}/photo`, { method: 'POST', body: form });
      if (!res.ok) throw new Error('Use a PNG, JPEG or WebP picture under 4 MB.');
      return res.json();
    });
    if (ok) { setPhotoVersion((v) => v + 1); void reload(); changed(); }
  }

  return (
    <Drawer title={profile?.full_name || 'Marketer'} subtitle={profile ? `${profile.code} · ${profile.username}` : ''} closeLabel="Close marketer" onClose={close} busy={busy}
      badge={profile ? <Tag tone={profile.is_active ? 'ok' : 'bad'}>{profile.is_active ? (profile.locked ? 'Locked out' : 'Active') : 'Inactive'}</Tag> : null}>
      {!data || !profile ? <p className="muted">Loading…</p> : (
        <>
          <div className="plat-who">
            <Face userId={id} name={profile.full_name} hasPhoto={profile.has_photo} version={photoVersion} />
            <div>
              <div>{profile.email}{profile.phone ? ` · ${profile.phone}` : ''}</div>
              <span className="plat-small">{profile.territories.join(', ') || 'No territory'} · Location notice {profile.notice_accepted ? 'accepted' : 'not yet accepted'}</span>
            </div>
          </div>
          <div className="plat-form-actions">
            <button type="button" onClick={() => edit(profile)}>Edit profile</button>
            <button type="button" className={profile.is_active ? 'btn-danger' : 'btn-ok'} disabled={busy} onClick={async () => {
              if (profile.is_active && !window.confirm(`Deactivate ${profile.full_name}? They are signed out at once.`)) return;
              if (await run(() => post(`${BASE}/marketers/${id}/active`, { is_active: !profile.is_active }))) { void reload(); changed(); }
            }}>{profile.is_active ? 'Deactivate' : 'Activate'}</button>
          </div>
          <Field label="Photo (shown on the live map)"><input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => e.target.files?.[0] && void photo(e.target.files[0])} /></Field>
          <div className="plat-form-actions">
            <input type="password" aria-label="New password" placeholder="New password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            <button type="button" disabled={busy || password.length < 8} onClick={async () => { if (await run(() => post(`${BASE}/marketers/${id}/password`, { password }))) { setPassword(''); void reload(); } }}>Reset password</button>
          </div>
          <h3>This month</h3>
          <p>{data.month.visits} visits ({data.month.verified_visits} supported by location), {data.month.registrations} new leads, {data.month.qualified_leads} qualified, {data.month.demos_completed} demos, {data.month.conversions} conversions, {money(data.month.revenue)}. Conversion rate {percent(data.month.conversion_rate)}.</p>
          <h3>Targets</h3>
          <Table head={['Measure', 'Period', 'Target', 'Actual', 'Achieved']} empty="No targets" rows={data.targets.map((t: any) => ({ key: t.id, cells: [t.metric_label, t.period, t.target, t.actual, percent(t.achievement_pct)] }))} />
          <h3>Pipeline</h3>
          <p>{STATUSES.filter(([k]) => data.pipeline[k]).map(([k, l]) => `${l}: ${data.pipeline[k]}`).join(' · ') || 'No leads'}</p>
          <h3>Attendance</h3>
          <Table head={['Day', 'In', 'Out', 'Length']} empty="None yet" rows={data.attendance.map((a: any) => ({ key: a.id, cells: [dayWords(a.work_date), clock(a.checked_in_at), a.checked_out_at ? clock(a.checked_out_at) : 'On duty', hoursMinutes(a.minutes)] }))} />
          <h3>Recent visits</h3>
          <Table head={['Business', 'Day', 'Outcome']} empty="None yet" rows={data.visits.map((v: any) => ({ key: v.id, cells: [v.business_name, dayWords(v.checked_in_at), v.outcome_label || '—'] }))} />
          <h3>Reports</h3>
          <Table head={['Day', 'Status']} empty="None yet" rows={data.reports.map((r: any) => ({ key: r.id, cells: [dayWords(r.report_date), reportWords(r.status)[0]] }))} />
          <h3>Customers acquired</h3>
          <Table head={['Business', 'Date', 'Package', 'Value', 'Paid so far']} empty="None yet" rows={data.conversions.map((c: any) => ({ key: c.id, cells: [c.business_name, c.converted_on, c.package_code, money(c.value, c.currency), c.paid_to_date == null ? 'Not linked' : money(c.paid_to_date, c.currency)] }))} />
        </>
      )}
    </Drawer>
  );
}

export function Marketers({ say, marketers, territories, reload }: { say: Say; marketers: Marketer[] | null; territories: Territory[]; reload: () => void }) {
  const [open, setOpen] = useState('');
  const [editing, setEditing] = useState<Marketer | null | 'new'>(null);
  const [version, setVersion] = useState(0);
  return (
    <>
      <Panel title="Field marketers" aside={<button type="button" className="btn-primary" onClick={() => setEditing('new')}>New marketer</button>}>
        <Table
          head={['Marketer', 'Contact', 'Territories', 'Status', '']}
          empty="No field marketers yet"
          rows={marketers ? marketers.map((p) => ({
            key: p.user_id,
            cells: [
              <span className="plat-who" key="w"><Face userId={p.user_id} name={p.full_name} hasPhoto={p.has_photo} /><span><span className="plat-co">{p.full_name}</span><span className="plat-small">{p.code} · {p.username}</span></span></span>,
              <span key="c">{p.phone || '—'}<span className="plat-small">{p.email}</span></span>,
              p.territories.join(', ') || '—',
              <Tag key="s" tone={p.is_active ? (p.locked ? 'warn' : 'ok') : 'bad'}>{p.is_active ? (p.locked ? 'Locked out' : 'Active') : 'Inactive'}</Tag>,
              <button key="m" type="button" onClick={() => setOpen(p.user_id)}>Manage</button>,
            ],
          })) : null}
        />
      </Panel>
      {open ? <MarketerDrawer key={`${open}-${version}`} id={open} say={say} close={() => setOpen('')} changed={reload} edit={setEditing} /> : null}
      {editing ? <AccountForm marketer={editing === 'new' ? null : editing} territories={territories} say={say} close={() => setEditing(null)} saved={() => { reload(); setVersion((v) => v + 1); }} /> : null}
    </>
  );
}

export function Targets({ say, marketers }: { say: Say; marketers: Marketer[] }) {
  const { data, reload } = useLoad<any[]>(`${BASE}/targets`, say);
  const [who, setWho] = useState('');
  const [metric, setMetric] = useState('visits');
  const [period, setPeriod] = useState('daily');
  const [value, setValue] = useState('');
  const { busy, run } = useAction(say);
  return (
    <>
      <Panel title="Set a target">
        <div className="plat-form fmk-form">
          <MarketerPick marketers={marketers} value={who} onChange={setWho} blank="All active marketers" activeOnly />
          <Field label="Measure"><select value={metric} onChange={(e) => setMetric(e.target.value)}>{METRICS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="Period"><select value={period} onChange={(e) => setPeriod(e.target.value)}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></Field>
          <Field label={metric === 'revenue' ? 'Target value (GHS)' : 'Target number'}><input type="number" min={0} value={value} onChange={(e) => setValue(e.target.value)} /></Field>
          <div className="plat-form-actions">
            <button type="button" className="btn-primary" disabled={busy || !(Number(value) > 0) || !marketers.some((p) => p.is_active)} onClick={async () => {
              const ids = who ? [who] : marketers.filter((p) => p.is_active).map((p) => p.user_id);
              if (await run(() => post(`${BASE}/targets`, { user_ids: ids, metric, period, value: Number(value) }))) { setValue(''); void reload(); }
            }}>Save target</button>
          </div>
        </div>
      </Panel>
      <Panel title="Target against actual (current day, week or month)">
        <Table head={['Marketer', 'Measure', 'Period', 'Target', 'Actual', 'Achieved', '']} empty="No targets set"
          rows={data ? data.map((t) => ({ key: t.id, cells: [t.name, t.metric_label, t.period, t.target.toLocaleString(), t.actual.toLocaleString(), percent(t.achievement_pct),
            <button key="x" type="button" className="btn-danger" disabled={busy} onClick={async () => { if (await run(() => api(`${BASE}/targets/${t.id}`, { method: 'DELETE' }))) void reload(); }}>Remove</button>] })) : null} />
      </Panel>
    </>
  );
}

function TerritoryForm({ territory, marketers, say, close, saved }: { territory: Territory | null; marketers: Marketer[]; say: Say; close: () => void; saved: () => void }) {
  const [name, setName] = useState(territory?.name || '');
  const [regions, setRegions] = useState(territory?.regions.join(', ') || '');
  const [districts, setDistricts] = useState(territory?.districts.join(', ') || '');
  const [notes, setNotes] = useState(territory?.notes || '');
  const [active, setActive] = useState(territory?.is_active ?? true);
  const [people, setPeople] = useState<string[]>(territory?.marketers.map((p) => p.user_id) || []);
  const { busy, run } = useAction(say);
  const list = (v: string) => v.split(',').map((x) => x.trim()).filter(Boolean);
  async function save() {
    const body = JSON.stringify({ name: name.trim(), regions: list(regions), districts: list(districts), notes: notes.trim() || null, is_active: active, marketer_ids: people });
    if (await run(() => api(territory ? `${BASE}/territories/${territory.id}` : `${BASE}/territories`, { method: territory ? 'PUT' : 'POST', body }))) { saved(); close(); }
  }
  return (
    <FormModal title={territory ? `Edit ${territory.name}` : 'New territory'} onClose={close} dirty busy={busy}
      footer={<button type="button" className="btn-primary" disabled={busy || name.trim().length < 2} onClick={() => void save()}>Save</button>}>
      <div className="plat-form fmk-form">
        <Field label="Name" full><input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Regions (separate with commas)" full><input value={regions} onChange={(e) => setRegions(e.target.value)} /></Field>
        <Field label="Districts (separate with commas)" full><input value={districts} onChange={(e) => setDistricts(e.target.value)} /></Field>
        <Field label="Notes" full><input value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} /></Field>
        <div className="plat-form-full fmk-checks"><label><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active</label></div>
        <fieldset>
          <legend>Marketers</legend>
          <div className="fmk-checks">
            {marketers.filter((p) => p.is_active || people.includes(p.user_id)).map((p) => (
              <label key={p.user_id}><input type="checkbox" checked={people.includes(p.user_id)} onChange={(e) => setPeople(e.target.checked ? [...people, p.user_id] : people.filter((x) => x !== p.user_id))} /> {p.full_name}</label>
            ))}
          </div>
        </fieldset>
      </div>
    </FormModal>
  );
}

export function Territories({ say, marketers, territories, reload }: { say: Say; marketers: Marketer[]; territories: Territory[]; reload: () => void }) {
  const [editing, setEditing] = useState<Territory | 'new' | null>(null);
  const [day, setDay] = useState(todayLocal());
  const [who, setWho] = useState('');
  const [picked, setPicked] = useState<string[]>([]);
  const [territory, setTerritory] = useState('');
  const plan = useLoad<any[]>(`${BASE}/plan?day=${day}${who ? `&user_id=${who}` : ''}`, say);
  const leads = useLoad<{ items: any[] }>(who ? `${BASE}/prospects?limit=500&assigned_to=${who}` : territory ? `${BASE}/prospects?limit=500&territory_id=${territory}` : null, say);
  const pins = useLoad<{ items: any[] }>(`${BASE}/prospects?limit=500${territory ? `&territory_id=${territory}` : ''}`, say);
  const { busy, run } = useAction(say);
  const markers = (pins.data?.items || []).filter((p) => p.coordinates).map((p) => ({ id: `stop-${p.id}`, lat: p.coordinates.latitude, lon: p.coordinates.longitude, label: `${p.business_name} (${p.status_label})`, tone: (p.status === 'converted' ? 'live' : p.assigned_to ? 'stale' : 'stop') as 'live' | 'stale' | 'stop' }));
  const candidates = (leads.data?.items || []).filter((p) => !['converted', 'lost', 'not_interested'].includes(p.status) && (!p.assigned_to || p.assigned_to === who));

  return (
    <>
      <Panel title="Territories" aside={<button type="button" className="btn-primary" onClick={() => setEditing('new')}>New territory</button>}>
        <Table head={['Territory', 'Regions and districts', 'Marketers', 'Businesses', 'Status', '']} empty="No territories yet"
          rows={territories.map((t) => ({ key: t.id, cells: [<strong key="n">{t.name}</strong>, [...t.regions, ...t.districts].join(', ') || '—', t.marketers.map((p) => p.name).join(', ') || '—', t.prospects,
            <Tag key="s" tone={t.is_active ? 'ok' : 'none'}>{t.is_active ? 'Active' : 'Inactive'}</Tag>, <button key="e" type="button" onClick={() => setEditing(t)}>Edit</button>] }))} />
      </Panel>
      <Panel title="Territory map">
        <Filters><Field label="Territory"><select value={territory} onChange={(e) => setTerritory(e.target.value)}><option value="">All businesses</option>{territories.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></Field></Filters>
        <StaffMap markers={markers} height={360} label="Businesses with a saved location" />
        <p className="plat-hint">Green: customer. Amber: assigned. Red: no marketer. Only businesses with a saved pin are shown.</p>
      </Panel>
      <Panel title="Daily visit schedule">
        <Filters>
          <Field label="Day"><input type="date" value={day} onChange={(e) => { if (e.target.value) setDay(e.target.value); }} /></Field>
          <MarketerPick marketers={marketers} value={who} onChange={(v) => { setWho(v); setPicked([]); }} activeOnly />
        </Filters>
        <Table head={['Marketer', 'Order', 'Business', 'District', 'State', '']} empty="Nothing scheduled"
          rows={plan.data ? plan.data.map((p) => ({ key: p.id, cells: [p.name, p.position, p.business_name, p.district || '—', <Tag key="s" tone={p.status === 'done' ? 'ok' : p.status === 'missed' ? 'bad' : 'warn'}>{p.status === 'done' ? 'Completed' : p.status === 'missed' ? 'Missed' : 'Pending'}</Tag>,
            p.status === 'planned' ? <button key="x" type="button" disabled={busy} onClick={async () => { if (await run(() => api(`${BASE}/plan/${p.id}`, { method: 'DELETE' }))) void plan.reload(); }}>Remove</button> : ''] })) : null} />
        {who ? (
          <div className="plat-form fmk-form">
            <fieldset>
              <legend>Allocate {territory ? `businesses from ${wordFor(territories.map((t) => [t.id, t.name]), territory)}` : 'this marketer’s leads'} to {dayWords(day)}</legend>
              <div className="fmk-checks fmk-scroll">
                {candidates.map((p) => (
                  <label key={p.id}><input type="checkbox" checked={picked.includes(p.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, p.id] : picked.filter((x) => x !== p.id))} /> {p.business_name} <span className="muted">{p.district}</span></label>
                ))}
                {!candidates.length ? <span className="muted">No open leads to allocate. Assign leads under Prospects.</span> : null}
              </div>
            </fieldset>
            <div className="plat-form-actions">
              <button type="button" className="btn-primary" disabled={busy || !picked.length || day < todayLocal()} onClick={async () => { if (await run(() => post(`${BASE}/plan`, { user_id: who, visit_date: day, prospect_ids: picked.slice(0, 50) }))) { setPicked([]); void plan.reload(); void leads.reload(); } }}>Schedule {picked.length || ''}</button>
            </div>
          </div>
        ) : <p className="plat-hint">Choose a marketer to allocate businesses to the day. A lead held by another marketer must be reassigned first.</p>}
      </Panel>
      {editing ? <TerritoryForm territory={editing === 'new' ? null : editing} marketers={marketers} say={say} close={() => setEditing(null)} saved={() => { reload(); }} /> : null}
    </>
  );
}
