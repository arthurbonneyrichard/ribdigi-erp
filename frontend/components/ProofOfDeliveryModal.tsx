'use client';

import { useState } from 'react';
import FormModal from './FormModal';
import { api } from '../lib/api';

/** Record who received a delivered order. It is saved once and printed on the delivery note. */
export default function ProofOfDeliveryModal({
  orderId,
  orderNumber,
  onClose,
  onSaved,
}: {
  orderId: string;
  orderNumber: string;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const [who, setWho] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function save() {
    if (!who.trim()) {
      setError('Enter the name of the person who received the goods.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      await api(`/sales/orders/${orderId}/proof-of-delivery`, {
        method: 'POST',
        body: JSON.stringify({ received_by: who.trim(), notes: notes.trim() || null }),
      });
      onSaved(`Proof of delivery recorded for ${orderNumber}`);
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not record proof of delivery');
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormModal title={`Proof of delivery · ${orderNumber}`} onClose={onClose} busy={busy} closeLabel="Close">
      <p className="muted">This can only be saved once, so check the name before you save.</p>
      <label className="muted">
        Received by
        <input value={who} maxLength={150} aria-label="Delivery received by" onChange={(e) => setWho(e.target.value)} />
      </label>
      <label className="muted">
        Notes (damage, shortages)
        <textarea value={notes} maxLength={500} rows={3} aria-label="Delivery notes" onChange={(e) => setNotes(e.target.value)} />
      </label>
      {error ? <p style={{ color: 'var(--danger)' }}>{error}</p> : null}
      <button type="button" className="btn-ok" onClick={save} disabled={busy} aria-label="Save proof of delivery">
        Save proof of delivery
      </button>
    </FormModal>
  );
}
