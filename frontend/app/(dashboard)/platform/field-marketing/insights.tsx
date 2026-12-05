'use client';

/** Overview, live map, performance and settings. */

import dynamic from 'next/dynamic';
import { useEffect, useState } from 'react';
import { Metric, MonthBars, Tag } from '../../../../components/PlatformUi';
import { api } from '../../../../lib/api';
import { downloadAttachment } from '../../../../lib/attachments';
import { STATUSES, clock, coordinatesLabel, flagWords, hoursMinutes, mapLink, money, percent, todayLocal, when, type Coordinates } from '../../../../lib/field';
import { BASE, Face, Field, Filters, MarketerPick, Panel, Table, useAction, useLoad, useRange, type Marketer, type Say, type Territory } from './shared';

const StaffMap = dynamic(() => import('../../../../components/StaffMap'), { ssr: false });

type Figures = Record<string, any>;

export function Overview({ say, go }: { say: Say; go: (p: Record<string, string>) => void }) {
  const { data, reload } = useLoad<Record<string, any>>(`${BASE}/overview`, say);
  useEffect(() => {
    const t = window.setInterval(() => { if (document.visibilityState === 'visible') void reload(); }, 60_000);
    return () => window.clearInterval(t);
  }, [reload]);
  if (!data) return <p className="muted">Loading…</p>;
  const m: Figures = data.month;
  return (
    <>
      <div className="plat-metrics">
        <Metric label="Active marketers" value={data.active_marketers} icon="users" />
        <Metric label="On duty now" value={data.on_duty} note={`${data.at_a_business} checked in at a business`} icon="check" />
        <Metric label="Visits today" value={data.visits_today} icon="map" />
        <Metric label="Leads today" value={data.leads_today} icon="tag" />
        <Metric label="Interested prospects" value={data.interested} icon="users" />
        <Metric label="Demos scheduled" value={data.demos_scheduled} icon="calendar" />
        <Metric label="Conversions this month" value={data.conversions_month} note={`${data.conversions_total} in all`} icon="cash" />
        <Metric label="Value this month" value={money(m.revenue, data.currency)} icon="wallet" />
      </div>
      <Panel title="Needs your attention">
        <div className="plat-metrics">
          <button type="button" className="fmk-todo" onClick={() => go({ tab: 'reports' })}><strong>{data.reports_waiting}</strong> reports waiting for review</button>
          <button type="button" className="fmk-todo" onClick={() => go({ tab: 'prospects', unassigned: '1' })}><strong>{data.unassigned_leads}</strong> leads with no marketer</button>
          <button type="button" className="fmk-todo" onClick={() => go({ tab: 'attendance' })}><strong>{data.follow_ups_overdue}</strong> follow-ups overdue</button>
        </div>
      </Panel>
      <Panel title="This month">
        <Table
          head={['Visits', 'Supported by location', 'New leads', 'Qualified', 'Demos done', 'Conversions', 'Conversion rate', 'Follow-ups completed']}
          empty="Nothing yet"
          rows={[{ key: 'm', cells: [m.visits, m.verified_visits, m.registrations, m.qualified_leads, m.demos_completed, m.conversions, percent(m.conversion_rate), percent(m.follow_up_rate)] }]}
        />
      </Panel>
      <Panel title="Leading this month">
        <Table
          head={['Rank', 'Marketer', 'Qualified leads', 'Conversions', 'Value', 'Score']}
          empty="No marketers yet"
          rows={data.leaders.map((r: Figures) => ({ key: r.user_id, cells: [r.rank, r.name, r.qualified_leads, r.conversions, money(r.revenue, data.currency), r.score] }))}
        />
      </Panel>
      <Panel title="Lead pipeline">
        <Table head={STATUSES.map(([, l]) => l)} empty="No leads" rows={[{ key: 'p', cells: STATUSES.map(([k]) => data.pipeline[k] || 0) }]} />
      </Panel>
    </>
  );
}

type Person = {
  user_id: string; name: string; code: string; has_photo: boolean; territories: string[]; attendance: string; checked_in_at: string | null; at_business: string | null;
  sharing: boolean; location: Coordinates | null; location_at: string | null; location_age_minutes: number | null; stale: boolean; visits_completed: number; visits_remaining: number;
};

