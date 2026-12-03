'use client';

import { useCallback, useEffect, useState } from 'react';
import { api } from '../../../lib/api';
import { formatMoney } from '../../../lib/format';
import { openPrintable } from '../../../lib/bakeryTill';

type Row = Record<string, any>;

const label = (s: string) => s.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
const money = (v: unknown) => formatMoney(Number(v || 0));

/**
 * Production orders: plan a bake, check the ingredients are there, start it, then record what
 * came out. Bakers see quantities and quality; costs only appear for people the server allows.
 */
export default function ProductionDesk({ recipes }: { recipes: Row[] }) {
  const [orders, setOrders] = useState<Row[]>([]);
  const [report, setReport] = useState<Row | null>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [plan, setPlan] = useState({ recipe_id: '', batches: '1', planned_date: '', notes: '' });
  const [suggestDay, setSuggestDay] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  });
  const [suggested, setSuggested] = useState<Row | null>(null);
  const [ovenDay, setOvenDay] = useState(() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  });
  const [board, setBoard] = useState<Row | null>(null);
  const [scheduling, setScheduling] = useState<Row | null>(null);
  const [slot, setSlot] = useState({ oven: '', time: '05:00', minutes: '45' });
  const [finishing, setFinishing] = useState<Row | null>(null);
  const [done, setDone] = useState({ actual_qty: '', labour_minutes: '', labour_rate_per_hour: '', qc_status: 'none', qc_notes: '' });
  const [cancelling, setCancelling] = useState<Row | null>(null);
  const [cancelReason, setCancelReason] = useState('');

  const refresh = useCallback(async () => {
    const r = await api('/bakery/production');
    setOrders(r.data || []);
    try {
      const rep = await api('/bakery/production/report');
      setReport(rep.data || null);
    } catch {
      setReport(null); // some roles may not read reports; the list still works
    }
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
      await refresh();
    } catch (e: any) {
      setError(e.message || 'Something went wrong');
    } finally {
      setBusy(false);
    }
  }

  const loadSuggestions = () =>
    run(async () => {
      const r = await api(`/bakery/production/suggestions?date=${encodeURIComponent(suggestDay)}`);
      setSuggested(r.data || null);
    });

  const planSuggested = (i: Row) =>
    run(async () => {
      await api('/bakery/production', {
        method: 'POST',
        body: JSON.stringify({ recipe_id: i.recipe_id, batches: i.suggested_batches, planned_date: suggestDay }),
      });
      setMessage(`Planned ${i.suggested_batches} batch(es) of ${i.recipe_name}`);
      const r = await api(`/bakery/production/suggestions?date=${encodeURIComponent(suggestDay)}`);
      setSuggested(r.data || null);
    });

  const loadBoard = () =>
    run(async () => {
      const r = await api(`/bakery/production/oven-schedule?date=${encodeURIComponent(ovenDay)}`);
      setBoard(r.data || null);
    });

  const saveSlot = () =>
    run(async () => {
      if (!scheduling) return;
      await api(`/bakery/production/${scheduling.id}/schedule`, {
        method: 'PATCH',
        body: JSON.stringify({
          oven: slot.oven.trim(),
          start_at: `${scheduling.planned_date}T${slot.time}`,
          minutes: Math.floor(Number(slot.minutes) || 0),
        }),
      });
      setMessage(`${scheduling.order_number} scheduled in ${slot.oven.trim()}`);
      setOvenDay(scheduling.planned_date);
      setScheduling(null);
      const r = await api(`/bakery/production/oven-schedule?date=${encodeURIComponent(scheduling.planned_date)}`);
      setBoard(r.data || null);
    });

  const planIt = () =>
    run(async () => {
      const body: Record<string, unknown> = { recipe_id: plan.recipe_id, batches: Number(plan.batches) || 1 };
      if (plan.planned_date) body.planned_date = plan.planned_date;
      if (plan.notes.trim()) body.notes = plan.notes.trim();
      await api('/bakery/production', { method: 'POST', body: JSON.stringify(body) });
      setPlan({ recipe_id: '', batches: '1', planned_date: '', notes: '' });
      setMessage('Bake planned');
    });

  const start = (o: Row) =>
    run(async () => {
      await api(`/bakery/production/${o.id}/start`, { method: 'POST' });
      setMessage(`${o.order_number} started`);
    });

  const complete = () =>
    run(async () => {
      if (!finishing) return;
      const body: Record<string, unknown> = { qc_status: done.qc_status };
      if (done.actual_qty.trim()) body.actual_qty = Number(done.actual_qty);
      if (done.labour_minutes.trim()) body.labour_minutes = Number(done.labour_minutes);
      if (done.labour_rate_per_hour.trim()) body.labour_rate_per_hour = Number(done.labour_rate_per_hour);
      if (done.qc_notes.trim()) body.qc_notes = done.qc_notes.trim();
      await api(`/bakery/production/${finishing.id}/complete`, { method: 'POST', body: JSON.stringify(body) });
      setMessage(`${finishing.order_number} finished and put on the shelf`);
      setFinishing(null);
      setDone({ actual_qty: '', labour_minutes: '', labour_rate_per_hour: '', qc_status: 'none', qc_notes: '' });
    });

  const cancel = () =>
    run(async () => {
      if (!cancelling) return;
      await api(`/bakery/production/${cancelling.id}/cancel`, { method: 'POST', body: JSON.stringify({ reason: cancelReason.trim() }) });
      setMessage(`${cancelling.order_number} cancelled`);
      setCancelling(null);
      setCancelReason('');
    });

  const showCosts = orders.some((o) => 'ingredient_cost' in o);

  return (
    <>
      {error ? <p className="erp-banner err" role="alert">{error}</p> : null}
      {message ? <p className="erp-banner ok" role="status">{message}</p> : null}

      <section className="bk-box bk-scroll" aria-label="Suggested bakes">
        <h2>What to bake</h2>
        <p className="muted">A rule of thumb from your sales: the average sold on the same weekday over the last 4 weeks, less what is already planned. It does not know about holidays or promotions.</p>
        <div className="bk-form">
          <label><span>For day</span><input type="date" value={suggestDay} onChange={(e) => setSuggestDay(e.target.value)} aria-label="Suggestion day" /></label>
        </div>
        <button type="button" className="bk-primary" disabled={busy || !suggestDay} onClick={loadSuggestions} aria-label="Show suggested bakes">Show suggestions</button>
        {suggested ? (
          suggested.items.length === 0 ? (
            <p className="muted">No active recipes yet.</p>
          ) : (
            <table className="bk-table">
              <thead><tr><th>Recipe</th><th>Average sold on a {suggested.weekday_basis}</th><th>Already planned</th><th>Per batch</th><th>Suggested</th><th /></tr></thead>
              <tbody>
                {suggested.items.map((i: Row) => (
                  <tr key={i.recipe_id}>
                    <td>{i.recipe_name}</td>
                    <td>{i.average_sold}</td>
                    <td>{i.already_planned}</td>
                    <td>{i.yield_per_batch}</td>
                    <td>{i.suggested_batches > 0 ? `${i.suggested_batches} batch(es) = ${i.suggested_qty}` : 'Enough planned'}</td>
                    <td>
                      {i.suggested_batches > 0 ? (
                        <button type="button" disabled={busy} onClick={() => planSuggested(i)} aria-label={`Plan suggested bake for ${i.recipe_name}`}>Plan it</button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        ) : null}
      </section>

      <section className="bk-box bk-scroll" aria-label="Oven schedule">
        <h2>Oven schedule</h2>
        <p className="bk-muted">Times are shop time. An oven cannot hold two bakes at once. Give a bake its oven with Schedule on the orders below.</p>
        <div className="bk-form">
          <label><span>Day</span><input type="date" value={ovenDay} onChange={(e) => setOvenDay(e.target.value)} aria-label="Oven schedule day" /></label>
        </div>
        <button type="button" className="bk-primary" disabled={busy || !ovenDay} onClick={loadBoard} aria-label="Show oven schedule">Show oven schedule</button>
        {board ? (
          board.ovens.length === 0 && board.unscheduled.length === 0 ? (
            <p className="bk-muted">No open bakes on this day.</p>
          ) : (
            <>
              {board.ovens.map((ov: Row) => (
                <div key={ov.oven}>
                  <h3>{ov.oven}</h3>
                  <table>
                    <thead><tr><th>From</th><th>To</th><th>Order</th><th>Item</th><th>Batches</th></tr></thead>
                    <tbody>
                      {ov.bakes.map((b: Row) => (
                        <tr key={b.id}>
                          <td>{String(b.oven_start_at).slice(11, 16)}</td>
                          <td>{b.oven_end_at ? String(b.oven_end_at).slice(11, 16) : '—'}</td>
                          <td>{b.order_number}</td>
                          <td>{b.product_name}</td>
                          <td>{b.planned_batches}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
              {board.unscheduled.length > 0 ? (
                <p className="bk-muted">No oven yet: {board.unscheduled.map((b: Row) => `${b.order_number} ${b.product_name}`).join(', ')}</p>
              ) : null}
            </>
          )
        ) : null}
      </section>

      {scheduling ? (
        <section className="bk-box" aria-label="Schedule a bake">
          <h2>Schedule {scheduling.order_number} · {scheduling.product_name} on {scheduling.planned_date}</h2>
          <div className="bk-form">
            <label><span>Oven</span><input value={slot.oven} maxLength={60} placeholder="Deck 1" onChange={(e) => setSlot({ ...slot, oven: e.target.value })} aria-label="Oven name" /></label>
            <label><span>Start time</span><input type="time" value={slot.time} onChange={(e) => setSlot({ ...slot, time: e.target.value })} aria-label="Oven start time" /></label>
            <label><span>Minutes in the oven</span><input type="number" min={1} max={1440} value={slot.minutes} onChange={(e) => setSlot({ ...slot, minutes: e.target.value })} aria-label="Oven minutes" /></label>
          </div>
          <div className="bk-row">
            <button type="button" className="bk-primary" disabled={busy || !slot.oven.trim() || !slot.time || !(Number(slot.minutes) >= 1)} onClick={saveSlot} aria-label="Save oven slot">Save oven slot</button>
            <button type="button" disabled={busy} onClick={() => setScheduling(null)} aria-label="Cancel scheduling">Cancel</button>
          </div>
        </section>
      ) : null}

      <section className="bk-box" aria-label="Plan a bake">
        <h2>Plan a bake</h2>
        <div className="bk-form">
          <label><span>Recipe</span>
            <select value={plan.recipe_id} onChange={(e) => setPlan({ ...plan, recipe_id: e.target.value })} aria-label="Production recipe">
              <option value="">Choose</option>
              {recipes.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </label>
          <label><span>Batches</span><input type="number" min={0.1} step="0.1" value={plan.batches} onChange={(e) => setPlan({ ...plan, batches: e.target.value })} aria-label="Production batches" /></label>
          <label><span>For day</span><input type="date" value={plan.planned_date} onChange={(e) => setPlan({ ...plan, planned_date: e.target.value })} aria-label="Production day" /></label>
          <label><span>Notes</span><input value={plan.notes} onChange={(e) => setPlan({ ...plan, notes: e.target.value })} aria-label="Production notes" /></label>
        </div>
        <button type="button" className="bk-primary" disabled={busy || !plan.recipe_id} onClick={planIt} aria-label="Plan production">Plan this bake</button>
      </section>

      <section className="bk-box bk-scroll" aria-label="Production orders">
        <h2>Production orders</h2>
        <table>
          <thead>
            <tr>
              <th>Order</th><th>Item</th><th>Day</th><th>Planned</th><th>Made</th><th>Status</th>
              {showCosts ? <th>Cost each</th> : null}<th>Ingredients</th><th></th>
            </tr>
          </thead>
          <tbody>
            {orders.map((o) => {
              const short = (o.needs || []).filter((n: Row) => Number(n.short) > 0);
              return (
                <tr key={o.id}>
                  <td>{o.order_number}</td>
                  <td>{o.product_name}</td>
                  <td>{o.planned_date}</td>
                  <td>{o.planned_qty}</td>
                  <td>{o.actual_qty ?? '—'}{o.yield_pct != null ? ` (${o.yield_pct}%)` : ''}</td>
                  <td>{label(o.status)}{o.qc_status === 'failed' ? ' · quality check failed' : ''}</td>
                  {showCosts ? <td>{o.full_unit_cost != null ? money(o.full_unit_cost) : '—'}</td> : null}
                  <td>
                    {['planned', 'in_progress'].includes(o.status)
                      ? short.length
                        ? <span className="bk-pill bad">Short: {short.map((n: Row) => `${n.name} (${n.short})`).join(', ')}</span>
                        : <span className="bk-pill ok">All in stock</span>
                      : '—'}
                  </td>
                  <td className="bk-row">
                    {o.status === 'planned' && (
                      <button type="button" className="bk-primary" disabled={busy || short.length > 0} onClick={() => start(o)} aria-label={`Start production ${o.order_number}`}>Start</button>
                    )}
                    {['planned', 'in_progress'].includes(o.status) && (
                      <>
                        {o.status === 'in_progress' && (
                          <button type="button" className="bk-primary" disabled={busy} onClick={() => { setFinishing(o); setDone({ ...done, actual_qty: String(o.planned_qty ?? '') }); }} aria-label={`Finish production ${o.order_number}`}>Finish</button>
                        )}
                        <button type="button" disabled={busy} onClick={() => { setScheduling(o); setSlot({ oven: o.oven || '', time: o.oven_start_at ? String(o.oven_start_at).slice(11, 16) : '05:00', minutes: String(o.oven_minutes || 45) }); }} aria-label={`Schedule oven for ${o.order_number}`}>{o.oven ? 'Reschedule' : 'Schedule'}</button>
                        <button type="button" disabled={busy} onClick={() => void openPrintable(`/bakery/production/${o.id}/sheet`)} aria-label={`Print batch sheet ${o.order_number}`}>Batch sheet</button>
                        <button type="button" disabled={busy} onClick={() => setCancelling(o)} aria-label={`Cancel production ${o.order_number}`}>Cancel</button>
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
            {orders.length === 0 ? <tr><td colSpan={showCosts ? 9 : 8} className="bk-muted">Nothing planned yet.</td></tr> : null}
          </tbody>
        </table>
      </section>

      {finishing ? (
        <section className="bk-box" aria-label="Finish production">
          <h2>Finish {finishing.order_number}</h2>
          <div className="bk-form">
            <label><span>How many came out</span><input type="number" min={0} value={done.actual_qty} onChange={(e) => setDone({ ...done, actual_qty: e.target.value })} aria-label="Production actual quantity" /></label>
            <label><span>Quality check</span>
              <select value={done.qc_status} onChange={(e) => setDone({ ...done, qc_status: e.target.value })} aria-label="Production quality check">
                <option value="none">Not checked</option>
                <option value="passed">Passed</option>
                <option value="failed">Failed</option>
              </select>
            </label>
            <label><span>Check notes</span><input value={done.qc_notes} onChange={(e) => setDone({ ...done, qc_notes: e.target.value })} aria-label="Production quality notes" /></label>
            <label><span>Minutes of work</span><input type="number" min={0} value={done.labour_minutes} onChange={(e) => setDone({ ...done, labour_minutes: e.target.value })} aria-label="Production labour minutes" /></label>
            {showCosts ? (
              <label><span>Pay per hour</span><input type="number" min={0} value={done.labour_rate_per_hour} onChange={(e) => setDone({ ...done, labour_rate_per_hour: e.target.value })} aria-label="Production labour rate per hour" /></label>
            ) : null}
          </div>
          <div className="bk-row">
            <button type="button" className="bk-primary" disabled={busy} onClick={complete} aria-label="Save finished production">Put on the shelf</button>
            <button type="button" disabled={busy} onClick={() => setFinishing(null)} aria-label="Close finish form">Back</button>
          </div>
        </section>
      ) : null}

      {cancelling ? (
        <section className="bk-box" aria-label="Cancel production">
          <h2>Cancel {cancelling.order_number}</h2>
          <div className="bk-form">
            <label><span>Why</span><input value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} aria-label="Production cancel reason" /></label>
          </div>
          <div className="bk-row">
            <button type="button" className="btn-danger" disabled={busy || cancelReason.trim().length < 2} onClick={cancel} aria-label="Confirm cancel production">Cancel this bake</button>
            <button type="button" disabled={busy} onClick={() => setCancelling(null)} aria-label="Keep production">Keep it</button>
          </div>
        </section>
      ) : null}

      {report && (report.items || []).length > 0 ? (
        <section className="bk-box bk-scroll" aria-label="Production report">
          <h2>Last 30 days</h2>
          <table>
            <thead><tr><th>Item</th><th>Bakes</th><th>Planned</th><th>Made</th><th>Failed checks</th>{showCosts ? <th>Ingredients</th> : null}{showCosts ? <th>Labour</th> : null}</tr></thead>
            <tbody>
              {report.items.map((i: Row) => (
                <tr key={i.product_id}>
                  <td>{i.product_name || i.product_id}</td><td>{i.orders}</td><td>{i.planned_qty}</td><td>{i.actual_qty}</td><td>{i.qc_failed}</td>
                  {showCosts ? <td>{money(i.ingredient_cost)}</td> : null}{showCosts ? <td>{money(i.labour_cost)}</td> : null}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
    </>
  );
}
