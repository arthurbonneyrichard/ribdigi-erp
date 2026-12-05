'use client';

/**
 * The field marketer's own app, built for a phone. Outside the company workspace shell: a marketer
 * belongs to Ribdigi House and sees only their own work.
 */

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import FieldLocationSharer, { type Sharing } from '../../components/FieldLocationSharer';
import { api, clearSessionAndRedirect, isConfirmedAuthExpiry } from '../../lib/api';
import { getAccessTokenSync, hydrateAuth } from '../../lib/authStorage';
import { bumpLastActivity, hasStoredActivity, isIdleExpired } from '../../lib/idleSession';
import { errorText } from '../../lib/field';
import { getMe } from '../../lib/meCache';
import { roleHomePath } from '../../lib/tenantNav';
import { LeadForm, LeadList, LeadView, type LeadDetail } from './leads';
import { AttendanceHistory, More, MyPerformance, Notices, Reports } from './more';
import { useLoad, type Go, type Say } from './parts';
import { Home, Tasks, Visits, type Dashboard } from './work';
import './field.css';

type Me = {
  profile: Record<string, any>;
  sharing: Sharing;
  settings: { ping_retention_days: number; location_retention_days: number };
};

const TABS: [string, string, string][] = [
  ['home', 'Home', '⌂'],
  ['leads', 'Leads', '☰'],
  ['visits', 'Visits', '◉'],
  ['tasks', 'Follow-ups', '◷'],
  ['more', 'More', '⋯'],
];

const IDLE_MS = 60 * 60 * 1000;

