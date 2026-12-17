'use client';

/**
 * Market list: for when someone goes to the market and buys the items themselves.
 * A list is a saved *draft* purchase order whose note starts with "Market list" (no stock or money moves),
 * printed as a shopping sheet. "I bought these" writes in the real prices, then issues, receives and pays it.
 */

import { useMemo, useState } from 'react';
import FormModal from '../../../components/FormModal';
import { api } from '../../../lib/api';
import { openDocumentPrint } from '../../../lib/documentPrint';
import { printMarketListSlip } from '../../../lib/marketListSlip';
import { CANNOT_PAY_NOTICE, CHECK_FAILED_NOTICE, useCanPaySuppliers } from '../../../lib/useCanPaySuppliers';

type Party = { id: string; name: string; status?: string | null };
type Prod = { id: string; name: string; sku?: string; cost_price?: number; tracks_batches?: boolean; is_active?: boolean };
type OrderItem = { id: string; product_id: string; product_name?: string; quantity: number; unit_price: number };
type Order = {
  id: string;
  po_number: string;
  supplier_id: string;
  status: string;
  total_amount: number;
  notes?: string | null;
  due_date?: string | null;
  items: OrderItem[];
};
type Line = { key: number; productId: string; qty: string; price: string; batch: string };

export function isMarketList(po: { notes?: string | null; status: string }) {
  return String(po.notes || '').trim().toLowerCase().startsWith('market list') && (po.status === 'draft' || po.status === 'sent');
}

let lineKey = 0;
const blank = (): Line => ({ key: ++lineKey, productId: '', qty: '', price: '', batch: '' });
const digits = (v: string) => v.replace(/[^0-9.]/g, '');
const msg = (err: unknown) => (err instanceof Error ? err.message : String(err || 'Something went wrong'));

export default function MarketListPanel({
  suppliers,
  products,
  orders,
  onChanged,
  onMessage,
  onError,
}: {
  suppliers: Party[];
  products: Prod[];
  orders: Order[];
  onChanged: () => Promise<void>;
  onMessage: (text: string) => void;
  onError: (text: string) => void;
}) {
  const [writing, setWriting] = useState(false);
  const [buying, setBuying] = useState<Order | null>(null);
  const lists = useMemo(() => orders.filter(isMarketList), [orders]);
  const sellerName = (id: string) => suppliers.find((s) => s.id === id)?.name || 'Market';

  async function print(po: Order) {
    onError('');
    try {
      await openDocumentPrint(`/purchasing/orders/${po.id}/market-list`);
      onMessage(`Market list ${po.po_number} sent to the printer`);
    } catch (err) {
      onError(msg(err));
    }
  }

  async function printSlip(po: Order) {
    onError('');
    try {
      await printMarketListSlip(po.id);
      onMessage(`Market list ${po.po_number} sent to the print window`);
    } catch (err) {
      onError(msg(err));
    }
  }

  return (
    <>
      <div className="purchase-ui-actions">
        <button type="button" onClick={() => setWriting(true)} aria-label="Write a market shopping list">
          Market list
        </button>
      </div>
      {lists.length ? (
        <div className="card" aria-label="Market lists to shop">
          <strong>Market lists to shop ({lists.length})</strong>
          <p className="muted">Lists written for someone to buy at the market. Print one to take with you, then record what was bought.</p>
          {lists.map((po) => (
            <div key={po.id} className="purchase-ui-actions" style={{ alignItems: 'center' }}>
              <span>
                <strong>{po.po_number}</strong> · {sellerName(po.supplier_id)} · {po.items.length} {po.items.length === 1 ? 'item' : 'items'}
                {po.due_date ? ` · market day ${String(po.due_date).slice(0, 10)}` : ''}
              </span>
              <button type="button" aria-label={`Print market list ${po.po_number}`} onClick={() => void print(po)}>
                Print list
              </button>
              <button type="button" aria-label={`Print market list ${po.po_number} on receipt printer`} onClick={() => void printSlip(po)}>
                Print 80 mm
              </button>
              <button type="button" className="btn-primary" aria-label={`Record market list ${po.po_number} as bought`} onClick={() => setBuying(po)}>
                I bought these
              </button>
            </div>
          ))}
        </div>
      ) : null}
      {writing ? (
        <WriteList
          suppliers={suppliers}
          products={products}
          onClose={() => setWriting(false)}
          onSaved={async (text) => {
            setWriting(false);
            onMessage(text);
            await onChanged();
          }}
          onError={onError}
        />
      ) : null}
      {buying ? (
        <BoughtList
          po={buying}
          seller={sellerName(buying.supplier_id)}
          products={products}
          onClose={() => setBuying(null)}
          onDone={async (text) => {
            setBuying(null);
            onMessage(text);
            await onChanged();
          }}
        />
      ) : null}
    </>
  );
}

