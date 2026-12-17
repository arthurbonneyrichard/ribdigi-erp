'use client';

/** The company's error log, for its administrator. Everything shown is text; nothing is rendered as HTML. */

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import PageHeader from '../../../../components/PageHeader';
import { api } from '../../../../lib/api';
import { formatWhen } from '../../../../lib/format';
import { useCompanyFormat } from '../../../../lib/useCompanyFormat';
import '../audit-ui.css';
import './error-log.css';

type Row = {
  id: string; reference: string | null; source: string; category: string; severity: string; title: string; message: string;
  module: string; method: string; path: string; status_code: number | null; diagnostic: string | null; device_id: string | null;
  user_name: string; occurrences: number; first_seen_at: string; last_seen_at: string;
  resolved_at: string | null; resolved_by_name: string; resolution_note: string | null;
};
type Stats = { open: number; critical_open: number; resolved: number; seen_last_24h: number; recurring: Row[] };

const CATEGORIES: [string, string][] = [
  ['', 'All kinds'], ['network', 'Network'], ['printer', 'Printer'], ['authentication', 'Sign-in'], ['access', 'Access denied'],
  ['database', 'Database'], ['server', 'Server'], ['pos', 'Point of Sale'], ['sync', 'Offline sync'], ['page', 'Screen crash'],
  ['validation', 'Refused entries'],
];
const kindName = (value: string) => CATEGORIES.find(([key]) => key === value)?.[1] || value;

export default function ErrorLogPage() {
  const company = useCompanyFormat();
  const [rows, setRows] = useState<Row[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [state, setState] = useState('open');
  const [category, setCategory] = useState('');
  const [severity, setSeverity] = useState('');
  const [reference, setReference] = useState('');
  const [applied, setApplied] = useState('');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    const query = new URLSearchParams({ state });
    if (category) query.set('category', category);
    if (severity) query.set('severity', severity);
    if (applied) query.set('reference', applied);
    try {
      const [list, totals] = await Promise.all([api(`/error-reports?${query}`), api('/error-reports/stats')]);
      setRows(list.data || []);
      setStats(totals.data || null);
      setError('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The error log could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, [state, category, severity, applied]);

  useEffect(() => {
    void load();
  }, [load]);

  async function change(row: Row) {
    try {
      if (row.resolved_at) await api(`/error-reports/${row.id}/reopen`, { method: 'POST' });
      else await api(`/error-reports/${row.id}/resolve`, { method: 'POST', body: JSON.stringify({ note: notes[row.id]?.trim() || null }) });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That could not be changed.');
    }
  }

  const when = (value: string) => formatWhen(value, company);

  return (
    <div className="audit-ui error-log">
      <PageHeader
        title="Error log"
        subtitle="Problems the ERP and your devices ran into. Repeats of one problem are counted on one line."
        actions={<Link href="/audit">Back to Audit</Link>}
      />
      {error && <p className="audit-ui-alert" role="alert">{error}</p>}

      {stats ? (
        <div className="error-log-tiles">
          {([['Open problems', stats.open], ['Critical, open', stats.critical_open], ['Seen in the last 24 hours', stats.seen_last_24h], ['Resolved', stats.resolved]] as const).map(
            ([label, value]) => (
              <div key={label} className="card error-log-tile">
                <span>{label}</span>
                <strong>{value}</strong>
              </div>
            ),
          )}
        </div>
      ) : null}

      {stats?.recurring.length ? (
        <section className="card" aria-labelledby="recurring-heading">
          <h2 id="recurring-heading">Keeps happening</h2>
          <ul className="error-log-recurring">
            {stats.recurring.map((r) => (
              <li key={r.id}>
                <strong>{r.occurrences} times</strong> {r.title}
                {r.module ? ` · ${r.module}` : ''} · last {when(r.last_seen_at)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="card audit-ui-keep" aria-labelledby="errors-heading">
        <h2 id="errors-heading">Problems</h2>
        <form
          className="audit-ui-filters"
          onSubmit={(e) => {
            e.preventDefault();
            const wanted = reference.trim();
            if (wanted && !/^[A-Za-z0-9._:-]{4,64}$/.test(wanted)) {
              setError('Enter the reference exactly as the pop-up showed it.');
              return;
            }
            setApplied(wanted);
          }}
        >
          <label className="audit-ui-field">
            <span>Status</span>
            <select aria-label="Error status filter" value={state} onChange={(e) => setState(e.target.value)}>
              <option value="open">Unresolved</option>
              <option value="resolved">Resolved</option>
              <option value="all">All</option>
            </select>
          </label>
          <label className="audit-ui-field">
            <span>Kind</span>
            <select aria-label="Error kind filter" value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map(([key, label]) => (
                <option key={key} value={key}>{label}</option>
              ))}
            </select>
          </label>
          <label className="audit-ui-field">
            <span>Seriousness</span>
            <select aria-label="Error severity filter" value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option value="">Any</option>
              <option value="critical">Critical</option>
              <option value="error">Error</option>
              <option value="warning">Warning</option>
            </select>
          </label>
          <label className="audit-ui-field">
            <span>Reference from a pop-up</span>
            <input aria-label="Error reference" value={reference} maxLength={64} onChange={(e) => setReference(e.target.value)} />
          </label>
          <button type="submit" aria-label="Find error reference">Find</button>
        </form>

        {loading ? <p role="status">Loading…</p> : null}
        {!loading && !rows.length && !error ? <p>No problems match.</p> : null}
        <ul className="error-log-list">
          {rows.map((r) => (
            <li key={r.id} className={`error-log-row is-${r.severity}`}>
              <div className="error-log-head">
                <span className="error-log-tag">{r.severity}</span>
                <strong>{r.title}</strong>
                <span>{kindName(r.category)}{r.module ? ` · ${r.module}` : ''}</span>
                {r.occurrences > 1 ? <span>{r.occurrences} times</span> : null}
              </div>
              <p>{r.message}</p>
              <p className="error-log-meta">
                Last {when(r.last_seen_at)}
                {r.occurrences > 1 ? ` · first ${when(r.first_seen_at)}` : ''}
                {r.user_name ? ` · ${r.user_name}` : ''}
                {r.device_id ? ` · device ${r.device_id.slice(0, 12)}` : ''}
              </p>
              <p className="error-log-meta">
                {r.path ? `${r.method} ${r.path}` : ''}
                {r.status_code ? ` · code ${r.status_code}` : ''}
                {r.diagnostic ? ` · ${r.diagnostic}` : ''}
                {r.reference ? ` · reference ${r.reference}` : ''}
              </p>
              {r.resolved_at ? (
                <p className="error-log-meta">
                  Resolved {when(r.resolved_at)}{r.resolved_by_name ? ` by ${r.resolved_by_name}` : ''}
                  {r.resolution_note ? `: ${r.resolution_note}` : ''}
                </p>
              ) : null}
              <div className="error-log-actions">
                {r.resolved_at ? null : (
                  <input
                    aria-label={`Resolution note for ${r.title}`}
                    placeholder="What fixed it (optional)"
                    maxLength={500}
                    value={notes[r.id] || ''}
                    onChange={(e) => setNotes((all) => ({ ...all, [r.id]: e.target.value }))}
                  />
                )}
                <button type="button" className={r.resolved_at ? undefined : 'btn-ok'} aria-label={`${r.resolved_at ? 'Reopen' : 'Resolve'} ${r.title}`} onClick={() => void change(r)}>
                  {r.resolved_at ? 'Reopen' : 'Mark resolved'}
                </button>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
