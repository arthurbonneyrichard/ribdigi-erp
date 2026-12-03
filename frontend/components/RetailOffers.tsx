'use client';

/** Shop offers set by a manager: "buy 2, get 1 free" and bundles. The till applies them by itself. */

import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatMoney } from '../lib/format';

type Item = { product_id: string; quantity: number };
type Offer = {
  id?: string;
  name: string;
  type: 'buy_get' | 'bundle';
  active: boolean;
  starts: string;
  ends: string;
  product_id: string;
  buy: string;
  free: string;
  price: string;
  items: Item[];
  running?: boolean;
};
type Product = { id: string; name: string; selling_price: number };

function fromServer(rows: any[]): Offer[] {
  return (rows || []).map((r) => ({
    id: r.id,
    name: r.name,
    type: r.type,
    active: r.active !== false,
    starts: r.starts || '',
    ends: r.ends || '',
    product_id: r.product_id || '',
    buy: String(r.buy || ''),
    free: String(r.free || ''),
    price: String(r.price || ''),
    items: r.items || [],
    running: Boolean(r.running),
  }));
}

const blank: Offer = { name: '', type: 'buy_get', active: true, starts: '', ends: '', product_id: '', buy: '2', free: '1', price: '', items: [{ product_id: '', quantity: 1 }, { product_id: '', quantity: 1 }] };