export function Live({ say }: { say: Say }) {
  const { data, reload } = useLoad<{ people: Person[]; tracking_enabled: boolean; within_hours: boolean; as_of: string }>(`${BASE}/live`, say);
  const [picked, setPicked] = useState('');
  const [trailFor, setTrailFor] = useState('');
  const [day, setDay] = useState(todayLocal());
  const trail = useLoad<{ name: string; points: (Coordinates & { at: string })[]; visits: Record<string, any>[]; attendance: Record<string, any>[] }>(
    trailFor ? `${BASE}/marketers/${trailFor}/trail?day=${day}` : null, say,
  );
  useEffect(() => {
    const t = window.setInterval(() => { if (document.visibilityState === 'visible') void reload(); }, 30_000);
    return () => window.clearInterval(t);
  }, [reload]);

  const markers = (data?.people || []).filter((p) => p.location).map((p) => ({
    id: p.user_id, lat: p.location!.latitude, lon: p.location!.longitude,
    label: `${p.name}${p.stale ? ` (last seen ${p.location_age_minutes} min ago)` : ''}`,
    tone: (p.stale ? 'stale' : 'live') as 'stale' | 'live', selected: picked === p.user_id,
  }));
  const route = trail.data?.points.map((p) => ({ lat: p.latitude, lon: p.longitude }));
  const stops = (trail.data?.visits || []).filter((v) => v.in_location).map((v) => ({
    id: `stop-${v.id}`, lat: v.in_location.latitude, lon: v.in_location.longitude, label: `${v.business_name} ${clock(v.checked_in_at)}`, tone: (v.needs_review ? 'stop' : 'live') as 'stop' | 'live',
  }));

  return (
    <>
      {data && !data.tracking_enabled ? <p className="plat-note">Live sharing is switched off in Settings. Attendance and visits are still recorded.</p> : null}
      {data && data.tracking_enabled && !data.within_hours ? <p className="plat-note">It is outside working hours. No live positions are being collected.</p> : null}
      <Panel title={trailFor ? `Route of ${trail.data?.name || '…'}` : 'Live map'} aside={trailFor ? <button type="button" onClick={() => setTrailFor('')}>Back to live</button> : undefined}>
        {trailFor ? (
          <>
            <Filters><Field label="Day"><input type="date" value={day} max={todayLocal()} onChange={(e) => e.target.value && setDay(e.target.value)} /></Field></Filters>
            <StaffMap markers={stops} path={route} height={420} label="Route and visits for the day" />
            <p className="plat-hint">
              {trail.data ? `${trail.data.points.length} shared positions, ${trail.data.visits.length} visits. ` : ''}
              Red stops have a doubtful location. A position is supporting evidence, not proof that a visit took place. Opening a route is recorded in the audit log.
            </p>
            <Table
              head={['Business', 'Arrived', 'Left', 'Length', 'Distance from pin', 'Noted']}
              empty="No visits that day"
              rows={trail.data ? trail.data.visits.map((v) => ({ key: v.id, cells: [v.business_name, clock(v.checked_in_at), v.checked_out_at ? clock(v.checked_out_at) : 'Still there', hoursMinutes(v.duration_minutes), v.distance_m == null ? '—' : `${v.distance_m} m`, v.flags.map(flagWords).join(', ') || '—'] })) : null}
            />
          </>
        ) : (
          <>
            <StaffMap markers={markers} height={420} onSelect={setPicked} label="Marketers on duty who share their location" />
            <p className="plat-hint">Only marketers who are on duty and switched sharing on appear. A phone that is locked or closed stops sending; the time shows how old a position is. Updated {data ? clock(data.as_of) : '…'}.</p>
          </>
        )}
      </Panel>
      <Panel title="Team today">
        <Table
          head={['Marketer', 'Territory', 'Attendance', 'Where', 'Last update', 'Visits done', 'Remaining', '']}
          empty="No active marketers"
          rows={data ? data.people.map((p) => ({
            key: p.user_id,
            cells: [
              <span className="plat-who" key="w"><Face userId={p.user_id} name={p.name} hasPhoto={p.has_photo} /><span><strong>{p.name}</strong><span className="plat-small">{p.code}</span></span></span>,
              p.territories.join(', ') || '—',
              <Tag key="a" tone={p.attendance === 'on_duty' ? 'ok' : p.attendance === 'checked_out' ? 'info' : 'none'}>{p.attendance === 'on_duty' ? `On duty since ${clock(p.checked_in_at)}` : p.attendance === 'checked_out' ? 'Checked out' : 'Not in today'}</Tag>,
              <span key="l">{p.at_business ? <strong>At {p.at_business}</strong> : null}{p.location ? <a className="plat-small" href={mapLink(p.location) as string} target="_blank" rel="noreferrer">{coordinatesLabel(p.location)}</a> : <span className="plat-small">{p.attendance === 'on_duty' ? 'Not sharing' : '—'}</span>}</span>,
              p.location_at ? `${when(p.location_at)}${p.stale ? ' (old)' : ''}` : '—',
              p.visits_completed,
              p.visits_remaining,
              <button key="r" type="button" onClick={() => { setDay(todayLocal()); setTrailFor(p.user_id); }}>Route</button>,
            ],
          })) : null}
        />
      </Panel>
    </>
  );
}

