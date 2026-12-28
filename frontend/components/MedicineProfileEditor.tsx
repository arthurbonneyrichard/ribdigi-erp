'use client';

import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';

type Profile = {
  generic_name?: string | null;
  brand_name?: string | null;
  active_ingredient?: string | null;
  dosage_form?: string | null;
  strength?: string | null;
  manufacturer?: string | null;
  storage_requirements?: string | null;
  control_class?: 'none' | 'controlled';
};
type Substitute = { id?: string; product_id?: string; name?: string; stock_qty?: number; strength?: string | null };

const FIELDS: [keyof Profile, string][] = [
  ['generic_name', 'Generic name'],
  ['brand_name', 'Brand name'],
  ['active_ingredient', 'Active ingredient'],
  ['dosage_form', 'Dosage form'],
  ['strength', 'Strength'],
  ['manufacturer', 'Manufacturer'],
  ['storage_requirements', 'Storage requirements'],
];

/** Medicine details for one product: generic name, strength, controlled flag, and substitutes. */
export default function MedicineProfileEditor({ productId, canWrite = true }: { productId: string; canWrite?: boolean }) {
  const [form, setForm] = useState<Profile>({ control_class: 'none' });
  const [subs, setSubs] = useState<Substitute[] | null>(null);
  const [note, setNote] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError('');
    setMessage('');
    setSubs(null);
    try {
      const res = await api(`/pharmacy/medicines/${productId}`);
      setForm({ ...(res.data as Profile), control_class: res.data?.control_class || 'none' });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not load medicine details');
    }
  }, [productId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    if (busy || !canWrite) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const body: Record<string, string | null> = { control_class: form.control_class || 'none' };
      for (const [key] of FIELDS) body[key] = String(form[key] ?? '').trim() || null;
      await api(`/pharmacy/medicines/${productId}`, { method: 'PUT', body: JSON.stringify(body) });
      setMessage('Medicine details saved');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not save medicine details');
    } finally {
      setBusy(false);
    }
  }

  async function findSubstitutes() {
    setError('');
    setNote('');
    try {
      const res = await api(`/pharmacy/medicines/${productId}/substitutes`);
      setSubs(Array.isArray(res.data?.items) ? res.data.items : []);
      setNote(res.data?.note || '');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not look up substitutes');
    }
  }

  return (
    <div className="field span-2" aria-label="Medicine details">
      <span className="muted">Medicine details</span>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 8 }}>
        {FIELDS.map(([key, label]) => (
          <label className="muted" key={key}>
            {label}
            <input
              value={String(form[key] ?? '')}
              maxLength={200}
              disabled={!canWrite}
              aria-label={`Medicine ${label.toLowerCase()}`}
              onChange={(e) => setForm({ ...form, [key]: e.target.value })}
            />
          </label>
        ))}
      </div>
      <label className="muted" style={{ display: 'block', marginTop: 8 }}>
        <input
          type="checkbox"
          checked={form.control_class === 'controlled'}
          disabled={!canWrite}
          aria-label="Medicine is a controlled substance"
          onChange={(e) => setForm({ ...form, control_class: e.target.checked ? 'controlled' : 'none' })}
        />{' '}
        Controlled medicine (every dispense goes in the register; no refills)
      </label>
      <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
        {canWrite ? (
          <button type="button" className="btn-ok" onClick={save} disabled={busy} aria-label="Save medicine details">
            Save medicine details
          </button>
        ) : null}
        <button type="button" onClick={findSubstitutes} aria-label="Find substitute medicines">
          Find substitutes
        </button>
      </div>
      {error ? <p style={{ color: 'var(--danger)' }}>{error}</p> : null}
      {message ? <p className="muted">{message}</p> : null}
      {note ? <p className="muted">{note}</p> : null}
      {subs ? (
        subs.length === 0 ? (
          <p className="muted">No substitutes in stock with the same active ingredient.</p>
        ) : (
          <ul>
            {subs.map((s, i) => (
              <li key={s.product_id || s.id || i}>
                {s.name}
                {s.strength ? ` · ${s.strength}` : ''}
                {s.stock_qty != null ? ` · stock ${s.stock_qty}` : ''}
              </li>
            ))}
          </ul>
        )
      ) : null}
      <p className="muted">A pharmacist should confirm any substitution.</p>
    </div>
  );
}
