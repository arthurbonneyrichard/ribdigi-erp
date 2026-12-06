'use client';

/** Daily reports, performance, notifications, attendance history and account. */

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { api } from '../../lib/api';
import type { Sharing } from '../../components/FieldLocationSharer';
import { clock, dayWords, errorText, flagWords, hoursMinutes, money, percent, reportWords, todayLocal, when } from '../../lib/field';
import { Attachments, Card, Tag, post, useAction, useLoad, type FileRow, type Go, type Say } from './parts';
import { Targets, type Attendance, type Target } from './work';

export const TOTAL_WORDS: [string, string][] = [
  ['businesses_visited', 'Businesses visited'],
  ['visits', 'Visits'],
  ['new_businesses', 'New businesses registered'],
  ['interested_prospects', 'Interested prospects'],
  ['demos_conducted', 'Demonstrations conducted'],
  ['follow_ups_completed', 'Follow-ups completed'],
  ['meetings_held', 'Meetings held'],
  ['customers_converted', 'Customers converted'],
  ['visits_needing_review', 'Visits with doubtful location'],
];

const NARRATIVE: [string, string][] = [
  ['challenges', 'Challenges encountered'],
  ['feedback', 'Customer feedback'],
  ['observations', 'Important observations'],
  ['next_day_plan', 'Plans for the next working day'],
];

type Report = Record<string, any> & { id: string; report_date: string; status: string; totals: Record<string, number> };
type ReportDetail = Report & { history: { action: string; by: string | null; at: string; note: string | null }[]; attachments: FileRow[] };

export function Totals({ totals }: { totals: Record<string, number> }) {
  return (
    <dl className="fm-facts">
      {TOTAL_WORDS.map(([key, label]) => (
        <div key={key} style={{ display: 'contents' }}>
          <dt>{label}</dt>
          <dd>{totals?.[key] ?? 0}</dd>
        </div>
      ))}
    </dl>
  );
}

function ReportForm({ day, existing, say, done }: { day: string; existing?: ReportDetail; say: Say; done: (id: string) => void }) {
  const preview = useLoad<{ totals: Record<string, number> }>(`/field/reports/preview?day=${day}`, say);
  const [text, setText] = useState<Record<string, string>>(() => Object.fromEntries(NARRATIVE.map(([k]) => [k, existing?.[k] || ''])));
  const { busy, run } = useAction(say);
  const ready = NARRATIVE.every(([k]) => text[k].trim());
  return (
    <>
      <p className="fm-muted">These figures are counted from what you recorded on {dayWords(day)}.</p>
      {preview.data ? <Totals totals={preview.data.totals} /> : <p className="fm-muted">Counting…</p>}
      <div className="fm-form">
        {NARRATIVE.map(([key, label]) => (
          <label key={key} className="fm-wide">
            {label} *
            <textarea value={text[key]} maxLength={4000} placeholder="Write “None” if there is nothing to say" onChange={(e) => setText((t) => ({ ...t, [key]: e.target.value }))} />
          </label>
        ))}
        <div className="fm-actions fm-wide">
          <button
            type="button"
            className="fm-primary"
            disabled={busy || !ready}
            onClick={async () => {
              const res = await run(() => post('/field/reports', { report_date: day, ...text }));
              if (res) done((res as { data: { id: string } }).data.id);
            }}
          >
            {busy ? 'Sending…' : existing ? 'Send corrected report' : 'Send report'}
          </button>
        </div>
      </div>
    </>
  );
}

