'use client';

/** How the shop's weighing scale writes its barcodes, so the till can read the weight from a label. */

import { useEffect, useState } from 'react';
import { api } from '../lib/api';

type Config = { enabled: boolean; prefixes: string[]; item_digits: number; decimals: number };

const PREFIXES = Array.from({ length: 10 }, (_, i) => String(20 + i));

export default function RetailScaleSettings() {
  const [config, setConfig] = useState<Config | null>(null);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api('/pos/scale')
      .then((res) => setConfig(res.data))
      .catch((err) => setError(err?.message || 'Could not load the scale settings'));
  }, []);

  function change(patch: Partial<Config>) {
    setConfig((c) => (c ? { ...c, ...patch } : c));
    setSaved('');
  }

  async function save() {
    if (!config) return;
    setBusy(true);
    setError('');
    try {
      const res = await api('/pos/scale', { method: 'PUT', body: JSON.stringify(config) });
      setConfig(res.data);
      setSaved('Saved. Scan a label at the till to try it.');
    } catch (err: any) {
      setError(err?.message || 'Could not save the scale settings');
    } finally {
      setBusy(false);
    }
  }

  const digits = config?.item_digits || 5;
  return (
    <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <h3 style={{ margin: 0 }}>Weighing scale labels</h3>
      <p className="muted" style={{ margin: 0 }}>
        For a scale that prints barcodes with the weight in them. Give each weighed product, priced per kilogram, the scale’s item
        code as its barcode. Check these settings against your scale’s manual. Labels that carry a price instead of a weight are not
        read, and labels are read only while the till is online.
      </p>
      {config ? (
        <>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', margin: 0 }}>
            <input type="checkbox" aria-label="Read weighing scale labels" checked={config.enabled} onChange={(e) => change({ enabled: e.target.checked })} />
            Read scale labels at the till
          </label>
          <div role="group" aria-label="Scale label prefixes" style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <span>Labels start with:</span>
            {PREFIXES.map((p) => (
              <label key={p} style={{ display: 'flex', gap: 4, alignItems: 'center', margin: 0 }}>
                <input
                  type="checkbox"
                  aria-label={`Scale prefix ${p}`}
                  checked={config.prefixes.includes(p)}
                  onChange={(e) => change({ prefixes: e.target.checked ? [...config.prefixes, p] : config.prefixes.filter((x) => x !== p) })}
                />
                {p}
              </label>
            ))}
          </div>
          <label style={{ margin: 0 }}>
            <span>Digits in the item code</span>
            <select aria-label="Scale item code digits" value={config.item_digits} onChange={(e) => change({ item_digits: Number(e.target.value) })}>
              {[4, 5, 6].map((n) => (
                <option key={n} value={n}>{n}</option>
              ))}
            </select>
          </label>
          <label style={{ margin: 0 }}>
            <span>Decimal places in the weight</span>
            <select aria-label="Scale weight decimals" value={config.decimals} onChange={(e) => change({ decimals: Number(e.target.value) })}>
              <option value={3}>3 (grams, as kilograms)</option>
              <option value={2}>2</option>
              <option value={1}>1</option>
              <option value={0}>0</option>
            </select>
          </label>
          <p className="muted" style={{ margin: 0, fontFamily: 'monospace' }}>
            Label: {'PP'} {'I'.repeat(digits)} {'W'.repeat(10 - digits)} C (prefix, item code, weight, check digit)
          </p>
          <button type="button" className="btn-primary" disabled={busy} aria-label="Save scale settings" onClick={() => void save()} style={{ alignSelf: 'flex-start' }}>
            {busy ? 'Saving…' : 'Save scale settings'}
          </button>
        </>
      ) : null}
      {error ? <p role="alert">{error}</p> : null}
      {saved ? <p role="status">{saved}</p> : null}
    </section>
  );
}
