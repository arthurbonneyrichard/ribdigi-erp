'use client';

/**
 * Ribdigi House CRM: Ribdigi House's own customers, WhatsApp inbox, support tickets and leads.
 * The server refuses every company account; this page only shows what the signed-in role may use.
 */

import { Suspense, useCallback, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import PageHeader from '../../../components/PageHeader';
import { Tabs } from '../../../components/PlatformUi';
import { CRM, type Me, type Staff } from '../../../lib/crm';
import { useLoad, type Say } from '../platform/field-marketing/shared';
import { Automation } from './automation';
import { Campaigns } from './campaigns';
import { Companies } from './companies';
import { Contacts } from './contacts';
import { Quotations } from './quotations';
import { Receptionist } from './receptionist';
import { Reports } from './reports';
import { Inbox } from './inbox';
import { Leads } from './leads';
import { Overview, Team, WhatsappSettings } from './manage';
import { Tickets } from './tickets';

const TABS: [string, string, string | null][] = [
  ['overview', 'Overview', null],
  ['inbox', 'WhatsApp inbox', 'inbox'],
  ['contacts', 'Customers', 'contacts'],
  ['leads', 'Leads and follow-ups', 'leads'],
  ['quotations', 'Quotations', 'quotes'],
  ['tickets', 'Support tickets', 'tickets'],
  ['companies', 'ERP companies', 'erp_support'],
  ['campaigns', 'Campaigns', 'campaigns'],
  ['automation', 'Automation', 'automation'],
  ['reports', 'Reports', 'reports'],
  ['team', 'CRM team', 'team'],
  ['receptionist', 'AI receptionist', 'settings'],
  ['whatsapp', 'WhatsApp settings', 'settings'],
];

function Crm() {
  const router = useRouter();
  const params = useSearchParams();
  const [message, setMessage] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const say: Say = useCallback((tone, text) => {
    setMessage({ tone, text });
    window.clearTimeout(timer.current);
    if (tone === 'ok') timer.current = window.setTimeout(() => setMessage(null), 5000);
  }, []);
  const go = useCallback((next: Record<string, string>) => router.push(`/crm?${new URLSearchParams(next)}`), [router]);
  const me = useLoad<Me>(`${CRM}/me`, say);
  const staff = useLoad<Staff[]>(`${CRM}/staff`, say);
  const caps = me.data?.capabilities || [];
  const allowed = TABS.filter(([, , cap]) => !cap || caps.includes(cap));
  const wanted = params.get('tab') || 'overview';
  const tab = allowed.some(([key]) => key === wanted) ? wanted : 'overview';

  return (
    <div className="plat hcrm">
      <PageHeader
        className="plat-hero"
        kicker="Ribdigi House"
        kickerClassName="plat-kicker"
        title="CRM and communication"
        subtitle="Customers, WhatsApp conversations, support tickets and leads. Only Ribdigi House staff can open this."
        subtitleClassName="plat-sub"
        icon="map"
      />
      {message ? (
        <p className={`erp-banner ${message.tone}`} role={message.tone === 'err' ? 'alert' : 'status'}>
          {message.text}
        </p>
      ) : null}
      {me.data ? (
        <>
          <Tabs tabs={allowed.map(([key, label]) => ({ key, label }))} active={tab} onChange={(key) => go({ tab: key })} label="CRM sections" />
          {tab === 'overview' ? <Overview say={say} go={go} /> : null}
          {tab === 'inbox' ? <Inbox say={say} caps={caps} staff={staff.data || []} initial={params.get('chat') || ''} go={go} /> : null}
          {tab === 'contacts' ? <Contacts say={say} caps={caps} staff={staff.data || []} initial={params.get('contact') || ''} go={go} /> : null}
          {tab === 'leads' ? <Leads say={say} caps={caps} staff={staff.data || []} /> : null}
          {tab === 'tickets' ? <Tickets say={say} caps={caps} staff={staff.data || []} initial={params.get('ticket') || ''} go={go} /> : null}
          {tab === 'quotations' ? <Quotations say={say} /> : null}
          {tab === 'companies' ? <Companies say={say} caps={caps} userId={me.data.id} userRole={me.data.role} /> : null}
          {tab === 'campaigns' ? <Campaigns say={say} caps={caps} /> : null}
          {tab === 'automation' ? <Automation say={say} caps={caps} staff={staff.data || []} /> : null}
          {tab === 'reports' ? <Reports say={say} caps={caps} staff={staff.data || []} /> : null}
          {tab === 'team' ? <Team say={say} onChange={staff.reload} /> : null}
          {tab === 'receptionist' ? <Receptionist say={say} /> : null}
          {tab === 'whatsapp' ? <WhatsappSettings say={say} /> : null}
        </>
      ) : (
        <p className="muted">Loading…</p>
      )}
    </div>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <Crm />
    </Suspense>
  );
}
