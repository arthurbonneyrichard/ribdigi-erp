'use client';

import { useCallback, useEffect, useState } from 'react';
import PageHeader from '../../../../components/PageHeader';
import { api } from '../../../../lib/api';

type Bin = { id: string; warehouse_id: string; code: string; name?: string | null; is_active: boolean };
type Opt = { id: string; name: string; code?: string };

export default function Page() {
  const [warehouses, setWarehouses] = useState<Opt[]>([]);
  const [products, setProducts] = useState<Opt[]>([]);
  const [warehouseId, setWarehouseId] = useState('');
  const [bins, setBins] = useState<Bin[]>([]);
  const [unlocated, setUnlocated] = useState<any[]>([]);
  const [open, setOpen] = useState<{ bin: Bin; items: any[] } | null>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [newCode, setNewCode] = useState('');
  const [newName, setNewName] = useState('');
  const [put, setPut] = useState({ bin_id: '', product_id: '', quantity: '' });
  const [move, setMove] = useState({ to_bin_id: '', product_id: '', quantity: '' });

  useEffect(() => {
    Promise.all([api('/warehouses'), api('/products')])
      .then(([w, p]) => {
        setWarehouses((w.data || []).filter((x: any) => x.is_active !== false));
        setProducts(p.data || []);
        if (!warehouseId && (w.data || []).length) setWarehouseId(w.data[0].id);
      })
      .catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const refresh = useCallback(async () => {
    if (!warehouseId) return;
    const [b, u] = await Promise.all([api(`/inventory/bins?warehouse_id=${warehouseId}`), api(`/inventory/bins/unlocated?warehouse_id=${warehouseId}`)]);
    setBins(b.data || []);
    setUnlocated(u.data?.items || []);
  }, [warehouseId]);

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

  const loadBin = async (bin: Bin) => {
    const r = await api(`/inventory/bins/${bin.id}/stock`);
    setOpen({ bin, items: r.data?.items || [] });
    setMove({ to_bin_id: '', product_id: '', quantity: '' });
  };

  const addBin = () =>
    run(async () => {
      await api('/inventory/bins', { method: 'POST', body: JSON.stringify({ warehouse_id: warehouseId, code: newCode.trim(), ...(newName.trim() ? { name: newName.trim() } : {}) }) });
      setNewCode('');
      setNewName('');
      setMessage('Bin added');
    });

  const putAway = () =>
    run(async () => {
      await api('/inventory/bins/put-away', { method: 'POST', body: JSON.stringify({ bin_id: put.bin_id, product_id: put.product_id, quantity: Number(put.quantity) }) });
      setMessage('Put away');
      setPut({ ...put, quantity: '' });
    });

  const moveStock = () =>
    run(async () => {
      if (!open) return;
      await api('/inventory/bins/move', { method: 'POST', body: JSON.stringify({ from_bin_id: open.bin.id, to_bin_id: move.to_bin_id, product_id: move.product_id, quantity: Number(move.quantity) }) });
      setMessage('Moved');
      await loadBin(open.bin);
    });

  const toggle = (b: Bin) =>
    run(async () => {
      await api(`/inventory/bins/${b.id}`, { method: 'PATCH', body: JSON.stringify({ is_active: !b.is_active }) });
      setMessage(b.is_active ? `Bin ${b.code} switched off` : `Bin ${b.code} switched on`);
    });

  return (
    <div className="work">
      <PageHeader
        title="Warehouse bins"
        subtitle="Say where stock sits on the shelves. Bins only record the location; the warehouse stock figure is still the truth. Put stock away, move it between bins, and see what is not yet in any bin."
      />
      {error && <p className="erp-banner err" role="alert">{error}</p>}
      {message && <p className="erp-banner ok" role="status">{message}</p>}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
        <select aria-label="Bins warehouse" value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)}>
          {warehouses.map((w) => <option key={w.id} value={w.id}>{w.code ? `${w.code} — ` : ''}{w.name}</option>)}
        </select>
        <input aria-label="New bin code" placeholder="Bin code, e.g. A-01" value={newCode} onChange={(e) => setNewCode(e.target.value)} />
        <input aria-label="New bin name" placeholder="Name (optional)" value={newName} onChange={(e) => setNewName(e.target.value)} />
        <button type="button" className="btn-ok" disabled={busy || !newCode.trim() || !warehouseId} onClick={addBin} aria-label="Add bin">Add bin</button>
      </div>

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Put stock away</h3>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <select aria-label="Put away bin" value={put.bin_id} onChange={(e) => setPut({ ...put, bin_id: e.target.value })}>
            <option value="">Bin…</option>
            {bins.filter((b) => b.is_active).map((b) => <option key={b.id} value={b.id}>{b.code}</option>)}
          </select>
          <select aria-label="Put away product" value={put.product_id} onChange={(e) => setPut({ ...put, product_id: e.target.value })}>
            <option value="">Product…</option>
            {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <input aria-label="Put away quantity" inputMode="decimal" placeholder="Quantity" value={put.quantity} onChange={(e) => setPut({ ...put, quantity: e.target.value })} />
          <button type="button" className="btn-ok" disabled={busy || !put.bin_id || !put.product_id || !(Number(put.quantity) > 0)} onClick={putAway} aria-label="Put stock away">Put away</button>
        </div>
      </div>

      <table className="table">
        <thead><tr><th>Bin</th><th>Name</th><th>Status</th><th></th></tr></thead>
        <tbody>
          {bins.length === 0 && <tr><td colSpan={4} className="muted">No bins in this warehouse yet.</td></tr>}
          {bins.map((b) => (
            <tr key={b.id}>
              <td>{b.code}</td><td>{b.name || '—'}</td><td>{b.is_active ? 'Active' : 'Off'}</td>
              <td style={{ display: 'flex', gap: 6 }}>
                <button type="button" onClick={() => loadBin(b).catch((e) => setError(e.message))} aria-label={`Show stock in bin ${b.code}`}>Contents</button>
                <button type="button" className={b.is_active ? 'btn-danger' : 'btn-ok'} disabled={busy} onClick={() => toggle(b)} aria-label={`${b.is_active ? 'Switch off' : 'Switch on'} bin ${b.code}`}>
                  {b.is_active ? 'Switch off' : 'Switch on'}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {open && (
        <div className="card" style={{ marginTop: 16 }}>
          <h3>Bin {open.bin.code}</h3>
          {open.items.length === 0 ? <p className="muted">Empty.</p> : (
            <table className="table">
              <thead><tr><th>Product</th><th>Quantity</th></tr></thead>
              <tbody>{open.items.map((i) => <tr key={i.product_id}><td>{i.product_name}</td><td>{i.quantity}</td></tr>)}</tbody>
            </table>
          )}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
            <select aria-label="Move product" value={move.product_id} onChange={(e) => setMove({ ...move, product_id: e.target.value })}>
              <option value="">Product…</option>
              {open.items.map((i) => <option key={i.product_id} value={i.product_id}>{i.product_name}</option>)}
            </select>
            <select aria-label="Move to bin" value={move.to_bin_id} onChange={(e) => setMove({ ...move, to_bin_id: e.target.value })}>
              <option value="">To bin…</option>
              {bins.filter((b) => b.is_active && b.id !== open.bin.id).map((b) => <option key={b.id} value={b.id}>{b.code}</option>)}
            </select>
            <input aria-label="Move quantity" inputMode="decimal" placeholder="Quantity" value={move.quantity} onChange={(e) => setMove({ ...move, quantity: e.target.value })} />
            <button type="button" disabled={busy || !move.product_id || !move.to_bin_id || !(Number(move.quantity) > 0)} onClick={moveStock} aria-label="Move stock to another bin">Move</button>
          </div>
        </div>
      )}

      <div className="card" style={{ marginTop: 16 }}>
        <h3>Not in a bin yet</h3>
        {unlocated.length === 0 ? <p className="muted">Everything on hand is in a bin.</p> : (
          <table className="table">
            <thead><tr><th>Product</th><th>On hand</th><th>In bins</th><th>Difference</th></tr></thead>
            <tbody>
              {unlocated.map((u) => (
                <tr key={u.product_id}>
                  <td>{u.product_name || u.product_id}</td><td>{u.on_hand}</td><td>{u.located}</td>
                  <td>{u.difference > 0 ? `${u.difference} to put away` : `${Math.abs(u.difference)} more in bins than on hand`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
