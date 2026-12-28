'use client';

import { useState } from 'react';
import FormModal from './FormModal';
import { api } from '../lib/api';

/** Driver, vehicle and dispatch notes for a sales order (shown on the delivery note). */
export default function DispatchDetailsModal({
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
  const [driver, setDriver] = useState('');
  const [vehicle, setVehicle] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function save() {
    // Only send what was typed, so saving never wipes details set earlier.
    const body: Record<string, string> = {};
    if (driver.trim()) body.driver_name = driver.trim();
    if (vehicle.trim()) body.vehicle_number = vehicle.trim();
    if (notes.trim()) body.dispatch_notes = notes.trim();
    if (!Object.keys(body).length) {
      setError('Enter at least one detail to save.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      await api(`/sales/orders/${orderId}/dispatch`, { method: 'PATCH', body: JSON.stringify(body) });
      onSaved(`Dispatch details saved for ${orderNumber}`);
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not save dispatch details');
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormModal title={`Dispatch details · ${orderNumber}`} onClose={onClose} busy={busy} closeLabel="Close">
      <p className="muted">These appear on the delivery note. Leave a field empty to keep what is already saved.</p>
      <label className="muted">
        Driver name
        <input value={driver} maxLength={150} aria-label="Dispatch driver name" onChange={(e) => setDriver(e.target.value)} />
      </label>
      <label className="muted">
        Vehicle number
        <input value={vehicle} maxLength={30} aria-label="Dispatch vehicle number" onChange={(e) => setVehicle(e.target.value)} />
      </label>
      <label className="muted">
        Dispatch notes
        <textarea value={notes} maxLength={500} rows={3} aria-label="Dispatch notes" onChange={(e) => setNotes(e.target.value)} />
      </label>
      {error ? <p style={{ color: 'var(--danger)' }}>{error}</p> : null}
      <button type="button" className="btn-ok" onClick={save} disabled={busy} aria-label="Save dispatch details">
        Save dispatch details
      </button>
    </FormModal>
  );
}
