'use client';

/** Home, attendance, visits, schedule and follow-ups. A position is read only when a button asks for it. */

import dynamic from 'next/dynamic';
import { useEffect, useState } from 'react';
import { api } from '../../lib/api';
import type { Sharing } from '../../components/FieldLocationSharer';
import {
  METRICS,
  OUTCOMES,
  STATUSES,
  clock,
  errorCode,
  errorText,
  filled,
  flagWords,
  hoursMinutes,
  localToIso,
  mapLink,
  money,
  percent,
  readPosition,
  todayLocal,
  when,
  wordFor,
  type Coordinates,
} from '../../lib/field';
import { Card, Options, Tag, post, useAction, useLoad, type Go, type Say } from './parts';

const StaffMap = dynamic(() => import('../../components/StaffMap'), { ssr: false });

export type VisitRow = {
  id: string; prospect_id: string; business_name: string; checked_in_at: string; checked_out_at: string | null; duration_minutes: number | null;
  in_location: Coordinates | null; business_location: Coordinates | null; distance_m: number | null; outcome_label: string | null; notes: string | null; flags: string[];
};
export type PlanRow = {
  id: string; prospect_id: string; business_name: string; status: string; notes: string | null; location: string | null; physical_address: string | null;
  district: string | null; phone: string | null; coordinates: Coordinates | null;
};
export type TaskRow = { id: string; kind_label: string; due_at: string; overdue: boolean; notes: string | null; status: string; outcome: string | null; prospect_id: string; business_name: string; phone: string | null };
export type Target = { id: string; metric: string; metric_label: string; period: string; target: number; actual: number; achievement_pct: number | null };
export type Attendance = { id: string; work_date: string; checked_in_at: string; checked_out_at: string | null; minutes: number; flags: string[]; closed_by: string | null; in_location: Coordinates | null };
export type Dashboard = {
  date: string; currency: string; stats: Record<string, number | null>; plan: PlanRow[]; visits_today: VisitRow[]; tasks_due: TaskRow[]; upcoming: TaskRow[];
  pipeline: Record<string, number>; targets: Target[]; attendance: Attendance | null; open_visit: VisitRow | null; report_today: string | null; report_due_for: string | null;
};

/** Check in at a business, sending the phone's position if it will give one. */
export async function startVisit(prospectId: string, say: Say) {
  const position = await readPosition();
  const res = await post('/field/visits/check-in', { prospect_id: prospectId, location: position.location, location_denied: position.denied });
  if (position.problem) say('warn', `Visit started without a location. ${position.problem}`);
  return res;
}

export function Targets({ targets }: { targets: Target[] }) {
  if (!targets.length) return <p className="fm-muted">No targets set yet.</p>;
  return (
    <ul className="fm-list">
      {targets.map((t) => (
        <li key={t.id} className="fm-item">
          <div className="fm-head">
            <span>{t.metric_label} <span className="fm-muted">({t.period})</span></span>
            <strong>{t.actual.toLocaleString()} / {t.target.toLocaleString()}</strong>
          </div>
          <div className="fm-bar" role="progressbar" aria-label={`${t.metric_label} ${t.period}`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(100, t.achievement_pct || 0)}>
            <span style={{ width: `${Math.min(100, t.achievement_pct || 0)}%` }} />
          </div>
          <span className="fm-muted">{percent(t.achievement_pct)} achieved</span>
        </li>
      ))}
    </ul>
  );
}

export function TaskList({ tasks, go, empty }: { tasks: TaskRow[]; go: Go; empty: string }) {
  if (!tasks.length) return <p className="fm-muted">{empty}</p>;
  return (
    <ul className="fm-list">
      {tasks.map((t) => (
        <li key={t.id}>
          <button type="button" className="fm-item fm-row" onClick={() => go({ tab: 'leads', lead: t.prospect_id })}>
            <span className="fm-row-main">
              <strong>{t.business_name}</strong>
              <span className="fm-muted">{t.kind_label} · {when(t.due_at)}</span>
              {t.notes ? <span className="fm-muted">{t.notes}</span> : null}
            </span>
            {t.status === 'open' ? <Tag tone={t.overdue ? 'bad' : 'info'}>{t.overdue ? 'Overdue' : 'Open'}</Tag> : <Tag tone={t.status === 'done' ? 'ok' : 'none'}>{t.status}</Tag>}
          </button>
        </li>
      ))}
    </ul>
  );
}

