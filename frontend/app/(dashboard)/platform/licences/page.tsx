'use client';

/**
 * Owner console: activation codes for the lifetime (own-machine) edition.
 * Make a code for a customer; they type it into the app once, online. The code is shown only when it is made.
 * "Move to a new computer" lets the same code be activated again after a computer was lost or replaced.
 */
import { useCallback, useEffect, useState } from 'react';
import PageHeader from '../../../../components/PageHeader';
import EmptyState from '../../../../components/EmptyState';
import { Tag } from '../../../../components/PlatformUi';
import { api } from '../../../../lib/api';
import { PROVISION_INDUSTRIES, industryLabel } from '../../../../lib/industries';
import { formatWhen } from '../../../../lib/format';
import Installers from './Installers';

type Row = {
  id: string;
  code_hint: string;
  company: string;
  slug: string;
  admin_email: string;
  industry: string;
  plan?: 'starter' | 'business' | null;
  extra_branches?: number;
  price_ghs?: number | null;
  limits?: { branches: number | null; devices: number | null };
  status: 'issued' | 'activated' | 'cancelled';
  machine?: string | null;
  created_at?: string | null;
  activated_at?: string | null;
};

const TONE: Record<Row['status'], 'ok' | 'info' | 'warn' | 'bad' | 'none'> = { issued: 'info', activated: 'ok', cancelled: 'none' };
const WORDS: Record<Row['status'], string> = { issued: 'Not used yet', activated: 'In use', cancelled: 'Cancelled' };
const EMPTY = { company: '', slug: '', admin_email: '', industry: 'retail', plan: '', extra_branches: 0 };
type PlanTable = Record<string, { label: string; price_ghs: number; devices_per_branch: number }>;
const cedis = (n: number) => `GH\u20B5${n.toLocaleString('en-GH')}`;