export function Reports({ id, go, say, refresh, dueFor }: { id: string; go: Go; say: Say; refresh: () => void; dueFor: string | null }) {
  const list = useLoad<Report[]>('/field/reports', say);
  const detail = useLoad<ReportDetail>(id ? `/field/reports/${id}` : null, say);
  const [day, setDay] = useState(dueFor || todayLocal());
  const sent = list.data?.find((r) => r.report_date === day);

  if (id) {
    const r = detail.data;
    if (!r) return <p className="fm-muted">Loading…</p>;
    const [words, tone] = reportWords(r.status);
    return (
      <>
        <div className="fm-actions"><button type="button" onClick={() => go({ tab: 'more', view: 'reports' })}>← All reports</button></div>
        <Card title={`Report for ${dayWords(r.report_date)}`} aside={<Tag tone={tone}>{words}</Tag>}>
          {r.review_note ? <div className="fm-banner is-warn">{r.reviewed_by_name}: {r.review_note}</div> : null}
          {r.status === 'changes_requested' ? (
            <ReportForm day={r.report_date} existing={r} say={say} done={() => { void detail.reload(); void list.reload(); refresh(); }} />
          ) : (
            <>
              <Totals totals={r.totals} />
              {NARRATIVE.map(([key, label]) => (<div key={key}><h3>{label}</h3><p style={{ whiteSpace: 'pre-wrap' }}>{r[key]}</p></div>))}
            </>
          )}
        </Card>
        <Card title="Attachments">
          <Attachments base="/field" ownerType="report" ownerId={r.id} files={r.attachments} onChange={detail.reload} say={say} locked={r.status === 'approved'} />
        </Card>
        <Card title="History">
          <ul className="fm-timeline">
            {r.history.map((h, i) => (
              <li key={i}><strong>{h.action.replace(/_/g, ' ')}</strong>{h.note ? <p>{h.note}</p> : null}<span className="fm-muted">{h.by} · {when(h.at)}</span></li>
            ))}
          </ul>
        </Card>
      </>
    );
  }

  return (
    <>
      <Card title="Daily report">
        <label>
          For which day
          <input type="date" value={day} min={todayLocal(-7)} max={todayLocal()} onChange={(e) => setDay(e.target.value || todayLocal())} />
        </label>
        {sent ? (
          <>
            <p>The report for {dayWords(day)} has been sent.</p>
            <button type="button" onClick={() => go({ tab: 'more', view: 'reports', report: sent.id })}>Open it</button>
          </>
        ) : list.data ? (
          <ReportForm key={day} day={day} say={say} done={(rid) => { void list.reload(); refresh(); go({ tab: 'more', view: 'reports', report: rid }); }} />
        ) : null}
        <p className="fm-muted">After sending, open the report to add photos, business cards or documents.</p>
      </Card>
      <Card title="Earlier reports">
        {list.data && !list.data.length ? <p className="fm-muted">None yet.</p> : null}
        <ul className="fm-list">
          {list.data?.map((r) => {
            const [words, tone] = reportWords(r.status);
            return (
              <li key={r.id}>
                <button type="button" className="fm-item fm-row" onClick={() => go({ tab: 'more', view: 'reports', report: r.id })}>
                  <span className="fm-row-main"><strong>{dayWords(r.report_date)}</strong><span className="fm-muted">{r.totals?.visits ?? 0} visits · version {r.version}{r.late ? ' · late' : ''}</span></span>
                  <Tag tone={tone}>{words}</Tag>
                </button>
              </li>
            );
          })}
        </ul>
      </Card>
    </>
  );
}

type Performance = {
  figures: Record<string, number | null>;
  trend: { month: string; label: string; verified_visits: number; visits: number; registrations: number; qualified_leads: number; conversions: number; revenue: number }[];
  targets: Target[];
  conversions: { id: string; business_name: string; converted_on: string; package_code: string; value: number; currency: string }[];
};

export function MyPerformance({ say }: { say: Say }) {
  const [from, setFrom] = useState(`${todayLocal().slice(0, 8)}01`);
  const [to, setTo] = useState(todayLocal());
  const { data } = useLoad<Performance>(`/field/performance?from=${from}&to=${to}`, say);
  const f = data?.figures;
  const rows: [string, string | number][] = f
    ? [
        ['New leads registered', f.registrations ?? 0], ['Qualified leads', f.qualified_leads ?? 0], ['Lead quality', percent(f.lead_quality_rate)],
        ['Conversions', f.conversions ?? 0], ['Conversion rate of leads registered', percent(f.conversion_rate)], ['Subscription value', money(f.revenue)],
        ['Demonstrations completed', f.demos_completed ?? 0], ['Demonstration success rate', percent(f.demo_success_rate)],
        ['Follow-up completion', percent(f.follow_up_rate)], ['Visits', f.visits ?? 0], ['Visits with supporting location', f.verified_visits ?? 0], ['Score', f.score ?? 0],
      ]
    : [];
  return (
    <>
      <Card title="My performance">
        <div className="fm-form">
          <label>From<input type="date" value={from} max={to} onChange={(e) => e.target.value && setFrom(e.target.value)} /></label>
          <label>To<input type="date" value={to} min={from} onChange={(e) => e.target.value && setTo(e.target.value)} /></label>
        </div>
        {f ? <dl className="fm-facts">{rows.map(([k, v]) => (<div key={k} style={{ display: 'contents' }}><dt>{k}</dt><dd>{v}</dd></div>))}</dl> : <p className="fm-muted">Loading…</p>}
        <p className="fm-muted">The score counts results, not only footsteps: a conversion is worth far more than a visit, and a visit without a supporting location earns nothing.</p>
      </Card>
      <Card title="Targets"><Targets targets={data?.targets || []} /></Card>
      <Card title="Last six months">
        <div className="fm-scroll">
          <table className="fm-table">
            <thead><tr><th scope="col">Month</th><th scope="col">Visits</th><th scope="col">Leads</th><th scope="col">Qualified</th><th scope="col">Converted</th></tr></thead>
            <tbody>{data?.trend.map((r) => (<tr key={r.month}><th scope="row">{r.label}</th><td>{r.visits}</td><td>{r.registrations}</td><td>{r.qualified_leads}</td><td>{r.conversions}</td></tr>))}</tbody>
          </table>
        </div>
      </Card>
      <Card title="My customers">
        {data && !data.conversions.length ? <p className="fm-muted">No conversions credited to you yet.</p> : null}
        <ul className="fm-list">
          {data?.conversions.map((c) => (
            <li key={c.id} className="fm-item"><strong>{c.business_name}</strong><span className="fm-muted">{dayWords(c.converted_on)} · {c.package_code} · {money(c.value, c.currency)}</span></li>
          ))}
        </ul>
      </Card>
    </>
  );
}