export function AttendanceCard({ dashboard, sharing, say, refresh, go }: {
  dashboard: Dashboard; sharing: Sharing; say: Say; refresh: () => void; go: Go;
}) {
  const { busy, run } = useAction(say);
  const duty = dashboard.attendance;

  async function press(direction: 'check-in' | 'check-out') {
    const result = await run(async () => {
      const position = await readPosition();
      try {
        const res = await post(`/field/attendance/${direction}`, { location: position.location, location_denied: position.denied });
        if (position.problem) say('warn', `Recorded without a location. ${position.problem}`);
        return res;
      } catch (err) {
        if (errorCode(err) === 'REPORT_DUE') go({ tab: 'more', view: 'reports' });
        throw err;
      }
    });
    if (result) {
      refresh();
      if (direction === 'check-out' && (result as { data?: { report_needed?: boolean } }).data?.report_needed) {
        say('warn', 'You have checked out. Please send your daily report.');
      }
    }
  }

  if (!sharing.notice_accepted) {
    return (
      <Card title="Before you start: location">
        <p>{sharing.notice}</p>
        <div className="fm-actions">
          <button type="button" className="fm-primary" disabled={busy} onClick={async () => { if (await run(() => post('/field/notice'))) refresh(); }}>
            I have read and accept this
          </button>
        </div>
      </Card>
    );
  }

  return (
    <Card title="Attendance" aside={<Tag tone={duty ? 'ok' : 'none'}>{duty ? 'On duty' : 'Off duty'}</Tag>}>
      <p>
        {duty
          ? `Checked in at ${clock(duty.checked_in_at)}, ${hoursMinutes(duty.minutes)} so far.${duty.flags.length ? ` Noted: ${duty.flags.map(flagWords).join(', ')}.` : ''}`
          : 'You are not checked in. Your location is not collected.'}
      </p>
      <div className="fm-actions">
        {duty ? (
          <button type="button" className="fm-danger" disabled={busy || Boolean(dashboard.open_visit)} onClick={() => void press('check-out')}>
            {busy ? 'Please wait…' : 'Check out from work'}
          </button>
        ) : (
          <button type="button" className="fm-primary" disabled={busy} onClick={() => void press('check-in')}>
            {busy ? 'Reading location…' : 'Check in for work'}
          </button>
        )}
      </div>
      {duty && dashboard.open_visit ? <p className="fm-muted">Check out of {dashboard.open_visit.business_name} before ending your day.</p> : null}
      {sharing.allowed ? (
        <>
          <label className="fm-check">
            <input
              type="checkbox"
              checked={sharing.consented}
              disabled={busy}
              onChange={async (e) => {
                const enabled = e.target.checked;
                if (await run(() => post('/field/sharing', { enabled }))) refresh();
              }}
            />
            Share my live location while I am checked in, between {sharing.work_start} and {sharing.work_end} on working days.
          </label>
          <p className="fm-muted">{sharing.active ? 'Sharing now.' : sharing.reason}</p>
        </>
      ) : (
        <p className="fm-muted">Live sharing is switched off for the whole team. Only your check-in and check-out positions are recorded.</p>
      )}
    </Card>
  );
}