function WriteList({
  suppliers,
  products,
  onClose,
  onSaved,
  onError,
}: {
  suppliers: Party[];
  products: Prod[];
  onClose: () => void;
  onSaved: (text: string) => Promise<void>;
  onError: (text: string) => void;
}) {
  const [where, setWhere] = useState('Market');
  const [day, setDay] = useState('');
  const [note, setNote] = useState('');
  const [lines, setLines] = useState<Line[]>([blank()]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const active = products.filter((p) => p.is_active !== false);
  const estimate = lines.reduce((s, l) => s + Number(l.qty || 0) * Number(l.price || 0), 0);

  function setLine(key: number, patch: Partial<Line>) {
    setLines((rows) =>
      rows.map((r) => {
        if (r.key !== key) return r;
        const next = { ...r, ...patch };
        if (patch.productId && !r.price) {
          const cost = products.find((p) => p.id === patch.productId)?.cost_price;
          if (cost) next.price = String(cost);
        }
        return next;
      }),
    );
  }

  async function save(print: boolean) {
    const ready = lines.filter((l) => l.productId && Number(l.qty) > 0);
    if (!where.trim()) return setError('Say where you will buy it.');
    if (!ready.length) return setError('Add at least one product with a quantity.');
    setBusy(true);
    setError('');
    try {
      let seller = suppliers.find((s) => s.name.trim().toLowerCase() === where.trim().toLowerCase());
      if (!seller) seller = (await api('/suppliers', { method: 'POST', body: JSON.stringify({ name: where.trim() }) }))?.data;
      if (!seller) throw new Error('The seller could not be saved.');
      let po = (
        await api('/purchasing/orders', {
          method: 'POST',
          body: JSON.stringify({
            supplier_id: seller.id,
            notes: note.trim() ? `Market list: ${note.trim()}` : 'Market list',
            items: ready.map((l) => ({ product_id: l.productId, quantity: Number(l.qty), unit_price: Number(l.price || 0), tax_rate: 0 })),
          }),
        })
      )?.data;
      if (day) {
        // Creating an order has no date field; the market day is the order's "needed by" date.
        po = (await api(`/purchasing/orders/${po.id}/amend`, { method: 'POST', body: JSON.stringify({ reason: 'Market day', due_date: day }) }))?.data || po;
      }
      let text = `Market list ${po.po_number} saved`;
      if (print) {
        try {
          await openDocumentPrint(`/purchasing/orders/${po.id}/market-list`);
          text += ' and sent to the printer';
        } catch (err) {
          text += `. It could not be printed (${msg(err)}). Use Print list`;
        }
      }
      await onSaved(text);
    } catch (err) {
      const status = (err as { status?: number }).status;
      const unsure = status === undefined || status >= 500;
      setError(`${unsure ? 'Could not confirm that the list was saved' : 'The list was not saved'}: ${msg(err)}`);
      onError('');
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormModal
      title="Market list"
      busy={busy}
      dirty={lines.some((l) => l.productId) || Boolean(note.trim())}
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={() => setLines((rows) => [...rows, blank()])} aria-label="Add market list product">
            Add product
          </button>
          <button type="button" onClick={() => void save(false)} disabled={busy} aria-label="Save market list">
            Save list
          </button>
          <button type="button" className="btn-primary" onClick={() => void save(true)} disabled={busy} aria-label="Save and print market list">
            {busy ? 'Saving…' : 'Save & print'}
          </button>
        </>
      }
    >
      <p className="muted">What you are going to buy at the market. Save it and print it to take with you. Nothing goes into stock until you record the buying.</p>
      <div className="erp-form-grid">
        <input aria-label="Market list buying from" list="market-list-sellers" value={where} onChange={(e) => setWhere(e.target.value)} placeholder="Buying from" />
        <datalist id="market-list-sellers">
          {suppliers.filter((s) => s.status !== 'inactive').map((s) => (
            <option key={s.id} value={s.name} />
          ))}
        </datalist>
        <input aria-label="Market day" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
        <input aria-label="Market list note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for the shopper (optional)" />
      </div>
      <div className="cat-table-wrap erp-modal-lines" style={{ marginTop: 12 }}>
        <table className="table">
          <thead>
            <tr>
              <th className="col-text">Product</th>
              <th className="col-num">Qty</th>
              <th className="col-num">Guess cost (optional)</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={l.key}>
                <td>
                  <select aria-label={`Market list product ${i + 1}`} value={l.productId} onChange={(e) => setLine(l.key, { productId: e.target.value })}>
                    <option value="">Pick a product</option>
                    {active.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {p.sku ? ` (${p.sku})` : ''}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <input aria-label={`Market list quantity ${i + 1}`} inputMode="decimal" value={l.qty} onChange={(e) => setLine(l.key, { qty: digits(e.target.value) })} />
                </td>
                <td>
                  <input aria-label={`Market list guess cost ${i + 1}`} inputMode="decimal" value={l.price} onChange={(e) => setLine(l.key, { price: digits(e.target.value) })} />
                </td>
                <td>
                  <button
                    type="button"
                    aria-label={`Remove market list line ${i + 1}`}
                    onClick={() => setLines((rows) => (rows.length > 1 ? rows.filter((r) => r.key !== l.key) : [blank()]))}
                  >
                    ×
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {estimate > 0 ? <p className="muted">Estimated cost: {estimate.toFixed(2)}</p> : null}
      {error ? <p className="form-flash err" role="alert">{error}</p> : null}
    </FormModal>
  );
}

function BoughtList({
  po,
  seller,
  products,
  onClose,
  onDone,
}: {
  po: Order;
  seller: string;
  products: Prod[];
  onClose: () => void;
  onDone: (text: string) => Promise<void>;
}) {
  const [method, setMethod] = useState<'cash' | 'mobile_money'>('cash');
  const { canPay, failed } = useCanPaySuppliers();
  const [lines, setLines] = useState<Line[]>(() =>
    po.items.map((i) => ({
      key: ++lineKey,
      productId: i.product_id,
      qty: String(i.quantity),
      price: Number(i.unit_price) > 0 ? String(i.unit_price) : String(products.find((p) => p.id === i.product_id)?.cost_price ?? ''),
      batch: '',
    })),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const name = (id: string) => products.find((p) => p.id === id)?.name || po.items.find((i) => i.product_id === id)?.product_name || 'Item';
  const total = lines.reduce((s, l) => s + Number(l.qty || 0) * Number(l.price || 0), 0);

  async function save() {
    if (canPay === null) return;
    const ready = lines.filter((l) => l.productId && Number(l.qty) > 0);
    if (!ready.length) return setError('Keep at least one item that was bought.');
    if (ready.some((l) => !(Number(l.price) > 0))) return setError('Enter what each item cost.');
    const needsBatch = ready.find((l) => products.find((p) => p.id === l.productId)?.tracks_batches && !l.batch.trim());
    if (needsBatch) return setError(`Batch number needed for ${name(needsBatch.productId)}.`);
    setBusy(true);
    setError('');
    let step = 'saving the prices';
    try {
      const amended = (
        await api(`/purchasing/orders/${po.id}/amend`, {
          method: 'POST',
          body: JSON.stringify({
            reason: 'Prices paid at the market',
            items: ready.map((l) => ({ product_id: l.productId, quantity: Number(l.qty), unit_price: Number(l.price), tax_rate: 0 })),
          }),
        })
      )?.data;
      step = `receiving ${amended.po_number} into stock`;
      if (amended.status === 'draft') await api(`/purchasing/orders/${amended.id}/issue`, { method: 'POST' });
      const batchFor = (productId: string) => ready.find((l) => l.productId === productId)?.batch.trim() || undefined;
      await api('/purchasing/grn', {
        method: 'POST',
        body: JSON.stringify({
          purchase_order_id: String(amended.id).trim(),
          notes: 'Market list',
          items: (amended.items as OrderItem[]).map((i) => ({
            po_item_id: String(i.id).trim(),
            received_qty: Number(i.quantity),
            accepted_qty: Number(i.quantity),
            rejected_qty: 0,
            batch_number: batchFor(i.product_id),
          })),
        }),
      });
      if (!canPay) {
        await onDone(
          `Market list ${amended.po_number} is in stock. ${Number(amended.total_amount).toFixed(2)} is still owed to ${seller}: someone who records payments can pay it under Purchases, Balances.`,
        );
        return;
      }
      step = `recording the payment for ${amended.po_number}`;
      await api(`/suppliers/${amended.supplier_id}/payments`, {
        method: 'POST',
        body: JSON.stringify({
          supplier_id: amended.supplier_id,
          amount: Number(amended.total_amount),
          payment_method: method,
          purchase_order_id: amended.id,
          reference: 'Market list',
        }),
      });
      await onDone(`Market list ${amended.po_number} is in stock and paid (${Number(amended.total_amount).toFixed(2)})`);
    } catch (err) {
      setError(`Stopped while ${step}: ${msg(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormModal
      title={`Market list ${po.po_number}`}
      busy={busy}
      dirty
      onClose={onClose}
      footer={
        <button type="button" className="btn-primary" aria-label="Save what was bought" disabled={busy || canPay === null} onClick={() => void save()}>
          {busy ? 'Saving…' : canPay === false ? `Receive only, leave ${total.toFixed(2)} owing` : `Save ${total.toFixed(2)}`}
        </button>
      }
    >
      <p className="muted">
        Bought from {seller}. Write in what each item really cost. Remove anything you did not buy.{canPay ? ' It goes into stock and is booked as paid.' : ''}
      </p>
      {canPay === false ? <p className="form-flash err" role="status">{CANNOT_PAY_NOTICE}</p> : null}
      {failed ? <p className="form-flash err" role="alert">{CHECK_FAILED_NOTICE}</p> : null}
      {canPay ? (
        <div className="erp-form-grid">
          <select aria-label="Market list paid with" value={method} onChange={(e) => setMethod(e.target.value as 'cash' | 'mobile_money')}>
            <option value="cash">Paid in cash</option>
            <option value="mobile_money">Paid with MoMo</option>
          </select>
        </div>
      ) : null}
      <div className="cat-table-wrap erp-modal-lines" style={{ marginTop: 12 }}>
        <table className="table">
          <thead>
            <tr>
              <th className="col-text">Product</th>
              <th className="col-num">Qty bought</th>
              <th className="col-num">Cost each</th>
              <th className="col-text">Batch (if tracked)</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={l.key}>
                <td>{name(l.productId)}</td>
                <td>
                  <input aria-label={`Bought quantity ${i + 1}`} inputMode="decimal" value={l.qty} onChange={(e) => setLines((rows) => rows.map((r) => (r.key === l.key ? { ...r, qty: digits(e.target.value) } : r)))} />
                </td>
                <td>
                  <input aria-label={`Bought cost each ${i + 1}`} inputMode="decimal" value={l.price} onChange={(e) => setLines((rows) => rows.map((r) => (r.key === l.key ? { ...r, price: digits(e.target.value) } : r)))} />
                </td>
                <td>
                  {products.find((p) => p.id === l.productId)?.tracks_batches ? (
                    <input aria-label={`Bought batch ${i + 1}`} value={l.batch} onChange={(e) => setLines((rows) => rows.map((r) => (r.key === l.key ? { ...r, batch: e.target.value } : r)))} />
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td>
                  <button type="button" aria-label={`Not bought line ${i + 1}`} onClick={() => setLines((rows) => rows.filter((r) => r.key !== l.key))}>
                    ×
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {error ? <p className="form-flash err" role="alert">{error}</p> : null}
    </FormModal>
  );
}
