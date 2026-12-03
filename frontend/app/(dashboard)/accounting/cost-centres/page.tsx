'use client';

import { useCallback, useEffect, useState } from 'react';
import FormModal from '../../../../components/FormModal';
import PageHeader from '../../../../components/PageHeader';
import { api } from '../../../../lib/api';
import { formatMoney } from '../../../../lib/format';

type Centre = { id: string; code: string; name: string; kind: string; is_active: boolean };
type Account = { id: string; code: string; name: string; account_type: string };
type Item = {
  budget_id: string;
  account_id: string;
  account_code: string;
  account_name: string;
  type: string;
  cost_centre_id: string | null;
  budget_ytd: number;
  actual_ytd: number;
  variance: number;
  variance_pct: number | null;
  annual_budget: number;
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export default function Page() {
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [centres, setCentres] = useState<Centre[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [totals, setTotals] = useState<any>(null);
  const [scope, setScope] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [centreOpen, setCentreOpen] = useState(false);
  const [cForm, setCForm] = useState({ code: '', name: '', kind: 'cost' });
  const [budgetOpen, setBudgetOpen] = useState(false);
  const [bForm, setBForm] = useState({ account_id: '', cost_centre_id: '', monthly: Array(12).fill('') as string[] });
  const [result, setResult] = useState<{ centre: Centre; data: any } | null>(null);

  const refresh = useCallback(async () => {
    const q = new URLSearchParams({ year: String(year) });
    if (scope) q.set('cost_centre_id', scope);
    const [c, a, b] = await Promise.all([
      api('/accounting/cost-centres'),
      api('/accounting/accounts'),
      api(`/accounting/budget-vs-actual?${q}`),
    ]);
    setCentres(c.data || []);
    setAccounts((a.data || []).filter((x: Account) => x.account_type === 'income' || x.account_type === 'expense'));
    setItems(b.data?.items || []);
    setTotals(b.data?.totals || null);
  }, [year, scope]);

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

  const createCentre = () =>
    run(async () => {
      await api('/accounting/cost-centres', {
        method: 'POST',
        body: JSON.stringify({ code: cForm.code.trim(), name: cForm.name.trim(), kind: cForm.kind }),
      });
      setCentreOpen(false);
      setCForm({ code: '', name: '', kind: 'cost' });
      setMessage('Cost centre created');
      await refresh();
    });

  const toggleCentre = (c: Centre) =>
    run(async () => {
      await api(`/accounting/cost-centres/${c.id}`, { method: 'PATCH', body: JSON.stringify({ is_active: !c.is_active }) });
      setMessage(c.is_active ? `${c.name} deactivated` : `${c.name} activated`);
      await refresh();
    });

  const showResult = (c: Centre) =>
    run(async () => {
      const r = await api(`/accounting/cost-centres/${c.id}/summary`);
      setResult({ centre: c, data: r.data });
    });

  const saveBudget = () =>
    run(async () => {
      const body: Record<string, unknown> = {
        year,
        account_id: bForm.account_id,
        monthly: bForm.monthly.map((x) => Number(x) || 0),
      };
      if (bForm.cost_centre_id) body.cost_centre_id = bForm.cost_centre_id;
      await api('/accounting/budgets', { method: 'PUT', body: JSON.stringify(body) });
      setBudgetOpen(false);
      setBForm({ account_id: '', cost_centre_id: '', monthly: Array(12).fill('') });
      setMessage('Budget saved');
      await refresh();
    });

  const removeBudget = (i: Item) =>
    run(async () => {
      await api(`/accounting/budgets/${i.budget_id}`, { method: 'DELETE' });
      setMessage('Budget deleted');
      await refresh();
    });

  function fillEvenly() {
    const total = Number(bForm.monthly[0]) || 0;
    setBForm({ ...bForm, monthly: Array(12).fill(String(total)) });
  }

  const centreName = (id: string | null) => (id ? centres.find((c) => c.id === id)?.name || '—' : 'Whole company');

  return (
    <div className="work">
      <PageHeader
        title="Cost centres and budgets"
        subtitle="Tag manual journal lines with a cost centre (a kitchen, a branch, a project) to see what each one earns and spends. Set a monthly budget per account and compare it with what was actually posted. Tags are for reporting only; they never change your books."
        actions={
          <>
            <button type="button" onClick={() => setCentreOpen(true)} aria-label="Add a cost centre">Add a cost centre</button>
            <button type="button" className="list-btn-primary" onClick={() => setBudgetOpen(true)} aria-label="Set a budget">Set a budget</button>
          </>
        }
      />
      {error && <p className="erp-banner err" role="alert">{error}</p>}
      {message && <p className="erp-banner ok" role="status">{message}</p>}

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Cost centres</h3>
        <table className="table">
          <thead><tr><th>Code</th><th>Name</th><th>Type</th><th>Status</th><th></th></tr></thead>
          <tbody>
            {centres.length === 0 && <tr><td colSpan={5} className="muted">None yet.</td></tr>}
            {centres.map((c) => (
              <tr key={c.id}>
                <td>{c.code}</td>
                <td>{c.name}</td>
                <td>{c.kind === 'profit' ? 'Profit centre' : 'Cost centre'}</td>
                <td>{c.is_active ? 'Active' : 'Inactive'}</td>
                <td style={{ display: 'flex', gap: 6 }}>
                  <button type="button" disabled={busy} onClick={() => showResult(c)} aria-label={`Show result for ${c.name}`}>Result</button>
                  <button type="button" className={c.is_active ? 'btn-danger' : 'btn-ok'} disabled={busy} onClick={() => toggleCentre(c)} aria-label={`${c.is_active ? 'Deactivate' : 'Activate'} cost centre ${c.name}`}>
                    {c.is_active ? 'Deactivate' : 'Activate'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h3>Budget against actual, year to date</h3>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
          <input type="number" aria-label="Budget year" value={year} min={2000} max={2100} onChange={(e) => setYear(Number(e.target.value) || year)} style={{ width: 90 }} />
          <select aria-label="Budget cost centre filter" value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="">All budgets</option>
            {centres.map((c) => <option key={c.id} value={c.id}>{c.code} — {c.name}</option>)}
          </select>
        </div>
        {totals && (
          <p className="muted">
            Expenses: {formatMoney(totals.expense?.actual ?? 0)} of {formatMoney(totals.expense?.budget ?? 0)} budget ·
            Income: {formatMoney(totals.income?.actual ?? 0)} of {formatMoney(totals.income?.budget ?? 0)} target
          </p>
        )}
        <table className="table">
          <thead><tr><th>Account</th><th>For</th><th>Budget</th><th>Actual</th><th>Difference</th><th></th></tr></thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={6} className="muted">No budgets for {year} yet.</td></tr>}
            {items.map((i) => (
              <tr key={i.budget_id}>
                <td>{i.account_code} {i.account_name}</td>
                <td>{centreName(i.cost_centre_id)}</td>
                <td>{formatMoney(i.budget_ytd)}</td>
                <td>{formatMoney(i.actual_ytd)}</td>
                <td>
                  {i.variance >= 0 ? 'Better by ' : 'Worse by '}
                  {formatMoney(Math.abs(i.variance))}
                  {i.variance_pct != null ? ` (${Math.abs(i.variance_pct)}%)` : ''}
                </td>
                <td>
                  <button type="button" className="btn-danger" disabled={busy} onClick={() => removeBudget(i)} aria-label={`Delete budget for ${i.account_name}`}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {centreOpen && (
        <FormModal
          title="Add a cost centre"
          busy={busy}
          dirty={Boolean(cForm.code || cForm.name)}
          onClose={() => setCentreOpen(false)}
          footer={
            <button type="button" className="btn-ok" onClick={createCentre} disabled={busy || !cForm.code.trim() || !cForm.name.trim()} aria-label="Save cost centre">
              Save cost centre
            </button>
          }
        >
          <div style={{ display: 'grid', gap: 8 }}>
            <label>Code<input aria-label="Cost centre code" value={cForm.code} onChange={(e) => setCForm({ ...cForm, code: e.target.value })} placeholder="e.g. KITCHEN" /></label>
            <label>Name<input aria-label="Cost centre name" value={cForm.name} onChange={(e) => setCForm({ ...cForm, name: e.target.value })} /></label>
            <label>Type
              <select aria-label="Cost centre type" value={cForm.kind} onChange={(e) => setCForm({ ...cForm, kind: e.target.value })}>
                <option value="cost">Cost centre (spends money)</option>
                <option value="profit">Profit centre (earns money)</option>
              </select>
            </label>
          </div>
        </FormModal>
      )}

      {budgetOpen && (
        <FormModal
          title={`Set a budget for ${year}`}
          busy={busy}
          dirty={Boolean(bForm.account_id)}
          onClose={() => setBudgetOpen(false)}
          footer={
            <button type="button" className="btn-ok" onClick={saveBudget} disabled={busy || !bForm.account_id} aria-label="Save budget">
              Save budget
            </button>
          }
        >
          <div style={{ display: 'grid', gap: 8 }}>
            <label>Account
              <select aria-label="Budget account" value={bForm.account_id} onChange={(e) => setBForm({ ...bForm, account_id: e.target.value })}>
                <option value="">Choose an income or expense account…</option>
                {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
              </select>
            </label>
            <label>For
              <select aria-label="Budget for cost centre" value={bForm.cost_centre_id} onChange={(e) => setBForm({ ...bForm, cost_centre_id: e.target.value })}>
                <option value="">Whole company</option>
                {centres.filter((c) => c.is_active).map((c) => <option key={c.id} value={c.id}>{c.code} — {c.name}</option>)}
              </select>
            </label>
            <p className="muted">Enter each month. Type January and press &quot;Repeat January&quot; to fill the year.</p>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 6 }}>
              {MONTHS.map((mo, idx) => (
                <label key={mo}>{mo}
                  <input
                    aria-label={`Budget ${mo}`}
                    inputMode="decimal"
                    value={bForm.monthly[idx]}
                    onChange={(e) => setBForm({ ...bForm, monthly: bForm.monthly.map((v, j) => (j === idx ? e.target.value : v)) })}
                  />
                </label>
              ))}
            </div>
            <button type="button" onClick={fillEvenly} aria-label="Repeat January for every month">Repeat January</button>
          </div>
        </FormModal>
      )}

      {result && (
        <FormModal title={`${result.centre.name}: result`} onClose={() => setResult(null)}>
          <p>
            Income {formatMoney(result.data.income)} · Expenses {formatMoney(result.data.expense)} ·{' '}
            <strong>Result {formatMoney(result.data.result)}</strong>
          </p>
          {Number(result.data.purchases) !== 0 ? (
            <p className="muted">Stock bought for this centre: {formatMoney(result.data.purchases)} (it becomes an expense when sold or used).</p>
          ) : null}
          {(result.data.lines || []).length === 0 ? (
            <p className="muted">Nothing has been tagged to this centre in this period.</p>
          ) : (
            <table className="table">
              <thead><tr><th>Account</th><th>Amount</th></tr></thead>
              <tbody>
                {result.data.lines.map((l: any) => (
                  <tr key={l.account_id}>
                    <td>{l.code} {l.name}</td>
                    <td>{formatMoney(l.amount ?? l.balance ?? 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </FormModal>
      )}
    </div>
  );
}
