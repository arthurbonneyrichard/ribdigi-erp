'use client';

import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatWhen } from '../lib/format';
import { getMe } from '../lib/meCache';

type Alert = {
  id: string; rule: string; severity: string; status: string; title: string; detail: string;
  person: string | null; amount: number | null; occurred_at: string; outcome: string | null;
};
type Detail = Alert & { decisions: { action: string; note: string; by: string | null; at: string; self_review: boolean }[] };
type Settings = {
  values: Record<string, number | string[]>;
  labels: Record<string, string>;
  limits: string[];
  can_edit: boolean;
};

const REVIEWERS = new Set(['company_admin', 'super_admin', 'accountant']);
const STATUS_LABEL: Record<string, string> = { open: 'Waiting', reviewing: 'Being reviewed', closed: 'Closed' };
const ACTION_LABEL: Record<string, string> = {
  start_review: 'Start review',
  close_no_issue: 'Close: no issue',
  close_action_taken: 'Close: action taken',
  reopen: 'Reopen',
};

export default function ActivityReviewPanel() {
  const [allowed, setAllowed] = useState(false);
  const [status, setStatus] = useState('open');
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [note, setNote] = useState('');
  const [settings, setSettings] = useState<Settings | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  useEffect(() => {
    getMe()
      .then((me) => setAllowed(REVIEWERS.has(me.data?.role || '')))
      .catch(() => setAllowed(false));
  }, []);

  const load = useCallback(async () => {
    const res = await api(`/controls/alerts${status ? `?status=${status}` : ''}`);
    setAlerts(res.data?.items || []);
  }, [status]);

  const loadSettings = useCallback(async () => {
    const res = await api('/controls/settings');
    setSettings(res.data);
    const next: Record<string, string> = {};
    for (const [key, value] of Object.entries(res.data.values)) {
      next[key] = Array.isArray(value) ? value.join(', ') : String(value);
    }
    setDraft(next);
  }, []);

  useEffect(() => {
    if (!allowed) return;
    setError('');
    Promise.all([load(), loadSettings()]).catch((e) => setError(e.message));
  }, [allowed, load, loadSettings]);

  async function act(work: () => Promise<void>) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await work();
    } catch (e: any) {
      setError(e?.message || 'That did not work.');
    } finally {
      setBusy(false);
    }
  }

  const scan = () =>
    act(async () => {
      const res = await api('/controls/scan', { method: 'POST', body: '{}' });
      setMessage(`${res.data.created} new item(s) from the last 30 days.`);
      await load();
    });

  const open = (id: string) =>
    act(async () => {
      setNote('');
      setDetail((await api(`/controls/alerts/${id}`)).data);
    });

  const decide = (action: string) =>
    act(async () => {
      if (!detail) return;
      const res = await api(`/controls/alerts/${detail.id}/decisions`, {
        method: 'POST',
        body: JSON.stringify({ action, note: note.trim() }),
      });
      setDetail(res.data);
      setNote('');
      await load();
    });

  const save = () =>
    act(async () => {
      if (!settings) return;
      const body: Record<string, unknown> = {};
      for (const key of Object.keys(settings.labels)) {
        if (draft[key] !== undefined && draft[key].trim() !== '') body[key] = Number(draft[key]);
      }
      body.approver_roles = (draft.approver_roles || '').split(',').map((s) => s.trim()).filter(Boolean);
      await api('/controls/settings', { method: 'PATCH', body: JSON.stringify(body) });
      setMessage('Limits and review points saved.');
      await loadSettings();
    });

  if (!allowed) return null;

  const actions = !detail ? [] : detail.status === 'closed' ? ['reopen'] : detail.status === 'open'
    ? ['start_review', 'close_no_issue', 'close_action_taken']
    : ['close_no_issue', 'close_action_taken'];

  return (
    <section className="card audit-ui-keep" aria-labelledby="activity-review-heading">
      <h2 id="activity-review-heading">Activity review</h2>
      <p className="muted">
        Large refunds and discounts, stock written off, till differences, price and access changes. An item here is a
        reason to look at the records. It does not mean anyone did anything wrong.
      </p>
      {error && <p className="audit-ui-alert" role="alert">{error}</p>}
      {message && <p className="audit-ui-ok" role="status">{message}</p>}
      <div className="audit-ui-filters">
        <label className="audit-ui-field">
          <span className="audit-ui-label">Show</span>
          <select value={status} onChange={(e) => { setDetail(null); setStatus(e.target.value); }} aria-label="Activity review status">
            <option value="open">Waiting</option>
            <option value="reviewing">Being reviewed</option>
            <option value="closed">Closed</option>
            <option value="">All</option>
          </select>
        </label>
        <button type="button" onClick={() => void scan()} disabled={busy} aria-label="Scan recent activity">
          Check recent activity
        </button>
      </div>
      <table className="table compact">
        <thead>
          <tr><th>When</th><th>What</th><th>Recorded under</th><th>State</th><th /></tr>
        </thead>
        <tbody>
          {alerts.map((a) => (
            <tr key={a.id}>
              <td>{formatWhen(a.occurred_at)}</td>
              <td>{a.title}<div className="muted">{a.detail}</div></td>
              <td>{a.person || ''}</td>
              <td>{STATUS_LABEL[a.status] || a.status}{a.severity === 'high' ? ', check first' : ''}</td>
              <td><button type="button" onClick={() => void open(a.id)} aria-label={`Review ${a.title}`}>Review</button></td>
            </tr>
          ))}
          {!alerts.length && <tr><td colSpan={5} className="muted">Nothing here.</td></tr>}
        </tbody>
      </table>

      {detail && (
        <div role="region" aria-label="Review item">
          <h3>{detail.title}</h3>
          <p>{detail.detail}</p>
          <ul>
            {detail.decisions.map((d, i) => (
              <li key={i}>{ACTION_LABEL[d.action] || d.action} by {d.by || 'staff'}{d.self_review ? ' (own activity, no other reviewer)' : ''}, {formatWhen(d.at)}: {d.note}</li>
            ))}
          </ul>
          <label className="audit-ui-field">
            <span className="audit-ui-label">What you checked (required)</span>
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} aria-label="Review note" />
          </label>
          <div className="audit-ui-filters">
            {actions.map((x) => (
              <button type="button" key={x} onClick={() => void decide(x)} disabled={busy || note.trim().length < 3}>
                {ACTION_LABEL[x]}
              </button>
            ))}
          </div>
        </div>
      )}

      {settings && (
        <details>
          <summary>Limits and review points</summary>
          <p className="muted">
            A limit of 0 is off. Above a limit, only an administrator or a listed approver role can enter the action.
          </p>
          <div className="audit-ui-filters">
            {Object.entries(settings.labels).map(([key, label]) => (
              <label className="audit-ui-field" key={key}>
                <span className="audit-ui-label">{label}</span>
                <input type="number" min={0} step="any" value={draft[key] ?? ''} disabled={!settings.can_edit}
                  onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} aria-label={label} />
              </label>
            ))}
            <label className="audit-ui-field">
              <span className="audit-ui-label">Approver roles (comma separated)</span>
              <input value={draft.approver_roles ?? ''} disabled={!settings.can_edit} placeholder="store_manager"
                onChange={(e) => setDraft({ ...draft, approver_roles: e.target.value })} aria-label="Approver roles" />
            </label>
          </div>
          {settings.can_edit && (
            <button type="button" onClick={() => void save()} disabled={busy} aria-label="Save control limits">Save</button>
          )}
        </details>
      )}
    </section>
  );
}
