'use client';

import { useCallback, useEffect, useState } from 'react';
import { api } from '../../../lib/api';

type View = {
  configured: boolean;
  mode: 'test' | 'live';
  webhook_url: string;
};

/** The restaurant's own Paystack key: guests pay on the website, and the till can send Mobile Money prompts. */
export default function OnlinePaymentSettings() {
  const [view, setView] = useState<View | null>(null);
  const [secret, setSecret] = useState('');
  const [mode, setMode] = useState<'test' | 'live'>('test');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const res = await api('/restaurant/online-payment', { errorDialog: 'banner' });
      setView(res?.data || null);
      if (res?.data?.mode) setMode(res.data.mode);
    } catch {
      /* the owner may not be allowed to see it */
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save(remove = false) {
    setBusy(true);
    setError('');
    setNote('');
    try {
      const res = await api('/restaurant/online-payment', {
        method: 'PUT',
        body: JSON.stringify(remove ? { remove: true } : { mode, ...(secret.trim() ? { secret: secret.trim() } : {}) }),
      });
      setView(res?.data || null);
      setSecret('');
      setNote(remove ? 'Online payment is off.' : 'Saved. Guests can now pay on your website.');
    } catch (err: any) {
      setError(err.message || 'Could not save online payment');
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="rd-panel rd-domain" open={!view?.configured}>
      <summary>
        <strong>Online payment (Paystack)</strong>
        <span>{view?.configured ? `On · ${view.mode} mode` : 'Not set up'}</span>
      </summary>
      <p className="rd-hint-line">
        Guests can pay for website orders by card or Mobile Money. The money goes to your own Paystack account; this
        system only records it. The same key lets the till send Mobile Money prompts. An order paid online waits for
        the payment before the kitchen can start it.
      </p>
      <div className="rest-order-form rd-form-grid">
        <label>
          <span>Paystack secret key</span>
          <input
            aria-label="Paystack secret key"
            type="password"
            autoComplete="off"
            placeholder={view?.configured ? 'Saved. Paste a new key to replace it' : 'sk_test_… or sk_live_…'}
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
          />
        </label>
        <label>
          <span>Mode</span>
          <select aria-label="Paystack mode" value={mode} onChange={(e) => setMode(e.target.value as 'test' | 'live')}>
            <option value="test">Test (no real money)</option>
            <option value="live">Live</option>
          </select>
        </label>
        <div className="rd-form-actions">
          <button type="button" className="rd-primary" aria-label="Save online payment" disabled={busy || (!secret.trim() && !view?.configured)} onClick={() => save(false)}>
            Save
          </button>
          {view?.configured ? (
            <button type="button" aria-label="Turn off online payment" disabled={busy} onClick={() => save(true)}>
              Turn off
            </button>
          ) : null}
        </div>
      </div>
      {view ? (
        <p className="rd-hint-line">
          In your Paystack dashboard, under Settings → API Keys &amp; Webhooks, set the webhook URL to{' '}
          <code>{view.webhook_url}</code> so a payment is recorded even if the guest closes the page.
        </p>
      ) : null}
      {note ? <p role="status">{note}</p> : null}
      {error ? <p role="alert">{error}</p> : null}
    </details>
  );
}
