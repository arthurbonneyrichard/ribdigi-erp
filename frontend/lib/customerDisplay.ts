/**
 * The screen facing the customer: a second window on the till computer (usually dragged to a second
 * monitor). The till tells it what is on the sale; nothing is sent over the network.
 */

import { useEffect } from 'react';

export type CustomerView = {
  status: 'idle' | 'sale' | 'paid';
  shop?: string;
  lines?: { name: string; quantity: number; amount: string; note?: string }[];
  total?: string;
  /** Change to hand back, already formatted, when the sale has been paid. */
  change?: string;
};

const CHANNEL = 'ribdigi.customer-display';
const SAVED = 'ribdigi.customer-display.last';
const IDLE: CustomerView = { status: 'idle' };

function send(view: CustomerView) {
  try {
    localStorage.setItem(SAVED, JSON.stringify(view));
  } catch {
    /* a private window keeps nothing; the live message below still arrives */
  }
  if (typeof BroadcastChannel === 'undefined') return;
  const channel = new BroadcastChannel(CHANNEL);
  channel.postMessage(view);
  channel.close();
}

/** Keep the customer screen showing this. It goes back to the welcome when the till is closed. */
export function useCustomerDisplay(view: CustomerView) {
  const text = JSON.stringify(view);
  useEffect(() => {
    send(JSON.parse(text) as CustomerView);
  }, [text]);
  useEffect(() => {
    const clear = () => send(IDLE);
    window.addEventListener('pagehide', clear);
    return () => {
      window.removeEventListener('pagehide', clear);
      clear();
    };
  }, []);
}

/** For the customer screen itself. */
export function watchCustomerDisplay(show: (view: CustomerView) => void): () => void {
  try {
    show((JSON.parse(localStorage.getItem(SAVED) || 'null') as CustomerView) || IDLE);
  } catch {
    show(IDLE);
  }
  if (typeof BroadcastChannel === 'undefined') return () => undefined;
  const channel = new BroadcastChannel(CHANNEL);
  channel.onmessage = (event) => show(event.data as CustomerView);
  return () => channel.close();
}

export function openCustomerDisplay() {
  window.open('/customer-display', 'ribdigi-customer-display', 'width=900,height=700');
}
