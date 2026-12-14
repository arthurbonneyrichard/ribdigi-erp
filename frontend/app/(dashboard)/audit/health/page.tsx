'use client';

/** System health for the company administrator: the ERP, this company's own parts, and this device. */

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import PageHeader from '../../../../components/PageHeader';
import { api } from '../../../../lib/api';
import { probeApi } from '../../../../lib/connectivity';
import { describeDevice, type HealthItem, type HealthState } from '../../../../lib/deviceHealth';
import { formatWhen } from '../../../../lib/format';
import { queueSummary } from '../../../../lib/posOffline';
import { pendingSales, readQueue } from '../../../../lib/restaurantOffline';
import { useCompanyFormat } from '../../../../lib/useCompanyFormat';
import '../audit-ui.css';
import './health.css';

const WORD: Record<HealthState, string> = { operational: 'Operational', degraded: 'Degraded', unavailable: 'Unavailable', unknown: 'Unknown' };

async function lookAtDevice(): Promise<HealthItem[]> {
  let waiting: number | null = null;
  let needsAttention = 0;
  try {
    const pos = await queueSummary();
    needsAttention = pos.needs_attention;
    waiting = pos.pending + pos.syncing + pos.needs_attention;
    for (const desk of ['restaurant', 'bakery'] as const) waiting += pendingSales(readQueue(undefined, undefined, desk)).length;
  } catch {
    waiting = null;
  }
  let storage = false;
  try {
    localStorage.setItem('ribdigi.health.probe', '1');
    localStorage.removeItem('ribdigi.health.probe');
    storage = typeof indexedDB !== 'undefined';
  } catch {
    storage = false;
  }
  return describeDevice({ browserOnline: navigator.onLine, server: await probeApi(), waiting, needsAttention, storage });
}

function List({ title, items }: { title: string; items: HealthItem[] }) {
  return (
    <section className="card health-card" aria-label={title}>
      <h2>{title}</h2>
      <ul>
        {items.map((i) => (
          <li key={i.key} className={`health-row is-${i.status}`}>
            <span className="health-state">{WORD[i.status]}</span>
            <div>
              <strong>{i.label}</strong>
              <p>{i.detail}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function SystemHealthPage() {
  const company = useCompanyFormat();
  const [device, setDevice] = useState<HealthItem[]>([]);
  const [server, setServer] = useState<{ checked_at: string; services: HealthItem[]; company: HealthItem[] } | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    const [here, there] = await Promise.allSettled([lookAtDevice(), api('/system-health')]);
    if (here.status === 'fulfilled') setDevice(here.value);
    if (there.status === 'fulfilled') {
      setServer(there.value.data);
      setError('');
    } else {
      // An old answer would look current, so it is cleared.
      setServer(null);
      setError(`The server side could not be checked: ${there.reason instanceof Error ? there.reason.message : 'no answer'}`);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="audit-ui">
      <PageHeader
        title="System health"
        subtitle="What is working now. Unknown means nothing can confirm it, not that it is fine."
        actions={<Link href="/audit">Back to Audit</Link>}
      />
      <div className="health-actions">
        <button type="button" aria-label="Check system health again" disabled={loading} onClick={() => void load()}>
          {loading ? 'Checking…' : 'Check again'}
        </button>
        <Link href="/audit/errors">Open the error log</Link>
        {server ? <span>Server checked {formatWhen(server.checked_at, company)}</span> : null}
      </div>
      {error && <p className="audit-ui-alert" role="alert">{error}</p>}
      <List title="This device" items={device} />
      {server ? (
        <>
          <List title="Your company" items={server.company} />
          <List title="ERP services" items={server.services} />
        </>
      ) : null}
    </div>
  );
}