export default function PlatformLicencesPage() {
  const [rows, setRows] = useState<Row[]>([]);
  const [ready, setReady] = useState(true);
  const [plans, setPlans] = useState<PlanTable>({});
  const [extraPrice, setExtraPrice] = useState(0);
  const [form, setForm] = useState(EMPTY);
  const [newCode, setNewCode] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    try {
      const r = await api('/platform/licence-codes');
      setRows(Array.isArray(r?.data?.items) ? r.data.items : []);
      setReady(r?.data?.signing_ready !== false);
      setPlans(r?.data?.plans && typeof r.data.plans === 'object' ? r.data.plans : {});
      setExtraPrice(Number(r?.data?.extra_branch_price_ghs) || 0);
    } catch (err: any) {
      setError(err?.message || 'Could not load activation codes');
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function create() {
    setError('');
    setMessage('');
    setNewCode('');
    setBusy('create');
    try {
      const r = await api('/platform/licence-codes', {
        method: 'POST',
        body: JSON.stringify({
          company: form.company.trim(),
          slug: form.slug.trim().toLowerCase(),
          admin_email: form.admin_email.trim(),
          industry: form.industry.trim().toLowerCase() || 'retail',
          plan: form.plan || null,
          extra_branches: form.plan ? form.extra_branches : 0,
        }),
      });
      setNewCode(r?.data?.code || '');
      setForm(EMPTY);
      await load();
    } catch (err: any) {
      setError(err?.message || 'Could not make the code');
    } finally {
      setBusy('');
    }
  }

  async function act(row: Row, what: 'cancel' | 'reset-machine') {
    if (what === 'reset-machine' && !window.confirm(`Let ${row.company} activate on a new computer? Only do this when the old computer is lost or replaced. The old computer's licence cannot be taken back.`)) return;
    setBusy(row.id);
    setError('');
    setMessage('');
    try {
      const r = await api(`/platform/licence-codes/${encodeURIComponent(row.id)}/${what}`, { method: 'POST' });
      setMessage(r?.message || 'Saved');
      await load();
    } catch (err: any) {
      setError(err?.message || 'Could not save');
    } finally {
      setBusy('');
    }
  }

  const chosen = form.plan ? plans[form.plan] : null;
  const total = chosen ? chosen.price_ghs + form.extra_branches * extraPrice : null;
  const canCreate = form.company.trim().length >= 2 && form.slug.trim().length >= 2 && form.admin_email.includes('@');

  return (
    <div className="plat">
      <PageHeader
        className="plat-hero"
        kicker="Software owner"
        kickerClassName="plat-kicker"
        title="Lifetime licences and installers"
        icon="check"
        subtitle="Make a code for a customer of the own-machine edition. They type it into the app once, online. After that it works without any server."
        subtitleClassName="plat-sub"
      />
      {error ? <p className="erp-banner err" role="alert">{error}</p> : null}
      {message ? <p className="erp-banner ok" role="status">{message}</p> : null}
      {!ready ? <p className="erp-banner err" role="alert">Online activation is not set up on this server yet: the licence signing key is missing. Customers cannot activate until it is added.</p> : null}
      {newCode ? (
        <p className="erp-banner ok" role="status">
          Activation code: <strong aria-label="New activation code">{newCode}</strong>. Copy it now. It is not shown again.{' '}
          <button type="button" onClick={() => void navigator.clipboard?.writeText(newCode)}>Copy</button>
        </p>
      ) : null}
      <div className="plat-panel">
        <div className="plat-panel-head"><h2>New code</h2></div>
        <div className="plat-stack">
          <input aria-label="Licence company name" placeholder="Company name" value={form.company} maxLength={200} onChange={(e) => setForm({ ...form, company: e.target.value })} />
          <input aria-label="Licence company code" placeholder="Company code (sign-in), e.g. acme-shop" value={form.slug} maxLength={80} onChange={(e) => setForm({ ...form, slug: e.target.value })} />
          <input aria-label="Licence administrator email" placeholder="Administrator email" value={form.admin_email} maxLength={200} onChange={(e) => setForm({ ...form, admin_email: e.target.value })} />
          <label>
            Business type
            <select aria-label="Licence industry" value={form.industry} onChange={(e) => setForm({ ...form, industry: e.target.value })}>
              {PROVISION_INDUSTRIES.map((key) => (
                <option key={key} value={key}>{industryLabel(key)}</option>
              ))}
            </select>
          </label>
          <label>
            Plan (sets the price and the limits)
            <select aria-label="Licence plan" value={form.plan} onChange={(e) => setForm({ ...form, plan: e.target.value, extra_branches: e.target.value ? form.extra_branches : 0 })}>
              <option value="">No plan (no limits, no price)</option>
              {Object.entries(plans).map(([key, p]) => (
                <option key={key} value={key}>{p.label}: {cedis(p.price_ghs)}, {p.devices_per_branch} devices per branch</option>
              ))}
            </select>
          </label>
          {form.plan ? (
            <label>
              Extra branches ({cedis(extraPrice)} each)
              <input aria-label="Licence extra branches" type="number" min={0} max={50} value={form.extra_branches} onChange={(e) => setForm({ ...form, extra_branches: Math.max(0, Math.min(50, Math.floor(Number(e.target.value) || 0))) })} />
            </label>
          ) : null}
          {chosen && total !== null ? (
            <p className="muted" aria-live="polite">
              Price {cedis(total)}, paid once. Allows {1 + form.extra_branches} branch{form.extra_branches ? 'es' : ''} and {chosen.devices_per_branch * (1 + form.extra_branches)} devices in total, counting the main computer.
            </p>
          ) : null}
          <div>
            <button type="button" className="btn-ok" disabled={!canCreate || busy === 'create'} onClick={create}>Make activation code</button>
          </div>
        </div>
      </div>
      <div className="plat-panel">
        <div className="plat-panel-head"><h2>Codes</h2></div>
        {rows.length === 0 ? (
          <EmptyState title="No codes yet" />
        ) : (
          <div className="plat-table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Company</th>
                  <th scope="col">Code ends</th>
                  <th scope="col">Plan</th>
                  <th scope="col">Administrator</th>
                  <th scope="col">Status</th>
                  <th scope="col">Computer</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td className="plat-co">{row.company}<div className="muted">{row.slug}</div></td>
                    <td>…{row.code_hint}</td>
                    <td>
                      {row.plan && plans[row.plan] ? (
                        <>
                          {plans[row.plan].label}{row.extra_branches ? ` + ${row.extra_branches} extra branch${row.extra_branches > 1 ? 'es' : ''}` : ''}
                          {typeof row.price_ghs === 'number' ? <div className="muted">{cedis(row.price_ghs)}</div> : null}
                        </>
                      ) : (
                        <span className="muted">No limits</span>
                      )}
                    </td>
                    <td>{row.admin_email}</td>
                    <td>
                      <Tag tone={TONE[row.status]}>{WORDS[row.status]}</Tag>
                      {row.activated_at ? <div className="muted">{formatWhen(row.activated_at)}</div> : null}
                    </td>
                    <td>{row.machine || <span className="muted">—</span>}</td>
                    <td>
                      {row.status === 'issued' ? (
                        <button type="button" className="btn-danger" disabled={busy === row.id} onClick={() => act(row, 'cancel')}>Cancel code</button>
                      ) : row.status === 'activated' ? (
                        <button type="button" disabled={busy === row.id} onClick={() => act(row, 'reset-machine')}>Move to a new computer</button>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <Installers />
    </div>
  );
}