export function Home({ dashboard, sharing, say, refresh, go }: { dashboard: Dashboard; sharing: Sharing; say: Say; refresh: () => void; go: Go }) {
  const s = dashboard.stats;
  const tiles: [string, string | number, Record<string, string>, boolean?][] = [
    ['Scheduled today', s.scheduled_today ?? 0, { tab: 'visits' }],
    ['Completed today', s.completed_today ?? 0, { tab: 'visits' }],
    ['Still to visit', s.pending_today ?? 0, { tab: 'visits' }],
    ['Businesses visited', s.businesses_visited ?? 0, { tab: 'visits' }],
    ['New leads this month', s.new_leads_month ?? 0, { tab: 'leads' }],
    ['Interested customers', s.interested ?? 0, { tab: 'leads' }],
    ['Demos scheduled', s.demos_scheduled ?? 0, { tab: 'tasks' }],
    ['Demos completed', s.demos_completed ?? 0, { tab: 'more', view: 'performance' }],
    ['Converted customers', s.converted ?? 0, { tab: 'more', view: 'performance' }],
    ['Follow-ups due', s.follow_ups_due ?? 0, { tab: 'tasks' }, Number(s.overdue) > 0],
    ['Sales this month', money(s.month_revenue as number, dashboard.currency), { tab: 'more', view: 'performance' }],
    ['Monthly target', s.month_target_pct == null ? 'Not set' : percent(s.month_target_pct as number), { tab: 'more', view: 'performance' }],
  ];
  return (
    <>
      {dashboard.report_due_for ? (
        <div className="fm-banner is-warn" role="status">
          Your daily report for {dashboard.report_due_for} has not been sent.{' '}
          <button type="button" className="fm-small" onClick={() => go({ tab: 'more', view: 'reports' })}>Write it</button>
        </div>
      ) : null}
      <AttendanceCard dashboard={dashboard} sharing={sharing} say={say} refresh={refresh} go={go} />
      {dashboard.open_visit ? (
        <Card title={`At ${dashboard.open_visit.business_name}`}>
          <p>Arrived at {clock(dashboard.open_visit.checked_in_at)}.</p>
          <div className="fm-actions">
            <button type="button" className="fm-primary" onClick={() => go({ tab: 'visits' })}>Check out of this visit</button>
          </div>
        </Card>
      ) : null}
      <div className="fm-actions">
        <button type="button" onClick={() => go({ tab: 'leads', new: '1' })}>Register a business</button>
        <button type="button" onClick={() => go({ tab: 'leads' })}>Visit an existing lead</button>
        <button type="button" onClick={() => go({ tab: 'more', view: 'reports' })}>Daily report{dashboard.report_today ? ' ✓' : ''}</button>
      </div>
      <div className="fm-grid">
        {tiles.map(([label, value, target, bad]) => (
          <button key={label} type="button" className={`fm-stat${bad ? ' is-bad' : ''}`} onClick={() => go(target)}>
            <span>{label}</span>
            <strong>{value}</strong>
            {label === 'Follow-ups due' && Number(s.overdue) > 0 ? <span>{s.overdue} overdue</span> : null}
          </button>
        ))}
      </div>
      <Card title="Today's activities">
        {!dashboard.plan.length && !dashboard.visits_today.length && !dashboard.tasks_due.length ? <p className="fm-muted">Nothing recorded or planned yet today.</p> : null}
        {dashboard.plan.filter((p) => p.status === 'planned').length ? <h3>Still to visit</h3> : null}
        <ul className="fm-list">
          {dashboard.plan.filter((p) => p.status === 'planned').map((p) => (
            <li key={p.id}>
              <button type="button" className="fm-item fm-row" onClick={() => go({ tab: 'leads', lead: p.prospect_id })}>
                <span className="fm-row-main"><strong>{p.business_name}</strong><span className="fm-muted">{p.location || p.district || p.physical_address}</span></span>
                <Tag tone="warn">Pending</Tag>
              </button>
            </li>
          ))}
        </ul>
        {dashboard.visits_today.length ? <h3>Visits</h3> : null}
        <ul className="fm-list">
          {dashboard.visits_today.map((v) => (
            <li key={v.id} className="fm-item">
              <strong>{v.business_name}</strong>
              <span className="fm-muted">{clock(v.checked_in_at)} to {v.checked_out_at ? clock(v.checked_out_at) : 'now'}{v.outcome_label ? ` · ${v.outcome_label}` : ''}</span>
            </li>
          ))}
        </ul>
        {dashboard.tasks_due.length ? <><h3>Follow-ups due</h3><TaskList tasks={dashboard.tasks_due} go={go} empty="" /></> : null}
      </Card>
      <Card title="Lead pipeline">
        <ul className="fm-list">
          {STATUSES.map(([key, label]) => (
            <li key={key} className="fm-head"><span>{label}</span><strong>{dashboard.pipeline[key] || 0}</strong></li>
          ))}
        </ul>
      </Card>
      <Card title="My targets"><Targets targets={dashboard.targets} /></Card>
    </>
  );
}