function FieldApp() {
  const router = useRouter();
  const params = useSearchParams();
  const tab = params.get('tab') || 'home';
  const leadId = params.get('lead') || '';
  const view = params.get('view') || '';
  const [ready, setReady] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'err' | 'warn'; text: string } | null>(null);
  const [unread, setUnread] = useState(0);
  const timer = useRef<number | undefined>(undefined);

  const say: Say = useCallback((tone, text) => {
    setMessage({ tone, text });
    window.clearTimeout(timer.current);
    if (tone === 'ok') timer.current = window.setTimeout(() => setMessage(null), 4000);
  }, []);

  const go: Go = useCallback(
    (next) => {
      router.push(`/field?${new URLSearchParams(next)}`);
      window.scrollTo(0, 0);
    },
    [router],
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      await hydrateAuth();
      if (!getAccessTokenSync()) {
        router.replace('/');
        return;
      }
      if (hasStoredActivity() && isIdleExpired(IDLE_MS)) {
        clearSessionAndRedirect();
        return;
      }
      try {
        const me = await getMe();
        const role = String(me?.data?.role || '');
        if (cancelled) return;
        if (role !== 'field_marketer') {
          router.replace(roleHomePath(role, me?.data?.industry));
          return;
        }
        bumpLastActivity();
        setReady(true);
      } catch (err) {
        if (isConfirmedAuthExpiry(err)) clearSessionAndRedirect();
        else if (!cancelled) setMessage({ tone: 'err', text: errorText(err, 'Could not reach the server. Reload when you have a connection.') });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [router]);

  const me = useLoad<Me>(ready ? '/field/me' : null, say);
  const dashboard = useLoad<Dashboard>(ready ? '/field/dashboard' : null, say);
  const reloadMe = me.reload;
  const reloadDashboard = dashboard.reload;

  const countUnread = useCallback(async () => {
    try {
      const res = await api('/notifications?status=unread&limit=100');
      setUnread(Array.isArray(res?.data) ? res.data.length : 0);
    } catch {
      /* the badge simply keeps its last value */
    }
  }, []);

  const refresh = useCallback(() => {
    bumpLastActivity();
    void reloadMe();
    void reloadDashboard();
    void countUnread();
  }, [reloadMe, reloadDashboard, countUnread]);

  useEffect(() => {
    if (!ready) return;
    void countUnread();
    const every = window.setInterval(() => {
      if (document.visibilityState === 'visible') refresh();
    }, 90_000);
    return () => window.clearInterval(every);
  }, [ready, countUnread, refresh]);

  // Figures change after visits and registrations made on other tabs.
  useEffect(() => {
    if (ready && (tab === 'home' || tab === 'visits') && !leadId) void reloadDashboard();
    if (ready) bumpLastActivity();
  }, [ready, tab, leadId, reloadDashboard]);

  const signOut = useCallback(async () => {
    try {
      await api('/auth/logout', { method: 'POST' });
    } catch {
      /* the session is cleared here regardless */
    }
    clearSessionAndRedirect();
  }, []);

  const onDuty = Boolean(dashboard.data?.attendance);
  const title = useMemo(() => TABS.find(([k]) => k === tab)?.[1] || 'Field work', [tab]);

  let body = <p className="fm-muted">Loading…</p>;
  if (me.data && dashboard.data) {
    if (tab === 'leads' && params.get('new')) body = <LeadForm go={go} say={say} onDuty={onDuty} />;
    else if (tab === 'leads' && leadId && params.get('edit')) body = <EditLead id={leadId} go={go} say={say} onDuty={onDuty} />;
    else if (tab === 'leads' && leadId)
      body = <LeadView key={leadId} id={leadId} go={go} say={say} onDuty={onDuty} openVisit={dashboard.data.open_visit} refresh={refresh} />;
    else if (tab === 'leads') body = <LeadList go={go} say={say} />;
    else if (tab === 'visits') body = <Visits dashboard={dashboard.data} say={say} refresh={refresh} go={go} />;
    else if (tab === 'tasks') body = <Tasks say={say} go={go} />;
    else if (tab === 'more' && view === 'reports')
      body = <Reports id={params.get('report') || ''} go={go} say={say} refresh={refresh} dueFor={dashboard.data.report_due_for} />;
    else if (tab === 'more' && view === 'performance') body = <MyPerformance say={say} />;
    else if (tab === 'more' && view === 'notifications') body = <Notices say={say} go={go} onRead={countUnread} />;
    else if (tab === 'more' && view === 'attendance') body = <AttendanceHistory say={say} sharing={me.data.sharing} retention={me.data.settings} />;
    else if (tab === 'more') body = <More go={go} unread={unread} profile={me.data.profile} signOut={signOut} />;
    else body = <Home dashboard={dashboard.data} sharing={me.data.sharing} say={say} refresh={refresh} go={go} />;
  }

  return (
    <div className="fm">
      <FieldLocationSharer sharing={me.data?.sharing || null} onChange={refresh} />
      <header className="fm-top">
        <div className="fm-top-in">
          <div>
            <h1>{tab === 'home' ? `Hello, ${String(me.data?.profile.full_name || '').split(' ')[0] || 'there'}` : title}</h1>
            <p>Ribdigi House field marketing · {onDuty ? 'On duty' : 'Off duty'}</p>
          </div>
          <button type="button" onClick={() => go({ tab: 'more', view: 'notifications' })} aria-label={`Notifications, ${unread} unread`}>
            Alerts{unread ? ` (${unread})` : ''}
          </button>
        </div>
      </header>
      <main className="fm-main">
        {message ? (
          <div className={`fm-banner is-${message.tone}`} role={message.tone === 'err' ? 'alert' : 'status'}>
            {message.text}{' '}
            <button type="button" className="fm-small" onClick={() => setMessage(null)}>
              Close
            </button>
          </div>
        ) : null}
        {body}
      </main>
      <nav className="fm-tabs" aria-label="Field work">
        <div className="fm-tabs-in">
          {TABS.map(([key, label, mark]) => (
            <button key={key} type="button" aria-current={tab === key ? 'page' : undefined} onClick={() => go({ tab: key })}>
              <span aria-hidden="true" style={{ fontSize: 20, lineHeight: 1 }}>{mark}</span>
              {label}
              {key === 'tasks' && Number(dashboard.data?.stats.overdue) > 0 ? <span className="fm-badge">{dashboard.data?.stats.overdue}</span> : null}
            </button>
          ))}
        </div>
      </nav>
    </div>
  );
}

function EditLead({ id, go, say, onDuty }: { id: string; go: Go; say: Say; onDuty: boolean }) {
  const { data } = useLoad<LeadDetail>(`/field/prospects/${id}`, say);
  return data ? <LeadForm existing={data} go={go} say={say} onDuty={onDuty} /> : <p className="fm-muted">Loading…</p>;
}

export default function FieldPage() {
  return (
    <Suspense fallback={<p style={{ padding: 20 }}>Loading…</p>}>
      <FieldApp />
    </Suspense>
  );
}
