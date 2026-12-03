'use client';

/**
 * Retail till: sell a gift card for money. The customer pays, the server creates the card and the
 * receipt prints its code. A repeated press sends the same request id, so only one card is sold.
 */

import { useRef, useState } from 'react';
import { api } from '../lib/api';
import { printPaymentReceipt } from '../lib/receiptPrint';
import TillMomoPrompt from './TillMomoPrompt';

type Props = {
  formatMoney: (n: number) => string;
};

const METHODS: [string, string][] = [
  ['cash', 'Cash'],
  ['mobile_money', 'MoMo'],
  ['card', 'Card'],
  ['bank_transfer', 'Bank'],
];
const QUICK = [20, 50, 100, 200];

function newRequestId() {
  // crypto.randomUUID needs a secure page; a till opened over plain http on the shop network has none.
  return 'xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx'.replace(/x/g, () => Math.floor(Math.random() * 16).toString(16));
}

export default function PosGiftCardSale({ formatMoney }: Props) {
  const [amount, setAmount] = useState('');
  const [method, setMethod] = useState('cash');
  const [reference, setReference] = useState('');
  const [sold, setSold] = useState<{ id: string; code: string; balance: number } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const requestId = useRef('');
  const sending = useRef(false);
  const value = Math.round((Number(amount) || 0) * 100) / 100;

  function change(update: () => void) {
    requestId.current = '';
    setSold(null);
    setError('');
    update();
  }

  async function sell() {
    if (sending.current || !(value > 0)) return;
    sending.current = true;
    setBusy(true);
    setError('');
    requestId.current ||= newRequestId();
    try {
      const res = await api('/gift-cards/sell', {
        method: 'POST',
        body: JSON.stringify({ amount: value, method, reference: reference.trim() || null, request_id: requestId.current }),
      });
      const card = res.data;
      setSold(card);
      setAmount('');
      setReference('');
      requestId.current = '';
      printPaymentReceipt('gift_card_sale', card.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The gift card was not sold. Try again.');
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  return (
    <div role="region" aria-label="Sell a gift card" className="pos-hold-panel">
      <div className="pos-lay-form">
        <strong>Sell a gift card</strong>
        <div className="pos-gift-quick is-wide">
          {QUICK.map((q) => (
            <button key={q} type="button" className={value === q ? 'is-on' : ''} aria-label={`Gift card of ${q}`} onClick={() => change(() => setAmount(String(q)))}>
              {q}
            </button>
          ))}
        </div>
        <input
          aria-label="Gift card sale amount"
          inputMode="decimal"
          placeholder="Amount on the card"
          value={amount}
          onChange={(e) => change(() => setAmount(e.target.value.replace(/[^0-9.]/g, '')))}
        />
        <select aria-label="Gift card payment method" value={method} onChange={(e) => change(() => { setMethod(e.target.value); setReference(''); })}>
          {METHODS.map(([k, label]) => (
            <option key={k} value={k}>{label}</option>
          ))}
        </select>
        {method === 'mobile_money' && value > 0 ? (
          <div className="is-wide">
            <TillMomoPrompt key={value} base="/pos" amount={value} onPaid={(ref) => setReference(ref)} formatMoney={formatMoney} />
          </div>
        ) : null}
        {method !== 'cash' ? (
          <input
            className="is-wide"
            aria-label="Gift card payment reference"
            placeholder="Payment reference (optional)"
            value={reference}
            onChange={(e) => change(() => setReference(e.target.value))}
          />
        ) : null}
        <button type="button" className="pos-hold-go is-wide" disabled={busy || !(value > 0)} aria-label="Take money and create gift card" onClick={() => void sell()}>
          {busy ? 'Selling…' : value > 0 ? `Take ${formatMoney(value)} and create the card` : 'Enter an amount'}
        </button>
      </div>
      {error ? <p role="alert" className="pos-hold-note is-bad">{error}</p> : null}
      {sold ? (
        <div role="status" className="pos-gift-sold">
          <small>Give the customer this code</small>
          <strong>{sold.code}</strong>
          <small>{formatMoney(Number(sold.balance || 0))} on the card</small>
          <button type="button" className="pos-gift-again" onClick={() => printPaymentReceipt('gift_card_sale', sold.id, { mode: 'print' })}>
            Print the slip again
          </button>
        </div>
      ) : null}
    </div>
  );
}
