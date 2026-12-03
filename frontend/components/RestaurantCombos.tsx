'use client';

/**
 * Set meals: several dishes sold together at one price. On a bill they appear as their own dishes,
 * so the kitchen, the bar and stock work as usual.
 */

import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatMoney } from '../lib/format';

type Item = { product_id: string; quantity: number };
type Combo = { id?: string; name: string; price: string; active: boolean; items: Item[] };
type Dish = { id: string; name: string; price: number };

function fromServer(rows: any[]): Combo[] {
  return (rows || []).map((r) => ({
    id: r.id,
    name: r.name,
    price: String(r.price),
    active: r.active !== false,
    items: (r.items || []).map((i: any) => ({ product_id: i.product_id, quantity: Number(i.quantity) })),
  }));
}

export default function RestaurantCombos({ dishes }: { dishes: Dish[] }) {
  const [combos, setCombos] = useState<Combo[]>([]);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    api('/restaurant/combos')
      .then((res) => {
        setCombos(fromServer(res?.data?.combos));
        setLoaded(true);
      })
      .catch((err) => setError(err?.message || 'Could not load set meals'));
  }, []);

  function change(i: number, patch: Partial<Combo>) {
    setCombos(combos.map((c, j) => (j === i ? { ...c, ...patch } : c)));
    setSaved('');
  }

  function separate(c: Combo) {
    return c.items.reduce((sum, it) => sum + (dishes.find((d) => d.id === it.product_id)?.price || 0) * it.quantity, 0);
  }

  async function save() {
    setBusy(true);
    setError('');
    setSaved('');
    try {
      const res = await api('/restaurant/combos', {
        method: 'PUT',
        body: JSON.stringify({
          combos: combos.map((c) => ({
            id: c.id || null,
            name: c.name.trim(),
            price: Number(c.price) || 0,
            active: c.active,
            items: c.items.filter((i) => i.product_id),
          })),
        }),
      });
      setCombos(fromServer(res?.data?.combos));
      setSaved('Set meals saved. They are on the till.');
    } catch (err: any) {
      setError(err?.message || 'Could not save set meals');
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="rd-panel rd-domain">
      <summary>
        <strong>Set meals</strong>
        <span>{combos.length ? `${combos.length} set` : 'None'}</span>
      </summary>
      <div className="rest-order-form" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <p className="rd-hint-line">
          Sell several dishes together at one price. On the bill and the kitchen tickets they show as their own dishes, so stock
          goes down as usual. Happy hours do not change a set price. Sets are not available on a till that is offline.
        </p>
        {combos.map((c, i) => (
          <fieldset key={c.id || i} style={{ border: '1px solid var(--line, #D4E5C4)', borderRadius: 12, padding: 12 }}>
            <legend>{c.name || `Set meal ${i + 1}`}</legend>
            <label>
              <span>Name</span>
              <input aria-label={`Set meal ${i + 1} name`} maxLength={60} value={c.name} onChange={(e) => change(i, { name: e.target.value })} />
            </label>
            <label>
              <span>Set price</span>
              <input aria-label={`Set meal ${i + 1} price`} inputMode="decimal" value={c.price} onChange={(e) => change(i, { price: e.target.value.replace(/[^0-9.]/g, '') })} />
            </label>
            {c.items.map((it, k) => (
              <div key={k} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'end', gridColumn: '1 / -1' }}>
                <label style={{ flex: '1 1 200px' }}>
                  <span>Dish</span>
                  <select
                    aria-label={`Set meal ${i + 1} dish ${k + 1}`}
                    value={it.product_id}
                    onChange={(e) => change(i, { items: c.items.map((x, n) => (n === k ? { ...x, product_id: e.target.value } : x)) })}
                  >
                    <option value="">Choose a dish</option>
                    {dishes.map((d) => (
                      <option key={d.id} value={d.id}>{d.name} ({formatMoney(d.price)})</option>
                    ))}
                  </select>
                </label>
                <label style={{ flex: '0 0 90px' }}>
                  <span>How many</span>
                  <input
                    aria-label={`Set meal ${i + 1} dish ${k + 1} quantity`}
                    inputMode="numeric"
                    value={it.quantity || ''}
                    onChange={(e) => change(i, { items: c.items.map((x, n) => (n === k ? { ...x, quantity: Math.min(20, Number(e.target.value.replace(/\D/g, '')) || 0) } : x)) })}
                  />
                </label>
                <button type="button" aria-label={`Remove dish ${k + 1} from set meal ${i + 1}`} onClick={() => change(i, { items: c.items.filter((_, n) => n !== k) })}>
                  Remove dish
                </button>
              </div>
            ))}
            <p className="rd-hint-line" style={{ gridColumn: '1 / -1' }}>
              Bought separately: {formatMoney(separate(c))}
              {Number(c.price) > 0 && separate(c) > Number(c.price) ? `, so the guest saves ${formatMoney(separate(c) - Number(c.price))}` : ''}
            </p>
            <button type="button" aria-label={`Add a dish to set meal ${i + 1}`} onClick={() => change(i, { items: [...c.items, { product_id: '', quantity: 1 }] })}>
              Add a dish
            </button>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <input type="checkbox" checked={c.active} onChange={(e) => change(i, { active: e.target.checked })} />
              On the menu
            </label>
            <button type="button" aria-label={`Remove set meal ${i + 1}`} onClick={() => setCombos(combos.filter((_, j) => j !== i))}>
              Remove set
            </button>
          </fieldset>
        ))}
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            disabled={!loaded}
            onClick={() => setCombos([...combos, { name: '', price: '', active: true, items: [{ product_id: '', quantity: 1 }, { product_id: '', quantity: 1 }] }])}
          >
            Add a set meal
          </button>
          <button type="button" disabled={busy || !loaded} aria-label="Save set meals" onClick={() => void save()}>
            {busy ? 'Saving…' : 'Save set meals'}
          </button>
        </div>
        {error ? <p role="alert">{error}</p> : null}
        {saved ? <p role="status">{saved}</p> : null}
      </div>
    </details>
  );
}
