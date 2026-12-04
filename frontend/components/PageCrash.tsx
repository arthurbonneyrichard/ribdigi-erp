'use client';

import { useEffect } from 'react';
import { recordFailure } from '../lib/errorAlerts';

/** Shown by the route error boundaries when a screen stops working. */
export default function PageCrash({ reference, onRetry, publicPage = false }: { reference?: string; onRetry: () => void; publicPage?: boolean }) {
  useEffect(() => {
    if (publicPage) return;
    recordFailure({
      kind: 'page',
      severity: 'critical',
      title: `PAGE STOPPED WORKING (${window.location.pathname})`.slice(0, 120),
      message: reference ? `Screen error ${reference}` : 'A screen stopped working.',
    });
  }, [publicPage, reference]);

  return (
    <div role="alert" style={{ maxWidth: 480, margin: '48px auto', padding: 20, borderTop: '6px solid #B42318', borderRadius: 12, background: '#fff', color: '#10211B', boxShadow: '0 12px 32px rgba(0,26,14,.18)' }}>
      <h2 style={{ marginTop: 0 }}>THIS PAGE STOPPED WORKING</h2>
      <p>Something on this screen failed to load or run.</p>
      <p>
        <strong>If you were {publicPage ? 'sending an order or a payment' : 'saving something'},</strong> check whether it went through before doing it again.
      </p>
      <p>
        <strong>What to do:</strong>{' '}
        {publicPage
          ? 'press Try again, or reload the page.'
          : 'press Try again. If it keeps happening, reload the page or go to the dashboard and tell your administrator.'}
      </p>
      {reference ? <p style={{ fontSize: 12 }}>Reference: {reference}</p> : null}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button type="button" onClick={onRetry} aria-label="Try the page again">
          Try again
        </button>
        <button type="button" onClick={() => window.location.reload()} aria-label="Reload the page">
          Reload page
        </button>
        {publicPage ? null : (
          <button type="button" onClick={() => window.location.assign('/dashboard')} aria-label="Go to dashboard">
            Go to dashboard
          </button>
        )}
      </div>
    </div>
  );
}
