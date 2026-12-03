'use client';

import { useEffect, useState } from 'react';
import { api } from '../lib/api';

type Centre = { id: string; code: string; name: string };

/**
 * Optional "which part of the business is this for" choice. Renders nothing when the company
 * has no cost centres, or when the person cannot see them (no accounting access).
 */
export default function CostCentrePick({
  value,
  onChange,
  ariaLabel,
  label = 'Cost centre',
}: {
  value: string;
  onChange: (id: string) => void;
  ariaLabel: string;
  label?: string;
}) {
  const [centres, setCentres] = useState<Centre[]>([]);
  useEffect(() => {
    api('/accounting/cost-centres?status=active')
      .then((r) => setCentres(r.data || []))
      .catch(() => setCentres([]));
  }, []);
  if (centres.length === 0) return null;
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={ariaLabel} title={label}>
        <option value="">None</option>
        {centres.map((c) => (
          <option key={c.id} value={c.id}>
            {c.code} — {c.name}
          </option>
        ))}
      </select>
    </label>
  );
}
