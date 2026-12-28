'use client';

import { useCallback, useEffect, useState } from 'react';
import PageHeader from '../../../components/PageHeader';
import { Metric, lastActiveLabel } from '../../../components/PlatformUi';
import '../platform/platform-ui.css';
import { api } from '../../../lib/api';
import { getMe } from '../../../lib/meCache';

const JOB_LABELS: Record<string, string> = {
  scan_low_stock: 'Low stock alerts',
  scan_payment_due: 'Payment due alerts',
  scan_quotation_expiry: 'Quotation expiry alerts',
  scan_recurring_expense_due: 'Recurring expense due alerts',
  scan_hr_escalations: 'Leave waiting on managers (HR alerts)',
  generate_recurring_expenses: 'Generate recurring expenses',
  run_due_backups: 'Due backups',
  scan_trial_lifecycle: 'Trial lifecycle',
  run_due_report_emails: 'Report emails',
  refresh_fx_rates: 'Refresh FX rates',
  sync_bank_feeds: 'Sync bank feeds',
  archive_cold_audit_logs: 'Archive cold audit logs',
  retry_due_webhooks: 'Retry webhooks',
  scan_ai_security_alerts: 'AI security alerts',
  send_weekly_ai_insight_digest: 'Weekly AI insight digest',
  process_subscription_renewals: 'Subscription renewals',
  run_automation_rules: 'Automation rules',
  sample_server_health: 'Server health reading',
  deliver_security_alerts: 'Security alert delivery',
  security_daily_summary: 'Daily security summary',
  scan_batch_expiry: 'Batch expiry alerts',
  expire_ecommerce_reservations: 'Release expired online order holds',
  sync_ecommerce_connectors: 'Sync online store connections',
  hotel_daily_close: 'Hotel daily close',
  sync_hotel_channels: 'Sync hotel booking channels',
  send_gym_renewal_reminders: 'Gym renewal reminders',
  run_integrity_checks: 'Books health check',
  scan_activity_controls: 'Activity review scan',
  house_crm_sweep: 'CRM campaigns and rules',
  scan_field_marketing: 'Field marketing checks',
};

const PLATFORM_VIEW_ROLES = new Set([
  'super_admin',
  'platform_owner',
  'platform_admin',
  'platform_support',
  'platform_finance',
]);

const RUN_ROLES = new Set(['super_admin', 'platform_owner']);

function every(minutes: number): string {
  if (minutes === 1440) return 'every day';
  if (minutes === 60) return 'every hour';
  if (minutes > 60 && minutes % 60 === 0) return `every ${minutes / 60} hours`;
  return `every ${minutes} min`;
}

function beatForJob(beat: Record<string, number | string> | null | undefined, job: string): string {
  if (!beat) return '—';
  const minutesKey = `${job}_minutes`;
  const secondsKey = `${job}_seconds`;
  const scheduleKey = `${job}_schedule`;
  if (typeof beat[minutesKey] === 'number') return every(beat[minutesKey] as number);
  if (typeof beat[secondsKey] === 'number') return `every ${beat[secondsKey]} sec`;
  if (typeof beat[scheduleKey] === 'string') return beat[scheduleKey];
  return '—';
}

