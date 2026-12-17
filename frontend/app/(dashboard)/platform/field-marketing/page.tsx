'use client';

/**
 * Owner console: Field marketing. Ribdigi House's own field team: accounts, attendance, prospects,
 * visits, daily reports, targets, territories and performance. Customer companies never see this.
 */

import { Suspense, useCallback, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import PageHeader from '../../../../components/PageHeader';
import { Tabs } from '../../../../components/PlatformUi';
import { Live, Overview, Performance, Settings } from './insights';
import { Marketers, Targets, Territories } from './people';
import { Attendance, Customers, Prospects, Reports, Visits } from './records';
import { BASE, useLoad, type Marketer, type Say, type Territory } from './shared';
import './field-marketing.css';

const TABS = [
  ['overview', 'Overview'],
  ['live', 'Live map'],
  ['marketers', 'Marketers'],
  ['attendance', 'Attendance'],
  ['prospects', 'Prospects and leads'],
  ['visits', 'Visit history'],
  ['reports', 'Daily reports'],
  ['targets', 'Targets'],
  ['territories', 'Territories'],
  ['performance', 'Performance'],
  ['customers', 'Customers'],
  ['settings', 'Marketing settings'],
];

function FieldMarketing() {
  const router = useRouter();
  const params = useSearchParams();
  const tab = params.get('tab') || 'overview';
  const [message, setMessage] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const say: Say = useCallback((tone, text) => {
    setMessage({ tone, text });
    window.clearTimeout(timer.current);
    if (tone === 'ok') timer.current = window.setTimeout(() => setMessage(null), 5000);
  }, []);
  const go = useCallback((next: Record<string, string>) => router.push(`/platform/field-marketing?${new URLSearchParams(next)}`), [router]);
  const marketers = useLoad<Marketer[]>(`${BASE}/marketers`, say);
  const territories = useLoad<Territory[]>(`${BASE}/territories`, say);
  const people = marketers.data || [];
  const areas = territories.data || [];
  const reloadPeople = useCallback(() => {
    void marketers.reload();
    void territories.reload();
  }, [marketers, territories]);

  return (
    <div className="plat fmk">
      <PageHeader
        className="plat-hero"
        kicker="Software owner"
        kickerClassName="plat-kicker"
        title="Field marketing"
        subtitle="Ribdigi House field team: who is working, which businesses they have met, and what turned into customers."
        subtitleClassName="plat-sub"
        icon="map"
      />
      {message ? (
        <p className={`erp-banner ${message.tone}`} role={message.tone === 'err' ? 'alert' : 'status'}>
          {message.text}
        </p>
      ) : null}
      <Tabs tabs={TABS.map(([key, label]) => ({ key, label }))} active={tab} onChange={(key) => go({ tab: key })} label="Field marketing sections" />
      {tab === 'overview' ? <Overview say={say} go={go} /> : null}
      {tab === 'live' ? <Live say={say} /> : null}
      {tab === 'marketers' ? <Marketers say={say} marketers={marketers.data} territories={areas} reload={reloadPeople} /> : null}
      {tab === 'attendance' ? <Attendance say={say} marketers={people} /> : null}
      {tab === 'prospects' ? <Prospects say={say} marketers={people} initialUnassigned={params.get('unassigned') === '1'} initialLead={params.get('lead') || ''} /> : null}
      {tab === 'visits' ? <Visits say={say} marketers={people} /> : null}
      {tab === 'reports' ? <Reports say={say} marketers={people} initial={params.get('report') || ''} /> : null}
      {tab === 'targets' ? <Targets say={say} marketers={people} /> : null}
      {tab === 'territories' ? <Territories say={say} marketers={people} territories={areas} reload={reloadPeople} /> : null}
      {tab === 'performance' ? <Performance say={say} marketers={people} territories={areas} /> : null}
      {tab === 'customers' ? <Customers say={say} marketers={people} /> : null}
      {tab === 'settings' ? <Settings say={say} marketers={people} /> : null}
    </div>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <FieldMarketing />
    </Suspense>
  );
}