type Note = { id: string; title: string; message: string; status: string; created_at: string; entity_type: string | null; entity_id: string | null };

export function Notices({ say, go, onRead }: { say: Say; go: Go; onRead: () => void }) {
  const { data, reload } = useLoad<Note[]>('/notifications?limit=100', say);
  const { busy, run } = useAction(say);
  async function open(n: Note) {
    if (n.status === 'unread') {
      try { await api(`/notifications/${n.id}/read`, { method: 'PATCH' }); onRead(); void reload(); } catch (err) { say('err', errorText(err)); }
    }
    if (n.entity_type === 'mkt_prospect' && n.entity_id) go({ tab: 'leads', lead: n.entity_id });
    if (n.entity_type === 'mkt_report' && n.entity_id) go({ tab: 'more', view: 'reports', report: n.entity_id });
    if (n.entity_type === 'mkt_plan') go({ tab: 'visits' });
  }
  return (
    <Card title="Notifications" aside={<button type="button" className="fm-small" disabled={busy} onClick={async () => { if (await run(() => post('/notifications/read-all'), 'Marked as read')) { void reload(); onRead(); } }}>Mark all read</button>}>
      {data && !data.length ? <p className="fm-muted">Nothing yet.</p> : null}
      <ul className="fm-list">
        {data?.map((n) => (
          <li key={n.id}>
            <button type="button" className="fm-item fm-row" onClick={() => void open(n)}>
              <span className="fm-row-main"><strong>{n.title}</strong><span>{n.message}</span><span className="fm-muted">{when(n.created_at)}</span></span>
              {n.status === 'unread' ? <Tag tone="warn">New</Tag> : null}
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function AttendanceHistory({ say, sharing, retention }: { say: Say; sharing: Sharing; retention: { ping_retention_days: number; location_retention_days: number } }) {
  const { data } = useLoad<Attendance[]>('/field/attendance', say);
  return (
    <>
      <Card title="Attendance and location">
        <p>{sharing.notice}</p>
        <p className="fm-muted">
          Shared live positions are deleted after {retention.ping_retention_days} days. Positions on attendance and visit records are removed after {retention.location_retention_days} days.
        </p>
      </Card>
      <Card title="My attendance">
        {data && !data.length ? <p className="fm-muted">No attendance yet.</p> : null}
        <ul className="fm-list">
          {data?.map((a) => (
            <li key={a.id} className="fm-item">
              <div className="fm-head"><strong>{dayWords(a.work_date)}</strong><span>{hoursMinutes(a.minutes)}</span></div>
              <span className="fm-muted">{clock(a.checked_in_at)} to {a.checked_out_at ? clock(a.checked_out_at) : 'now'}{a.closed_by === 'system' ? ' · closed automatically' : ''}</span>
              {a.flags.length ? <span className="fm-muted">{a.flags.map(flagWords).join(' · ')}</span> : null}
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}

export function More({ go, unread, profile, signOut }: { go: Go; unread: number; profile: Record<string, any>; signOut: () => void }) {
  const [confirming, setConfirming] = useState(false);
  useEffect(() => { if (!confirming) return; const t = window.setTimeout(() => setConfirming(false), 6000); return () => window.clearTimeout(t); }, [confirming]);
  const links: [string, string][] = [['reports', 'Daily reports'], ['performance', 'Performance and targets'], ['notifications', `Notifications${unread ? ` (${unread} new)` : ''}`], ['attendance', 'Attendance and location']];
  return (
    <>
      <Card title={profile.full_name}>
        <dl className="fm-facts">
          <dt>Staff code</dt><dd>{profile.code}</dd>
          <dt>Username</dt><dd>{profile.username}</dd>
          <dt>Email</dt><dd>{profile.email}</dd>
          <dt>Territories</dt><dd>{profile.territories?.join(', ') || 'None assigned'}</dd>
        </dl>
      </Card>
      <ul className="fm-list">
        {links.map(([view, label]) => (
          <li key={view}><button type="button" className="fm-item fm-row" onClick={() => go({ tab: 'more', view })}><strong>{label}</strong><span aria-hidden="true">›</span></button></li>
        ))}
        <li><Link className="fm-link-btn" style={{ width: '100%' }} href="/security">Security and privacy</Link></li>
        <li>
          <button type="button" className="fm-danger" style={{ width: '100%' }} onClick={() => (confirming ? signOut() : setConfirming(true))}>
            {confirming ? 'Tap again to sign out' : 'Sign out'}
          </button>
        </li>
      </ul>
    </>
  );
}
