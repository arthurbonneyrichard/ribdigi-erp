'use client';

import { useEffect, useState } from 'react';
import { type CustomerView, watchCustomerDisplay } from '../../lib/customerDisplay';
import './customer-display.css';

/** The screen facing the customer. It only shows what the till on this computer sends it. */
export default function CustomerDisplayPage() {
  const [view, setView] = useState<CustomerView>({ status: 'idle' });

  useEffect(() => {
    document.title = 'Customer screen';
    return watchCustomerDisplay(setView);
  }, []);

  const lines = view.lines || [];
  return (
    <main className="cdisp">
      <header>
        <h1>{view.shop || 'Welcome'}</h1>
        <button type="button" onClick={() => void document.documentElement.requestFullscreen?.()}>
          Full screen
        </button>
      </header>
      {view.status === 'sale' ? (
        <>
          <ul aria-label="Your items">
            {/* The newest item is what the customer looks for, so the list follows the bottom. */}
            {[...lines].reverse().map((line, i) => (
              <li key={`${line.name}-${lines.length - i}`}>
                <span>
                  <strong>{line.name}</strong>
                  <small>
                    {line.quantity}
                    {line.note ? ` · ${line.note}` : ''}
                  </small>
                </span>
                <b>{line.amount}</b>
              </li>
            ))}
          </ul>
          <footer aria-live="polite">
            <span>Total</span>
            <strong>{view.total}</strong>
          </footer>
        </>
      ) : view.status === 'paid' ? (
        <section className="cdisp-paid" role="status">
          <p>Thank you</p>
          <strong>{view.total}</strong>
          {view.change ? <em>Your change: {view.change}</em> : null}
        </section>
      ) : (
        <section className="cdisp-paid">
          <p>Welcome</p>
          <small>Your items will show here.</small>
        </section>
      )}
    </main>
  );
}