export default function Page() {
  const [info, setInfo] = useState<any>(null);
  const [role, setRole] = useState('');
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<any>(null);

  const allowed = PLATFORM_VIEW_ROLES.has(role);
  const canRun = RUN_ROLES.has(role);

  const refresh = useCallback(async () => {
    const meRes = await getMe();
    const nextRole = meRes.data?.role || '';
    setRole(nextRole);
    setReady(true);
    if (!PLATFORM_VIEW_ROLES.has(nextRole)) {
      setInfo(null);
      return;
    }
    const jobsRes = await api('/jobs');
    setInfo(jobsRes.data || null);
  }, []);

  useEffect(() => {
    refresh().catch((err) => {
      setError(err.message || 'Failed to load jobs');
      setReady(true);
    });
  }, [refresh]);

  async function runJob(name: string, enqueue: boolean) {
    setError('');
    setMessage('');
    setBusy(`${name}:${enqueue ? 'enqueue' : 'run'}`);
    try {
      const q = enqueue ? '?enqueue=true' : '';
      const r = await api(`/jobs/${name}/run${q}`, { method: 'POST', body: '{}' });
      setLastResult(r.data || null);
      setMessage(r.message || (enqueue ? `Enqueued ${name}` : `Ran ${name}`));
    } catch (err: any) {
      setError(err.message || 'Job failed');
    } finally {
      setBusy(null);
    }
  }

  if (ready && !allowed) {
    return (
      <>
        <PageHeader title="Jobs"
        icon="clock" subtitle="This area is only available to Ribdigi House operators." />
      </>
    );
  }

  const jobs: string[] = info?.jobs || [];
  const beat = info?.beat || {};
  const results: Record<string, { last_run_at?: string | null; failures_in_a_row?: number; failed_companies?: number }> =
    info?.results || {};
  const failing = jobs.filter((name) => (results[name]?.failures_in_a_row || 0) > 0).length;
  const neverRun = jobs.filter((name) => !results[name]?.last_run_at).length;

  return (
    <div className="plat plat-jobs">
      <PageHeader
        className="plat-hero"
        kicker="Software owner"
        kickerClassName="plat-kicker"
        title="Jobs"
        icon="clock"
        subtitle="Background job handlers and schedules for Ribdigi House operators. Platform staff can view; platform owner can run or enqueue."
        subtitleClassName="plat-sub"
        actions={
          <button
            type="button"
            onClick={() => refresh().catch((e) => setError(e.message))}
            disabled={!!busy}
            aria-label="Refresh jobs list"
          >
            Refresh
          </button>
        }
      />

      <div className="plat-metrics" aria-label="Broker">
        <Metric
          label="Celery enabled"
          value={info?.celery_enabled ? 'Yes' : 'No'}
          note={info?.task_always_eager ? 'Always eager' : undefined}
        />
        <Metric label="Broker" value={info?.broker_configured ? 'Configured' : 'Not configured'} />
        <Metric label="Results" value={info?.result_backend_configured ? 'Configured' : 'Not configured'} />
        <Metric
          label="Failing jobs"
          value={failing}
          tone={failing > 0 ? 'bad' : undefined}
          note={failing > 0 ? 'Failed on the last run' : `${neverRun} not run since the server started`}
          icon="alert"
        />
      </div>

      <div className="plat-panel">
        <div className="plat-panel-head">
          <h2>Handlers</h2>
        </div>
        {jobs.length === 0 ? (
          <p className="muted">No jobs loaded</p>
        ) : (
          <div className="plat-table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Schedule</th>
                  <th>Last run</th>
                  <th className="col-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((name) => (
                  <tr key={name}>
                    <td>
                      <div className="plat-co">{JOB_LABELS[name] || name}</div>
                      <span className="plat-small">{name}</span>
                    </td>
                    <td>{beatForJob(beat, name)}</td>
                    <td>
                      {(() => {
                        const r = results[name];
                        if (!r?.last_run_at) return <span className="plat-small">Not run yet</span>;
                        const bad = (r.failures_in_a_row || 0) > 0;
                        return (
                          <span className="plat-lastrun">
                            <span className={bad ? 'plat-dot is-bad' : 'plat-dot is-ok'} aria-hidden="true" />
                            <span>
                              {bad
                                ? `Failed${(r.failures_in_a_row || 0) > 1 ? ` ${r.failures_in_a_row} times in a row` : ''}`
                                : 'Ran fine'}
                              {r.failed_companies ? ` · ${r.failed_companies} companies failed` : ''}
                              <span className="plat-small"> · {lastActiveLabel(r.last_run_at)}</span>
                            </span>
                          </span>
                        );
                      })()}
                    </td>
                    <td className="plat-actions-cell col-right">
                      {canRun ? (
                        <span className="plat-row-actions">
                          <button
                            type="button"
                            disabled={!!busy}
                            onClick={() => runJob(name, false)}
                            aria-label={`Run sync ${name}`}
                          >
                            {busy === `${name}:run` ? 'Running…' : 'Run sync'}
                          </button>
                          <button
                            type="button"
                            disabled={!!busy || !info?.celery_enabled}
                            title={!info?.celery_enabled ? 'Background processing is not available' : undefined}
                            onClick={() => runJob(name, true)}
                            aria-label={`Enqueue ${name}`}
                          >
                            {busy === `${name}:enqueue` ? 'Enqueue…' : 'Enqueue'}
                          </button>
                        </span>
                      ) : (
                        <span className="muted" style={{ fontSize: 12 }}>
                          View only
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {lastResult && (
        <div className="plat-panel">
          <div className="plat-panel-head">
            <h2>Last result</h2>
          </div>
          <pre className="plat-code">{JSON.stringify(lastResult, null, 2)}</pre>
        </div>
      )}

      {(error || message) && (
        <div className="plat-feedback-dock" aria-live="polite">
          {error ? (
            <div className="plat-toast is-bad" role="alert">
              <p>{error}</p>
              <button type="button" aria-label="Dismiss error" onClick={() => setError('')}>
                ×
              </button>
            </div>
          ) : null}
          {message ? (
            <div className="plat-toast" role="status">
              <p>{message}</p>
              <button type="button" aria-label="Dismiss message" onClick={() => setMessage('')}>
                ×
              </button>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
