/**
 * What the shop's offers take off the cart on screen. The server works it out, the same way it
 * will when the sale is saved, so the till never does its own offer arithmetic.
 */

import { useEffect, useState } from 'react';
import { api } from './api';

export type OfferSaving = { discount: number; offer: string };

type Line = { id: string; product_id?: string; variant_id?: string | null; quantity: number };

export function useTillOffers(enabled: boolean, cart: Line[], customerId: string) {
  const [active, setActive] = useState(false);
  const [quote, setQuote] = useState<{ key: string; byLine: Record<string, OfferSaving> }>({ key: '', byLine: {} });
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    let live = true;
    const check = () =>
      api('/pos/offers')
        .then((res) => {
          if (live) setActive((res?.data?.offers || []).some((o: { running?: boolean }) => o.running));
        })
        .catch(() => undefined);
    void check();
    // A manager may switch an offer on or off while the till is open.
    const timer = window.setInterval(check, 60_000);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [enabled, attempt]);

  const items = cart.map((c) => ({ product_id: c.product_id || c.id, variant_id: c.variant_id || null, quantity: c.quantity }));
  const key = enabled && active && cart.length ? JSON.stringify([customerId, cart.map((c) => c.id), items]) : '';

  useEffect(() => {
    if (!key) return;
    let live = true;
    setFailed(false);
    const [party, ids, lines] = JSON.parse(key) as [string, string[], unknown[]];
    const timer = window.setTimeout(() => {
      api('/pos/offers/quote', { method: 'POST', body: JSON.stringify({ party_id: party || null, items: lines }) })
        .then((res) => {
          if (!live) return;
          const byLine: Record<string, OfferSaving> = {};
          for (const row of res?.data?.lines || []) byLine[ids[row.index]] = { discount: Number(row.discount), offer: String(row.offer) };
          setQuote({ key, byLine });
        })
        .catch(() => {
          if (live) setFailed(true);
        });
    }, 150);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [key, attempt]);

  const current = Boolean(key) && quote.key === key;
  return {
    byLine: current ? quote.byLine : ({} as Record<string, OfferSaving>),
    /** The total on screen is not final until this is false. */
    pending: Boolean(key) && !current,
    failed: Boolean(key) && !current && failed,
    retry: () => setAttempt((n) => n + 1),
  };
}