export default function RetailOffers() {
  const [offers, setOffers] = useState<Offer[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');

  useEffect(() => {
    Promise.all([api('/pos/offers'), api('/products?is_active=true')])
      .then(([offerRes, productRes]) => {
        setOffers(fromServer(offerRes?.data?.offers));
        setProducts(productRes?.data || []);
        setLoaded(true);
      })
      .catch((err) => setError(err?.message || 'Could not load offers'));
  }, []);

  function change(i: number, patch: Partial<Offer>) {
    setOffers(offers.map((o, j) => (j === i ? { ...o, ...patch } : o)));
    setSaved('');
  }

  async function save() {
    setBusy(true);
    setError('');
    setSaved('');
    try {
      const body = offers.map((o) => ({
        id: o.id || null,
        name: o.name.trim(),
        type: o.type,
        active: o.active,
        starts: o.starts || null,
        ends: o.ends || null,
        ...(o.type === 'buy_get'
          ? { product_id: o.product_id || null, buy: Number(o.buy) || null, free: Number(o.free) || null }
          : { price: Number(o.price) || null, items: o.items.filter((x) => x.product_id) }),
      }));
      const res = await api('/pos/offers', { method: 'PUT', body: JSON.stringify({ offers: body }) });
      setOffers(fromServer(res?.data?.offers));
      setSaved('Offers saved. The till applies them from now.');
    } catch (err: any) {
      setError(err?.message || 'Could not save offers');
    } finally {
      setBusy(false);
    }
  }

  const picker = (label: string, value: string, onChange: (v: string) => void) => (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose a product</option>
      {products.map((p) => (
        <option key={p.id} value={p.id}>{p.name} ({formatMoney(p.selling_price)})</option>
      ))}
    </select>
  );

  return (
    <details className="card retail-offers">
      <summary>
        <strong>Offers: buy and get free, bundles</strong>
        <span>{offers.length ? `${offers.filter((o) => o.running).length} running` : 'None'}</span>
      </summary>
      <p className="muted">
        The till takes the saving off by itself when the goods are in the cart. A line you discounted by hand keeps your discount
        instead. Offers apply to till sales made online, not to layaway, invoices or sales rung while offline.
      </p>
      {offers.map((o, i) => (
        <fieldset key={o.id || i}>
          <legend>
            {o.name || `Offer ${i + 1}`}
            {o.running ? ' · running' : ''}
          </legend>
          <label>
            <span>Name (shown to the customer)</span>
            <input aria-label={`Offer ${i + 1} name`} maxLength={60} value={o.name} onChange={(e) => change(i, { name: e.target.value })} />
          </label>
          <label>
            <span>Kind</span>
            <select aria-label={`Offer ${i + 1} kind`} value={o.type} onChange={(e) => change(i, { type: e.target.value as Offer['type'] })}>
              <option value="buy_get">Buy some, get some free</option>
              <option value="bundle">Bundle: these together for one price</option>
            </select>
          </label>
          {o.type === 'buy_get' ? (
            <>
              <label>
                <span>Product</span>
                {picker(`Offer ${i + 1} product`, o.product_id, (v) => change(i, { product_id: v }))}
              </label>
              <label>
                <span>Buy</span>
                <input aria-label={`Offer ${i + 1} buy`} inputMode="numeric" value={o.buy} onChange={(e) => change(i, { buy: e.target.value.replace(/\D/g, '') })} />
              </label>
              <label>
                <span>Get free</span>
                <input aria-label={`Offer ${i + 1} free`} inputMode="numeric" value={o.free} onChange={(e) => change(i, { free: e.target.value.replace(/\D/g, '') })} />
              </label>
            </>
          ) : (
            <>
              {o.items.map((it, k) => (
                <div key={k} className="retail-offer-row">
                  <label>
                    <span>Product</span>
                    {picker(`Offer ${i + 1} item ${k + 1}`, it.product_id, (v) => change(i, { items: o.items.map((x, n) => (n === k ? { ...x, product_id: v } : x)) }))}
                  </label>
                  <label>
                    <span>How many</span>
                    <input aria-label={`Offer ${i + 1} item ${k + 1} quantity`} inputMode="numeric" value={it.quantity || ''} onChange={(e) => change(i, { items: o.items.map((x, n) => (n === k ? { ...x, quantity: Math.min(100, Number(e.target.value.replace(/\D/g, '')) || 0) } : x)) })} />
                  </label>
                  <button type="button" aria-label={`Remove item ${k + 1} from offer ${i + 1}`} onClick={() => change(i, { items: o.items.filter((_, n) => n !== k) })}>
                    Remove
                  </button>
                </div>
              ))}
              <button type="button" aria-label={`Add an item to offer ${i + 1}`} onClick={() => change(i, { items: [...o.items, { product_id: '', quantity: 1 }] })}>
                Add an item
              </button>
              <label>
                <span>Bundle price</span>
                <input aria-label={`Offer ${i + 1} bundle price`} inputMode="decimal" value={o.price} onChange={(e) => change(i, { price: e.target.value.replace(/[^0-9.]/g, '') })} />
              </label>
            </>
          )}
          <label>
            <span>Starts (optional)</span>
            <input type="date" aria-label={`Offer ${i + 1} start date`} value={o.starts} onChange={(e) => change(i, { starts: e.target.value })} />
          </label>
          <label>
            <span>Ends (optional)</span>
            <input type="date" aria-label={`Offer ${i + 1} end date`} value={o.ends} onChange={(e) => change(i, { ends: e.target.value })} />
          </label>
          <label className="retail-offer-on">
            <input type="checkbox" checked={o.active} onChange={(e) => change(i, { active: e.target.checked })} />
            On
          </label>
          <button type="button" aria-label={`Remove offer ${i + 1}`} onClick={() => setOffers(offers.filter((_, j) => j !== i))}>
            Remove offer
          </button>
        </fieldset>
      ))}
      <div className="retail-offer-actions">
        <button type="button" disabled={!loaded} onClick={() => setOffers([...offers, { ...blank }])}>
          Add an offer
        </button>
        <button type="button" className="btn-primary" disabled={!loaded || busy} aria-label="Save offers" onClick={() => void save()}>
          {busy ? 'Saving…' : 'Save offers'}
        </button>
      </div>
      {error ? <p role="alert">{error}</p> : null}
      {saved ? <p role="status">{saved}</p> : null}
    </details>
  );
}
