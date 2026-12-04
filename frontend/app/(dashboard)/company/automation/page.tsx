'use client';

import { useCallback, useEffect, useState } from 'react';
import FormModal from '../../../../components/FormModal';
import PageHeader from '../../../../components/PageHeader';
import { api } from '../../../../lib/api';

type Trigger = { trigger: string; label: string; params: Record<string, { min: number; max: number; default: number }> };
type Rule = {
  id: string;
  name: string;
  trigger: string;
  trigger_label?: string;
  params: Record<string, number>;
  recipient_roles: string[];
  cooldown_hours: number;
  is_active: boolean;
  consecutive_failures: number;
  last_run_at?: string | null;
  last_notified_at?: string | null;
};
type Run = { id: string; rule_id: string; source: string; status: string; matched_count: number; summary?: string | null; error?: string | null; at?: string | null };

const ROLE_CHOICES = ['company_admin', 'store_manager', 'accountant', 'sales_officer', 'inventory_officer'];
const pretty = (s: string) => s.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

export default function Page() {
  const [triggers, setTriggers] = useState<Trigger[]>([]);
  const [rules, setRules] = useState<Rule[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [name, setName] = useState('');
  const [trigger, setTrigger] = useState('');
  const [params, setParams] = useState<Record<string, string>>({});
  const [roles, setRoles] = useState<string[]>(['company_admin']);
  const [cooldown, setCooldown] = useState('24');
  const [preview, setPreview] = useState<{ rule: Rule; result: any } | null>(null);

  const refresh = useCallback(async () => {
    const [t, r, h] = await Promise.all([api('/automation/triggers'), api('/automation/rules'), api('/automation/runs?limit=30')]);
    setTriggers(t.data || []);
    setRules(r.data || []);
    setRuns(h.data || []);
  }, []);

  useEffect(() => {
    refresh().catch((e) => setError(e.message));
  }, [refresh]);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await fn();
    } catch (e: any) {
      setError(e.message || 'Something went wrong');
    } finally {
      setBusy(false);
    }
  }

  const selected = triggers.find((t) => t.trigger === trigger);

  function pickTrigger(value: string) {
    setTrigger(value);
    const spec = triggers.find((t) => t.trigger === value);
    const next: Record<string, string> = {};
    Object.entries(spec?.params || {}).forEach(([k, v]) => (next[k] = String(v.default)));
    setParams(next);
  }

  const create = () =>
    run(async () => {
      const body: Record<string, unknown> = {
        name: name.trim(),
        trigger,
        recipient_roles: roles,
        cooldown_hours: Number(cooldown) || 24,
      };
      const p: Record<string, number> = {};
      Object.entries(params).forEach(([k, v]) => (p[k] = Number(v)));
      if (Object.keys(p).length) body.params = p;
      await api('/automation/rules', { method: 'POST', body: JSON.stringify(body) });
      setAddOpen(false);
      setName('');
      setTrigger('');
      setMessage('Rule created');
      await refresh();
    });

  const toggle = (r: Rule) =>
    run(async () => {
      await api(`/automation/rules/${r.id}`, { method: 'PATCH', body: JSON.stringify({ is_active: !r.is_active }) });
      setMessage(r.is_active ? `Rule ${r.name} switched off` : `Rule ${r.name} switched on`);
      await refresh();
    });

  const remove = (r: Rule) =>
    run(async () => {
      await api(`/automation/rules/${r.id}`, { method: 'DELETE' });
      setMessage('Rule deleted');
      await refresh();
    });

  const test = (r: Rule, previewOnly: boolean) =>
    run(async () => {
      const res = await api(`/automation/rules/${r.id}/run${previewOnly ? '?preview=true' : ''}`, { method: 'POST' });
      if (previewOnly) setPreview({ rule: r, result: res.data });
      else setMessage(res.data?.summary || `Ran ${r.name}`);
      await refresh();
    });

  return (
    <div className="work">
      <PageHeader
        title="Automation rules"
        subtitle="Tell the system to watch for things and alert your team — low stock, batches about to expire, unpaid invoices, expenses waiting for approval, leads to follow up. Each rule alerts again only when something new turns up, and switches itself off if it keeps failing."
        actions={
          <button type="button" className="list-btn-primary" onClick={() => setAddOpen(true)} aria-label="Add an automation rule">
            Add a rule
          </button>
        }
      />
      {error && <p className="erp-banner err" role="alert">{error}</p>}
      {message && <p className="erp-banner ok" role="status">{message}</p>}

      <table className="table">
        <thead>
          <tr><th>Rule</th><th>Watches for</th><th>Tells</th><th>Last run</th><th>Status</th><th></th></tr>
        </thead>
        <tbody>
          {rules.length === 0 && <tr><td colSpan={6} className="muted">No rules yet. Add one to get started.</td></tr>}
          {rules.map((r) => (
            <tr key={r.id}>
              <td>{r.name}</td>
              <td>{r.trigger_label || pretty(r.trigger)}</td>
              <td>{r.recipient_roles.map(pretty).join(', ')}</td>
              <td>{r.last_run_at ? r.last_run_at.replace('T', ' ').slice(0, 16) : 'Never'}</td>
              <td>
                {r.is_active ? 'On' : r.consecutive_failures >= 5 ? 'Off (failed too often)' : 'Off'}
              </td>
              <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <button type="button" disabled={busy} onClick={() => test(r, true)} aria-label={`Preview rule ${r.name}`}>Preview</button>
                <button type="button" className="btn-ok" disabled={busy} onClick={() => test(r, false)} aria-label={`Run rule ${r.name} now`}>Run now</button>
                <button type="button" className={r.is_active ? 'btn-danger' : 'btn-ok'} disabled={busy} onClick={() => toggle(r)} aria-label={`${r.is_active ? 'Switch off' : 'Switch on'} rule ${r.name}`}>
                  {r.is_active ? 'Switch off' : 'Switch on'}
                </button>
                <button type="button" className="btn-danger" disabled={busy} onClick={() => remove(r)} aria-label={`Delete rule ${r.name}`}>Delete</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="card" style={{ marginTop: 16 }}>
        <h3>Recent runs</h3>
        {runs.length === 0 ? (
          <p className="muted">Nothing has run yet.</p>
        ) : (
          <table className="table">
            <thead><tr><th>When</th><th>Rule</th><th>How</th><th>Result</th><th>Found</th><th>Detail</th></tr></thead>
            <tbody>
              {runs.map((x) => (
                <tr key={x.id}>
                  <td>{x.at ? x.at.replace('T', ' ').slice(0, 16) : '—'}</td>
                  <td>{rules.find((r) => r.id === x.rule_id)?.name || '—'}</td>
                  <td>{pretty(x.source)}</td>
                  <td>{pretty(x.status)}</td>
                  <td>{x.matched_count}</td>
                  <td>{x.error || x.summary || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {addOpen && (
        <FormModal
          title="Add an automation rule"
          busy={busy}
          dirty={Boolean(name.trim() || trigger)}
          onClose={() => setAddOpen(false)}
          footer={
            <button type="button" className="btn-ok" onClick={create} disabled={busy || name.trim().length < 2 || !trigger || roles.length === 0} aria-label="Save automation rule">
              Save rule
            </button>
          }
        >
          <div style={{ display: 'grid', gap: 8 }}>
            <label>Name<input aria-label="Automation rule name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Tell me about low stock" /></label>
            <label>Watch for
              <select aria-label="Automation trigger" value={trigger} onChange={(e) => pickTrigger(e.target.value)}>
                <option value="">Choose…</option>
                {triggers.map((t) => <option key={t.trigger} value={t.trigger}>{t.label}</option>)}
              </select>
            </label>
            {selected && Object.entries(selected.params).map(([k, v]) => (
              <label key={k}>{pretty(k)} ({v.min}–{v.max})
                <input aria-label={`Automation setting ${k}`} inputMode="numeric" value={params[k] ?? ''} onChange={(e) => setParams({ ...params, [k]: e.target.value })} />
              </label>
            ))}
            <fieldset>
              <legend>Also email or text these roles</legend>
              {ROLE_CHOICES.map((role) => (
                <label key={role} style={{ display: 'block' }}>
                  <input
                    type="checkbox"
                    aria-label={`Notify ${role}`}
                    checked={roles.includes(role)}
                    onChange={(e) => setRoles(e.target.checked ? [...roles, role] : roles.filter((x) => x !== role))}
                  />{' '}
                  {pretty(role)}
                </label>
              ))}
            </fieldset>
            <label>Don&apos;t repeat the same alert for (hours)
              <input aria-label="Automation cooldown hours" inputMode="numeric" value={cooldown} onChange={(e) => setCooldown(e.target.value)} />
            </label>
          </div>
        </FormModal>
      )}

      {preview && (
        <FormModal title={`Preview: ${preview.rule.name}`} onClose={() => setPreview(null)}>
          <p>{preview.result?.matched_count ?? 0} found. Nothing was sent.</p>
          {preview.result?.summary && <p className="muted">{preview.result.summary}</p>}
        </FormModal>
      )}
    </div>
  );
}