const PERF_HEAD = ['Visits', 'Supported', 'New leads', 'Qualified', 'Demos done', 'Demo success', 'Follow-ups', 'Conversions', 'Conversion rate', 'Value', 'Score'];
const perfCells = (r: Figures) => [r.visits, r.verified_visits, r.registrations, r.qualified_leads, r.demos_completed, percent(r.demo_success_rate), percent(r.follow_up_rate), r.conversions, percent(r.conversion_rate), money(r.revenue), r.score];

export function Performance({ say, marketers, territories }: { say: Say; marketers: Marketer[]; territories: Territory[] }) {
  const range = useRange();
  const [user, setUser] = useState('');
  const [territory, setTerritory] = useState('');
  const query = `${range.query}${user ? `&user_id=${user}` : ''}${territory ? `&territory_id=${territory}` : ''}`;
  const { data } = useLoad<{ rows: Figures[]; team: Figures; territories: Figures[]; trend: Figures[]; weights: Record<string, number> }>(`${BASE}/performance?${query}`, say);
  const { busy, run } = useAction(say);
  return (
    <>
      <Filters>
        {range.fields}
        <MarketerPick marketers={marketers} value={user} onChange={setUser} />
        <Field label="Territory"><select value={territory} onChange={(e) => setTerritory(e.target.value)}><option value="">All territories</option>{territories.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></Field>
        <button type="button" className="btn-primary" disabled={busy} onClick={() => void run(() => downloadAttachment(`${BASE}/performance/export?${query}`, 'field-performance.csv'), 'Exported')}>Export CSV</button>
      </Filters>
      <Panel title="Ranking">
        <Table head={['Rank', 'Marketer', ...PERF_HEAD]} empty="Nothing in this period" rows={data ? data.rows.map((r) => ({ key: r.user_id, cells: [r.rank, <span key="n"><strong>{r.name}</strong><span className="plat-small">{r.territories.join(', ')}</span></span>, ...perfCells(r)] })) : null} />
        {data ? (
          <p className="plat-hint">
            Score: supported visit {data.weights.verified_visits}, new lead {data.weights.registrations}, qualified lead {data.weights.qualified_leads}, demonstration {data.weights.demos_completed}, conversion {data.weights.conversions}. A visit with a doubtful location or under the shortest length earns nothing.
          </p>
        ) : null}
      </Panel>
      <Panel title="Team total"><Table head={PERF_HEAD} empty="Nothing" rows={data ? [{ key: 't', cells: perfCells(data.team) }] : null} /></Panel>
      <Panel title="By territory (where the business is)"><Table head={['Territory', ...PERF_HEAD]} empty="No territories yet" rows={data ? data.territories.map((r) => ({ key: r.territory_id, cells: [r.name, ...perfCells(r)] })) : null} /></Panel>
      <Panel title="Last six months">
        {data ? (
          <>
            <MonthBars label="New leads" rows={data.trend.map((r) => ({ month: r.month, value: r.registrations }))} />
            <Table head={['Month', 'Visits', 'New leads', 'Qualified', 'Demos done', 'Conversions', 'Value']} empty="Nothing" rows={data.trend.map((r) => ({ key: r.month, cells: [r.label, r.visits, r.registrations, r.qualified_leads, r.demos_completed, r.conversions, money(r.revenue)] }))} />
          </>
        ) : <p className="muted">Loading…</p>}
      </Panel>
    </>
  );
}

const DAYS: [string, string][] = [['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri'], ['sat', 'Sat'], ['sun', 'Sun']];
const NUMBERS: [string, string, number, number][] = [
  ['far_distance_m', 'Flag a visit further than (metres) from the business', 50, 5000],
  ['rough_accuracy_m', 'Flag accuracy worse than (metres)', 20, 2000],
  ['short_visit_minutes', 'Flag visits shorter than (minutes)', 0, 60],
  ['ping_retention_days', 'Delete shared live positions after (days)', 1, 90],
  ['location_retention_days', 'Remove positions from attendance and visits after (days)', 30, 1095],
];

export function Settings({ say, marketers }: { say: Say; marketers: Marketer[] }) {
  const { data } = useLoad<Record<string, any>>(`${BASE}/settings`, say);
  const [form, setForm] = useState<Record<string, any> | null>(null);
  const { busy, run } = useAction(say);
  const [title, setTitle] = useState('');
  const [message, setMessage] = useState('');
  const [eraseUser, setEraseUser] = useState('');
  const [eraseBefore, setEraseBefore] = useState(todayLocal(-30));
  const [reason, setReason] = useState('');
  useEffect(() => { if (data) setForm(data); }, [data]);
  if (!form) return <p className="muted">Loading…</p>;
  const set = (k: string, v: unknown) => setForm((f) => ({ ...(f as Record<string, any>), [k]: v }));

  async function save() {
    const keys = ['timezone', 'work_start', 'work_end', 'work_days', 'tracking_enabled', 'report_required_before_check_in', ...NUMBERS.map(([k]) => k)];
    await run(() => api(`${BASE}/settings`, { method: 'PUT', body: JSON.stringify(Object.fromEntries(keys.map((k) => [k, NUMBERS.some(([n]) => n === k) ? Number(form![k]) : form![k]]))) }));
  }

  return (
    <>
      <Panel title="Working hours and location rules">
        <div className="plat-form fmk-form">
          <Field label="Timezone"><input value={form.timezone} maxLength={64} onChange={(e) => set('timezone', e.target.value)} /></Field>
          <span />
          <Field label="Work starts"><input type="time" value={form.work_start} onChange={(e) => set('work_start', e.target.value)} /></Field>
          <Field label="Work ends"><input type="time" value={form.work_end} onChange={(e) => set('work_end', e.target.value)} /></Field>
          <fieldset>
            <legend>Working days</legend>
            <div className="fmk-checks">
              {DAYS.map(([k, label]) => (
                <label key={k}><input type="checkbox" checked={form.work_days.includes(k)} onChange={(e) => set('work_days', e.target.checked ? DAYS.map(([d]) => d).filter((d) => d === k || form.work_days.includes(d)) : form.work_days.filter((d: string) => d !== k))} /> {label}</label>
              ))}
            </div>
          </fieldset>
          <div className="plat-form-full fmk-checks">
            <label><input type="checkbox" checked={form.tracking_enabled} onChange={(e) => set('tracking_enabled', e.target.checked)} /> Allow live location sharing (each marketer still has to switch it on)</label>
            <label><input type="checkbox" checked={form.report_required_before_check_in} onChange={(e) => set('report_required_before_check_in', e.target.checked)} /> Require the last working day&apos;s report before the next check-in</label>
          </div>
          {NUMBERS.map(([k, label, min, max]) => (
            <Field key={k} label={label}><input type="number" min={min} max={max} value={form[k]} onChange={(e) => set(k, e.target.value)} /></Field>
          ))}
          <div className="plat-form-actions"><button type="button" className="btn-primary" disabled={busy || !form.work_days.length} onClick={() => void save()}>Save settings</button></div>
        </div>
        <p className="plat-hint">Live positions are collected only while a marketer is checked in, has switched sharing on, and it is within these hours. Changes are written to the audit log.</p>
      </Panel>
      <Panel title="Announcement to all active marketers">
        <div className="plat-form fmk-form">
          <Field label="Title" full><input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} /></Field>
          <Field label="Message" full><textarea rows={3} value={message} maxLength={900} onChange={(e) => setMessage(e.target.value)} /></Field>
          <div className="plat-form-actions"><button type="button" className="btn-primary" disabled={busy || title.trim().length < 2 || message.trim().length < 2} onClick={async () => { if (await run(() => api(`${BASE}/announcements`, { method: 'POST', body: JSON.stringify({ title: title.trim(), message: message.trim() }) }))) { setTitle(''); setMessage(''); } }}>Send</button></div>
        </div>
      </Panel>
      <Panel title="Delete location history">
        <div className="plat-form fmk-form">
          <MarketerPick marketers={marketers} value={eraseUser} onChange={setEraseUser} blank="Choose a marketer" />
          <Field label="Delete positions recorded before"><input type="date" value={eraseBefore} max={todayLocal()} onChange={(e) => e.target.value && setEraseBefore(e.target.value)} /></Field>
          <Field label="Reason (kept in the audit log)" full><input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></Field>
          <div className="plat-form-actions">
            <button type="button" className="btn-danger" disabled={busy || !eraseUser || reason.trim().length < 2} onClick={async () => {
              if (!window.confirm('Delete these positions permanently? Attendance and visit records stay, without coordinates.')) return;
              if (await run(() => api(`${BASE}/marketers/${eraseUser}/erase-locations`, { method: 'POST', body: JSON.stringify({ before: eraseBefore, reason: reason.trim() }) }))) setReason('');
            }}>Delete history</button>
          </div>
        </div>
      </Panel>
    </>
  );
}
