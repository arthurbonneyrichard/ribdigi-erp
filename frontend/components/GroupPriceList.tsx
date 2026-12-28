'use client';

import { useCallback, useEffect, useState } from 'react';
import FormModal from './FormModal';
import { api } from '../lib/api';
import { downloadCsv } from '../lib/tableExport';

type Row = {
  id: string;
  product_id: string;
  product_name: string;
  sku?: string | null;
  min_qty: number;
  unit_price: number;
  valid_from?: string | null;
  valid_to?: string | null;
  applies_to_retail?: boolean;
  current?: boolean;
};

/** Every quantity-break price set for one customer group. Prices are edited per product in Inventory. */
export default function GroupPriceList({ groupId, groupName, onClose }: { groupId: string; groupName: string; onClose: () => void }) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError('');
    try {
      const res = await api(`/customers/groups/${groupId}/price-list`);
      setRows(Array.isArray(res.data?.items) ? res.data.items : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not load the price list');
    }
  }, [groupId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function remove(r: Row) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api(`/products/${r.product_id}/price-tiers/${r.id}`, { method: 'DELETE' });
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not delete the price');
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormModal title={`Price list · ${groupName}`} onClose={onClose} busy={busy} closeLabel="Close">
      <p className="muted">
        Prices this group pays from the given quantity. Add or change them on the product in Inventory (choose this group on the price form).
      </p>
      {error ? <p style={{ color: 'var(--danger)' }}>{error}</p> : null}
      {rows === null ? null : rows.length === 0 ? (
        <p className="muted">No prices set for this group yet.</p>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <button
            type="button"
            aria-label="Export group price list CSV"
            onClick={() =>
              downloadCsv(`price-list-${groupName}`, rows, [
                { header: 'Product', value: (r) => r.product_name },
                { header: 'SKU', value: (r) => r.sku },
                { header: 'From qty', value: (r) => r.min_qty },
                { header: 'Price', value: (r) => r.unit_price },
                { header: 'Valid from', value: (r) => r.valid_from },
                { header: 'Valid to', value: (r) => r.valid_to },
                { header: 'Retail till', value: (r) => (r.applies_to_retail ? 'yes' : 'no') },
              ])
            }
          >
            Export CSV
          </button>
          <table className="table">
            <thead>
              <tr>
                <th>Product</th>
                <th>From qty</th>
                <th>Price</th>
                <th>When it applies</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.product_name}
                    {r.sku ? <span className="muted"> · {r.sku}</span> : null}
                  </td>
                  <td>{r.min_qty}</td>
                  <td>{r.unit_price}</td>
                  <td>
                    {r.valid_from || r.valid_to ? `${r.valid_from || 'any time'} to ${r.valid_to || 'no end'}` : 'Always'}
                    {r.current ? '' : ' · not in season'}
                    {r.applies_to_retail ? ' · retail till too' : ''}
                  </td>
                  <td>
                    <button type="button" className="btn-danger" disabled={busy} onClick={() => remove(r)} style={{ whiteSpace: 'nowrap' }} aria-label={`Delete group price for ${r.product_name} from ${r.min_qty}`}>
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </FormModal>
  );
}