function CheckOut({ visit, say, done }: { visit: VisitRow; say: Say; done: () => void }) {
  const [outcome, setOutcome] = useState('');
  const [notes, setNotes] = useState('');
  const [follow, setFollow] = useState('');
  const [followNote, setFollowNote] = useState('');
  const { busy, run } = useAction(say);
  return (
    <Card title={`Check out: ${visit.business_name}`}>
      <p className="fm-muted">
        Arrived {when(visit.checked_in_at)}.
        {visit.distance_m != null ? ` Your position was ${visit.distance_m} m from the saved business pin.` : ''}
        {visit.flags.length ? ` Noted: ${visit.flags.map(flagWords).join(', ')}.` : ''}
      </p>
      <div className="fm-form">
        <label className="fm-wide">
          Outcome *
          <select value={outcome} onChange={(e) => setOutcome(e.target.value)}><Options list={OUTCOMES} blank="Choose…" /></select>
        </label>
        <label className="fm-wide">
          Notes: who you met and what was said
          <textarea value={notes} maxLength={4000} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <label>
          Follow up on{outcome === 'follow_up_required' ? ' *' : ''}
          <input type="datetime-local" value={follow} onChange={(e) => setFollow(e.target.value)} />
        </label>
        <label>
          Follow-up note
          <input value={followNote} maxLength={500} onChange={(e) => setFollowNote(e.target.value)} />
        </label>
        <div className="fm-actions fm-wide">
          <button
            type="button"
            className="fm-primary"
            disabled={busy || !outcome || (outcome === 'follow_up_required' && !follow)}
            onClick={async () => {
              const ok = await run(async () => {
                const position = await readPosition();
                const res = await post(`/field/visits/${visit.id}/check-out`, {
                  ...filled({ outcome, notes: notes.trim(), follow_up_at: follow ? localToIso(follow) : '', follow_up_note: followNote.trim() }),
                  location: position.location,
                  location_denied: position.denied,
                });
                if (position.problem) say('warn', `Checked out without a location. ${position.problem}`);
                return res;
              });
              if (ok) done();
            }}
          >
            {busy ? 'Saving…' : 'Check out'}
          </button>
        </div>
      </div>
    </Card>
  );
}

