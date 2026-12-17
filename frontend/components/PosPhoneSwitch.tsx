'use client';

import { useEffect, useRef } from 'react';

export type PosPane = 'products' | 'cart';

type Props = {
  pane: PosPane;
  onChange: (pane: PosPane) => void;
  count: number;
  total: string;
  /** A sale has just been paid: the change and receipt are on the cart side. */
  done: boolean;
  /** A till message that sits on the cart side; shown here while products are on screen. */
  notice: string;
};

/**
 * Phones only (hidden above 600 px by pos-modern.css): the till shows either the products or the
 * cart, each with the whole screen, instead of squeezing both.
 */
export default function PosPhoneSwitch({ pane, onChange, count, total, done, notice }: Props) {
  const wasDone = useRef(done);

  useEffect(() => {
    if (done !== wasDone.current) onChange(done ? 'cart' : 'products');
    wasDone.current = done;
  }, [done, onChange]);

  // F2 and / put the cursor in the product search, which must be on screen first.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || el.isContentEditable);
      if (e.key !== 'F2' && !(e.key === '/' && !typing)) return;
      onChange('products');
      // The till's own shortcut ran while the box was still hidden, so focus it once it is drawn.
      requestAnimationFrame(() => document.querySelector<HTMLInputElement>('.tpos-search-input')?.focus());
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [onChange]);

  const items = `${count} ${count === 1 ? 'item' : 'items'}`;

  return (
    <div className="pos-phone-switch">
      {pane === 'products' && notice ? (
        <p className="pos-phone-notice" role="status">
          {notice}
        </p>
      ) : null}
      {pane === 'products' ? (
        <button type="button" onClick={() => onChange('cart')} aria-label={`View cart: ${items}, ${total}`}>
          <span>View cart · {items}</span>
          <strong>{total}</strong>
        </button>
      ) : (
        <button type="button" onClick={() => onChange('products')} aria-label="Back to products">
          <span>← Back to products</span>
        </button>
      )}
    </div>
  );
}