export function Visits({ dashboard, say, refresh, go }: { dashboard: Dashboard; say: Say; refresh: () => void; go: Go }) {
  const [day, setDay] = useState(todayLocal());
  const plan = useLoad<PlanRow[]>(`/field/plan?day=${day}`, say);
  const history = useLoad<VisitRow[]>('/field/visits?limit=100', say);
  const [search, setSearch] = useState('');
  const [found, setFound] = useState<{ id: string; business_name: string; district: string | null }[]>([]);
  const [showMap, setShowMap] = useState(false);
  const { busy, run } = useAction(say);
  const duty = Boolean(dashboard.attendance);

  useEffect(() => {
    const q = search.trim();
    if (q.length < 2) { setFound([]); return; }
    const timer = window.setTimeout(() => {
      api(`/field/prospects?limit=8&q=${encodeURIComponent(q)}`)
        .then((res) => setFound(res?.data?.items || []))
        .catch((err) => say('err', errorText(err)));
    }, 350);
    return () => window.clearTimeout(timer);
    // say is stable for the life of the page
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const changed = () => { void plan.reload(); void history.reload(); refresh(); };

  async function begin(prospectId: string) {
    if (await run(() => startVisit(prospectId, say))) { setSearch(''); changed(); }
  }

  const markers = (history.data || [])
    .filter((v) => v.in_location)
    .slice(0, 60)
    .map((v) => ({ id: `stop-${v.id}`, lat: v.in_location!.latitude, lon: v.in_location!.longitude, label: `${v.business_name}, ${when(v.checked_in_at)}`, tone: 'live' as const }));

  return (
    <>
      {dashboard.open_visit ? (
        <CheckOut visit={dashboard.open_visit} say={say} done={changed} />
      ) : (
        <Card title="Start a visit">
          {!duty ? <p className="fm-muted">Check in for work on the Home tab first.</p> : null}
          <label>
            Find an existing lead
            <input value={search} maxLength={100} placeholder="Type at least 2 letters" onChange={(e) => setSearch(e.target.value)} />
          </label>
          <ul className="fm-list">
            {found.map((p) => (
              <li key={p.id} className="fm-item fm-head">
                <span className="fm-row-main"><strong>{p.business_name}</strong><span className="fm-muted">{p.district}</span></span>
                <button type="button" className="fm-small fm-primary" disabled={busy || !duty} onClick={() => void begin(p.id)}>Check in</button>
              </li>
            ))}
          </ul>
          <div className="fm-actions">
            <button type="button" onClick={() => go({ tab: 'leads', new: '1' })}>Register a new business</button>
          </div>
        </Card>
      )}

      <Card title="Visit schedule">
        <label>Day<input type="date" value={day} onChange={(e) => setDay(e.target.value || todayLocal())} /></label>
        {plan.data && !plan.data.length ? <p className="fm-muted">Nothing scheduled for this day.</p> : null}
        <ol className="fm-list">
          {plan.data?.map((p, index) => (
            <li key={p.id} className="fm-item">
              <div className="fm-head">
                <strong>{index + 1}. {p.business_name}</strong>
                <Tag tone={p.status === 'done' ? 'ok' : p.status === 'missed' ? 'bad' : 'warn'}>{p.status === 'done' ? 'Completed' : p.status === 'missed' ? 'Missed' : 'Pending'}</Tag>
              </div>
              <span className="fm-muted">{[p.physical_address, p.location, p.district, p.notes].filter(Boolean).join(' · ')}</span>
              <div className="fm-actions">
                <button type="button" className="fm-small" onClick={() => go({ tab: 'leads', lead: p.prospect_id })}>Open</button>
                {mapLink(p.coordinates) ? <a className="fm-link-btn fm-small" href={mapLink(p.coordinates) as string} target="_blank" rel="noreferrer">Map</a> : null}
                {p.status === 'planned' && day === todayLocal() && !dashboard.open_visit ? (
                  <button type="button" className="fm-small fm-primary" disabled={busy || !duty} onClick={() => void begin(p.prospect_id)}>Check in</button>
                ) : null}
                {p.status === 'planned' ? (
                  <button type="button" className="fm-small" disabled={busy} onClick={async () => { if (await run(() => api(`/field/plan/${p.id}`, { method: 'DELETE' }))) changed(); }}>Remove</button>
                ) : null}
              </div>
            </li>
          ))}
        </ol>
        {(plan.data?.filter((p) => p.status === 'planned').length || 0) > 1 ? (
          <button
            type="button"
            disabled={busy}
            onClick={async () => {
              const ok = await run(async () => {
                // Your position is used once to order the list and is not saved.
                const position = await readPosition();
                return post('/field/plan/optimise', { visit_date: day, start: position.location });
              });
              if (ok) void plan.reload();
            }}
          >
            Order nearest first (straight-line distance)
          </button>
        ) : null}
        <PlanAdd day={day} say={say} done={changed} />
      </Card>

      <Card title="My visit history" aside={markers.length ? <button type="button" className="fm-small" onClick={() => setShowMap((v) => !v)}>{showMap ? 'Hide map' : 'Show map'}</button> : undefined}>
        {showMap ? <StaffMap markers={markers} height={320} label="Map of my visits" /> : null}
        {history.data && !history.data.length ? <p className="fm-muted">No visits yet.</p> : null}
        <ul className="fm-list">
          {history.data?.map((v) => (
            <li key={v.id}>
              <button type="button" className="fm-item fm-row" onClick={() => go({ tab: 'leads', lead: v.prospect_id })}>
                <span className="fm-row-main">
                  <strong>{v.business_name}</strong>
                  <span className="fm-muted">{when(v.checked_in_at)} · {v.checked_out_at ? hoursMinutes(v.duration_minutes) : 'in progress'}</span>
                  {v.outcome_label ? <span>{v.outcome_label}</span> : null}
                  {v.flags.length ? <span className="fm-muted">{v.flags.map(flagWords).join(' · ')}</span> : null}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}

function PlanAdd({ day, say, done }: { day: string; say: Say; done: () => void }) {
  const leads = useLoad<{ items: { id: string; business_name: string; status: string }[] }>('/field/prospects?limit=200', say);
  const [choice, setChoice] = useState('');
  const { busy, run } = useAction(say);
  const list = (leads.data?.items || [])
    .filter((p) => !['converted', 'lost', 'not_interested'].includes(p.status))
    .map((p) => [p.id, `${p.business_name} (${wordFor(STATUSES, p.status)})`] as [string, string]);
  return (
    <div className="fm-form">
      <label className="fm-wide">Add a lead to this day<select value={choice} onChange={(e) => setChoice(e.target.value)}><Options list={list} blank="Choose a lead…" /></select></label>
      <div className="fm-actions fm-wide">
        <button type="button" disabled={busy || !choice || day < todayLocal()} onClick={async () => { if (await run(() => post('/field/plan', { visit_date: day, prospect_ids: [choice] }))) { setChoice(''); done(); } }}>
          Add to schedule
        </button>
      </div>
    </div>
  );
}

export function Tasks({ say, go }: { say: Say; go: Go }) {
  const [status, setStatus] = useState('open');
  const { data, loading } = useLoad<TaskRow[]>(`/field/tasks?status=${status}`, say);
  return (
    <Card title="Follow-ups, demonstrations and meetings">
      <div className="fm-chips">
        {[['open', 'Open'], ['done', 'Done'], ['cancelled', 'Cancelled']].map(([key, label]) => (
          <button key={key} type="button" aria-pressed={status === key} onClick={() => setStatus(key)}>{label}</button>
        ))}
      </div>
      {loading && !data ? <p className="fm-muted">Loading…</p> : <TaskList tasks={data || []} go={go} empty="Nothing here." />}
      <p className="fm-muted">Open a business to schedule, complete or cancel its follow-ups.</p>
    </Card>
  );
}

export function metricLabel(key: string): string {
  return wordFor(METRICS, key);
}
