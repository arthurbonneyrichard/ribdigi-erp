'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import DeskIcon from '../../../components/DeskIcon';
import PageHeader from '../../../components/PageHeader';
import PageSkeleton from '../../../components/PageSkeleton';
import { MonthBars, Metric, QUIET_DAYS, Tag, TenantStatus, daysLeft, isCustomerCompany, isQuiet, timeAgo } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { getMe } from '../../../lib/meCache';
import { getPrefetched } from '../../../lib/prefetchCache';
import { industryLabel } from '../../../lib/industries';
import { platformNavItemsForRole } from '../../../lib/tenantNav';

type TenantRow = {
  id: string;
  slug?: string;
  status: string;
  industry?: string;
  company_name?: string;
  created_at?: string | null;
};

type ActivityRow = {
  id: string;
  created_at?: string;
  summary?: string;
  module?: string;
  action?: string;
};

type HealthBody = {
  status?: string;
  build_id?: string;
  checks?: Record<string, { status?: string }>;
};

const CHECK_NAMES: Record<string, string> = {
  database: 'Database',
  redis: 'Cache and rate limits',
  celery_broker: 'Background jobs',
  platform_workspace: 'Owner workspace',
};

function healthTone(status?: string) {
  if (status === 'ok') return 'ok' as const;
  if (status === 'degraded' || status === 'skipped') return 'warn' as const;
  return 'bad' as const;
}

function healthLabel(status?: string) {
  if (status === 'ok') return 'Healthy';
  if (status === 'degraded') return 'Degraded';
  if (status === 'skipped') return 'Not checked';
  return 'Down';
}

type UpcomingRow = {
  tenant_id: string;
  company_name: string;
  status?: string;
  kind?: string;
  days_remaining?: number | null;
};

type PlatformSummary = {
  tenant_count?: number;
  by_package?: Record<string, number>;
  open_support_tickets?: number;
  paid_invoice_count?: number;
  paid_revenue_by_currency?: Record<string, number>;
  paid_revenue_by_month?: Record<string, { month: string; amount: number }[]>;
  active_billing_accounts?: number;
  attention_count?: number;
};

function fmtMoney(currency: string, amount: number) {
  return `${currency} ${Number(amount || 0).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

const PLATFORM_ROLES = [
  'super_admin',
  'platform_owner',
  'platform_admin',
  'platform_support',
  'platform_finance',
];

function fmtDate(value?: string | null) {
  if (!value) return '—';
  try {
    return new Date(value).toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return value;
  }
}

const STATUS_ROWS = [
  { key: 'active', label: 'Active', mark: 'plat-mark-ok' },
  { key: 'trial', label: 'Trial', mark: 'plat-mark-info' },
  { key: 'grace', label: 'Grace', mark: 'plat-mark-warn' },
  { key: 'suspended', label: 'Suspended', mark: 'plat-mark-bad' },
] as const;

type TodoItem = {
  key: string;
  count: number;
  tone: 'bad' | 'warn' | 'info';
  title: string;
  sub: string;
  href: string;
};

function plural(count: number, one: string, many: string) {
  return count === 1 ? one : many;
}

function StatusSplit({
  counts,
}: {
  counts: { total: number; active: number; trial: number; grace: number; suspended: number };
}) {
  const shown = STATUS_ROWS.filter((row) => counts[row.key] > 0);
  return (
    <>
      <div className={`plat-split${shown.length ? '' : ' is-empty'}`} role="img" aria-label="Tenants by status">
        {shown.map((row) => (
          <span
            key={row.key}
            className={row.mark}
            style={{ flexGrow: counts[row.key] }}
            title={`${row.label}: ${counts[row.key]}`}
          />
        ))}
      </div>
      <ul className="plat-legend">
        {STATUS_ROWS.map((row) => (
          <li key={row.key}>
            <i className={row.mark} aria-hidden="true" />
            {row.label}
            <b>{counts[row.key]}</b>
            <small>{counts.total ? `${Math.round((counts[row.key] / counts.total) * 100)}%` : '—'}</small>
          </li>
        ))}
      </ul>
    </>
  );
}

function IndustryBars({ rows }: { rows: { label: string; count: number }[] }) {
  if (!rows.length) return <p className="muted">No companies yet.</p>;
  const max = Math.max(1, ...rows.map((row) => row.count));
  return (
    <ul className="plat-bars" aria-label="Tenants by industry">
      {rows.map((row) => (
        <li key={row.label} title={`${row.label}: ${row.count}`}>
          <span>{row.label}</span>
          <b>{row.count}</b>
          <div>
            <span style={{ width: `${(row.count / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function greeting() {
  const hour = new Date().getHours();
  if (hour < 12) return 'Good morning';
  if (hour < 17) return 'Good afternoon';
  return 'Good evening';
}

export default function PlatformConsole() {
  const router = useRouter();
  const [tenants, setTenants] = useState<TenantRow[]>([]);
  const [activity, setActivity] = useState<ActivityRow[]>([]);
  const [summary, setSummary] = useState<PlatformSummary | null>(null);
  const [upcoming, setUpcoming] = useState<UpcomingRow[] | null>(null);
  const [health, setHealth] = useState<HealthBody | null>(null);
  const [healthFailed, setHealthFailed] = useState(false);
  const [quietCount, setQuietCount] = useState(0);
  const [summaryMissing, setSummaryMissing] = useState(false);
  const [error, setError] = useState('');
  const [ready, setReady] = useState(false);
  const [role, setRole] = useState('');
  const [ownerName, setOwnerName] = useState('');
  const [permissions, setPermissions] = useState<Record<string, string[]> | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const me = await getMe();
      if (cancelled) return;
      const role = me.data?.role || '';
      if (!PLATFORM_ROLES.includes(role)) {
        router.replace('/dashboard');
        return;
      }
      setRole(role);
      setOwnerName(String(me.data?.full_name || '').trim().split(/\s+/)[0] || '');
      setPermissions(me.data?.permissions || {});
      const [tenantRes, activityRes, summaryRes, upcomingRes, healthRes, directoryRes] = await Promise.allSettled([
        getPrefetched('/tenants'),
        api('/platform/activity'),
        api('/platform/reports/summary'),
        api('/platform/reports/trials'),
        api('/platform/health'),
        api('/platform/directory'),
      ]);
      if (cancelled) return;
      const problems: string[] = [];
      if (tenantRes.status === 'fulfilled') setTenants((tenantRes.value.data || []).filter(isCustomerCompany));
      else problems.push(tenantRes.reason?.message || 'Companies did not load');
      if (activityRes.status === 'fulfilled') setActivity(activityRes.value.data || []);
      else problems.push(activityRes.reason?.message || 'Platform activity did not load');
      if (summaryRes.status === 'fulfilled') {
        setSummary(summaryRes.value.data || {});
        setSummaryMissing(false);
      } else {
        setSummary(null);
        setSummaryMissing(true);
        problems.push(summaryRes.reason?.message || 'Platform counts did not load');
      }
      // Some staff roles cannot read reports. The panel just stays hidden for them.
      if (upcomingRes.status === 'fulfilled') setUpcoming(upcomingRes.value.data?.rows || []);
      // A failed service answers 503, so a rejected call is itself a warning for the owner.
      if (healthRes.status === 'fulfilled') setHealth(healthRes.value.data || null);
      else setHealthFailed(true);
      if (directoryRes.status === 'fulfilled') {
        setQuietCount((directoryRes.value.data || []).filter(isCustomerCompany).filter(isQuiet).length);
      }
      if (problems.length) setError(problems.join(' '));
      setReady(true);
    })().catch((err) => {
      if (!cancelled) setError(err.message || 'Failed to load platform console');
    });
    return () => {
      cancelled = true;
    };
  }, [router]);

  const counts = useMemo(() => {
    const count = (status: string) => tenants.filter((row) => row.status === status).length;
    return {
      total: tenants.length,
      active: count('active'),
      trial: count('trial'),
      grace: count('grace'),
      suspended: count('suspended'),
    };
  }, [tenants]);

  const tools = useMemo(
    () => platformNavItemsForRole(role, permissions).map(([, href]) => href),
    [role, permissions],
  );

  const companyCount =
    typeof summary?.tenant_count === 'number'
      ? summary.tenant_count
      : summaryMissing && counts.total === 0
        ? null
        : counts.total;
  const openTickets = typeof summary?.open_support_tickets === 'number' ? summary.open_support_tickets : null;
  const canOpenDesk = tools.includes('/platform/support');
  const quickLinks = (
    [
      ['/platform/tenants', 'home', 'Companies'],
      ['/platform/billing', 'cash', 'Billing'],
      ['/platform/email', 'mail', 'Email center'],
      ['/platform/monitor', 'chart', 'Server health'],
      ['/platform/support', 'phone', 'Support desk'],
    ] as const
  ).filter(([href]) => tools.includes(href));
  const newest = [...tenants]
    .filter((row) => row.created_at)
    .sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)))
    .slice(0, 5);
  const paidCount = typeof summary?.paid_invoice_count === 'number' ? summary.paid_invoice_count : null;
  const paidRevenue = Object.entries(summary?.paid_revenue_by_currency || {});
  const activeBilling =
    typeof summary?.active_billing_accounts === 'number' ? summary.active_billing_accounts : null;
  const attention = typeof summary?.attention_count === 'number' ? summary.attention_count : null;

  const industries = useMemo(() => {
    const tally = new Map<string, number>();
    for (const row of tenants) {
      const label = industryLabel(row.industry);
      tally.set(label, (tally.get(label) || 0) + 1);
    }
    return Array.from(tally.entries())
      .map(([label, count]) => ({ label, count }))
      .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
  }, [tenants]);

  const endingSoon = (upcoming || []).filter(
    (row) => row.status !== 'suspended' && row.status !== 'grace' && (row.days_remaining ?? 99) <= 14,
  ).length;

  const todo: TodoItem[] = [];
  if (attention) {
    todo.push({
      key: 'billing',
      count: attention,
      tone: 'bad',
      title: `${plural(attention, 'Company needs', 'Companies need')} billing attention`,
      sub: 'Past due, payment needed, or suspended for billing.',
      href: '/platform/billing?tab=attention',
    });
  }
  if (openTickets && canOpenDesk) {
    todo.push({
      key: 'tickets',
      count: openTickets,
      tone: 'warn',
      title: `Open support ${plural(openTickets, 'ticket', 'tickets')}`,
      sub: 'Waiting on your team or the company.',
      href: '/platform/support',
    });
  }
  if (counts.grace) {
    todo.push({
      key: 'grace',
      count: counts.grace,
      tone: 'warn',
      title: `${plural(counts.grace, 'Company', 'Companies')} in grace period`,
      sub: 'Access ends unless the subscription is renewed.',
      href: '/platform/tenants?status=grace',
    });
  }
  if (endingSoon) {
    todo.push({
      key: 'ending',
      count: endingSoon,
      tone: 'info',
      title: `${plural(endingSoon, 'Trial or renewal', 'Trials and renewals')} ending within 14 days`,
      sub: 'A good moment to contact them.',
      href: '/platform/reports',
    });
  }
  if (quietCount) {
    todo.push({
      key: 'quiet',
      count: quietCount,
      tone: 'info',
      title: `${plural(quietCount, 'Company has', 'Companies have')} gone quiet`,
      sub: `Nobody has signed in for ${QUIET_DAYS} days or more. A call now can save the renewal.`,
      href: '/platform/tenants?status=quiet',
    });
  }
  if (counts.suspended) {
    todo.push({
      key: 'suspended',
      count: counts.suspended,
      tone: 'bad',
      title: `Suspended ${plural(counts.suspended, 'company', 'companies')}`,
      sub: 'Staff cannot sign in until reactivated.',
      href: '/platform/tenants?status=suspended',
    });
  }

  if (!ready && !error) {
    return <PageSkeleton label="Loading platform console…" cards={4} />;
  }

  const firstRevenue = paidRevenue[0];
  const revenueMonths = Object.entries(summary?.paid_revenue_by_month || {});

  // Movement against last month (UTC months, like the charts).
  const nowUtc = new Date();
  const monthKey = (offset: number) => {
    const d = new Date(Date.UTC(nowUtc.getUTCFullYear(), nowUtc.getUTCMonth() - offset, 1));
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
  };
  const joinedIn = (key: string) => tenants.filter((t) => String(t.created_at || '').startsWith(key)).length;
  const joinedNow = joinedIn(monthKey(0));
  const joinedBefore = joinedIn(monthKey(1));
  const companyTrend =
    companyCount == null || companyCount === 0
      ? undefined
      : {
          dir: (joinedNow > joinedBefore ? 'up' : joinedNow < joinedBefore ? 'down' : 'flat') as 'up' | 'down' | 'flat',
          text: `${joinedNow} new this month · ${joinedBefore} last month`,
        };
  const revenueRows = firstRevenue ? (summary?.paid_revenue_by_month?.[firstRevenue[0]] as { month: string; amount: number }[] | undefined) : undefined;
  const revNow = revenueRows?.find((r) => r.month === monthKey(0))?.amount ?? 0;
  const revBefore = revenueRows?.find((r) => r.month === monthKey(1))?.amount ?? 0;
  const revenueTrend =
    firstRevenue && revenueRows
      ? {
          dir: (revNow > revBefore ? 'up' : revNow < revBefore ? 'down' : 'flat') as 'up' | 'down' | 'flat',
          text: `${fmtMoney(firstRevenue[0], revNow)} this month · ${fmtMoney(firstRevenue[0], revBefore)} last month`,
        }
      : undefined;

  return (
    <div className="plat">
      <PageHeader
        className="plat-hero plat-welcome"
        kicker={`Software owner · ${new Date().toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })}`}
        kickerClassName="plat-welcome-kicker"
        title={`${greeting()}${ownerName ? `, ${ownerName}` : ''}`}
        subtitle="How every company on RIBDIGI is doing, and what needs you today."
        subtitleClassName="plat-welcome-sub"
        actions={
          <nav className="plat-welcome-links" aria-label="Quick links">
            {quickLinks.map(([href, icon, label]) => (
              <Link key={href} href={href}>
                <DeskIcon name={icon} size={16} />
                {label}
              </Link>
            ))}
          </nav>
        }
      />

      {error && (
        <p className="login-error" role="alert">
          {error}
        </p>
      )}

      <div className="plat-metrics" aria-label="Platform counts">
        <Metric
          label="Companies"
          icon="home"
          href="/platform/tenants"
          value={companyCount == null ? '—' : companyCount}
          trend={companyTrend}
          note={
            companyCount == null
              ? 'Company count did not load.'
              : companyCount === 0
                ? 'No companies yet.'
                : `${counts.active} active · ${counts.trial} on trial`
          }
        />
        <Metric
          label="Subscriptions paying online"
          icon="chart"
          href="/platform/billing"
          value={activeBilling == null ? '—' : activeBilling}
          note={
            summary == null
              ? 'Billing count did not load.'
              : activeBilling == null
                ? undefined
                : `Active billing ${plural(activeBilling, 'account', 'accounts')}. Plans you assign yourself are not counted.`
          }
        />
        <Metric
          label="Paid revenue (all time)"
          icon="cash"
          href="/platform/billing"
          trend={revenueTrend}
          note={
            summary == null
              ? 'Revenue did not load.'
              : paidRevenue.length === 0
                ? 'No paid subscription invoices yet.'
                : paidCount == null
                  ? undefined
                  : `${paidCount} paid ${plural(paidCount, 'invoice', 'invoices')}`
          }
        >
          <strong className="plat-metric-value is-sm">
            {firstRevenue ? fmtMoney(firstRevenue[0], firstRevenue[1]) : '—'}
          </strong>
          {paidRevenue.slice(1).map(([currency, amount]) => (
            <span key={currency} className="plat-metric-second">
              {fmtMoney(currency, amount)}
            </span>
          ))}
        </Metric>
        <Metric
          label="Open support tickets"
          icon="phone"
          href={canOpenDesk ? '/platform/support' : undefined}
          value={openTickets == null ? '—' : openTickets}
          note={
            openTickets == null
              ? 'Open ticket count did not load.'
              : openTickets === 0
                ? 'No open support tickets.'
                : undefined
          }
        />
      </div>

      <div className="plat-cols">
        <div className="plat-stack">
          <section className="plat-panel" aria-label="Needs attention">
            <div className="plat-panel-head">
              <h2>Needs attention</h2>
            </div>
            {todo.length === 0 ? (
              summary == null ? (
                <p className="muted">Counts did not load, so this list may be incomplete.</p>
              ) : (
                <p className="plat-allclear">Nothing needs you right now.</p>
              )
            ) : (
              <ul className="plat-todo">
                {todo.map((item) => (
                  <li key={item.key}>
                    <Link href={item.href}>
                      <span className={`plat-todo-count is-${item.tone}`}>{item.count}</span>
                      <span className="plat-todo-text">
                        <span className="plat-todo-title">{item.title}</span>
                        <span className="plat-todo-sub">{item.sub}</span>
                      </span>
                      <svg className="plat-todo-go" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M9 6l6 6-6 6" />
                      </svg>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="plat-panel" aria-label="Paid revenue by month">
            <div className="plat-panel-head">
              <h2>Paid revenue by month</h2>
              <Link href="/platform/reports">Reports</Link>
            </div>
            {revenueMonths.length === 0 ? (
              <p className="muted">No paid subscription invoices in the last 12 months.</p>
            ) : (
              <div className={revenueMonths.length > 1 ? 'plat-cols-even' : undefined}>
                {revenueMonths.map(([currency, months]) => (
                  <div key={currency}>
                    {revenueMonths.length > 1 ? <p className="plat-months-title">{currency}</p> : null}
                    <MonthBars
                      label={`Paid revenue in ${currency}`}
                      rows={months.map((row) => ({ month: row.month, value: row.amount }))}
                      format={(value) => fmtMoney(currency, value)}
                    />
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="plat-panel" aria-label="Platform activity">
            <div className="plat-panel-head">
              <h2>Platform activity</h2>
            </div>
            <p className="plat-panel-sub">
              Tenant creation, industry and package changes, administrator password resets, and staff
              account changes. Store stock, orders, POS, and payments are not listed here.
            </p>
            {activity.length === 0 ? (
              <p className="muted">No platform events yet.</p>
            ) : (
              <ol className="plat-feed">
                {activity.map((event) => (
                  <li key={event.id}>
                    <span>{event.summary || `${event.module || ''} ${event.action || ''}`}</span>
                    <time dateTime={event.created_at} title={fmtDate(event.created_at)}>
                      {timeAgo(event.created_at)}
                    </time>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>

        <div className="plat-stack">
          {health || healthFailed ? (
            <section className="plat-panel" aria-label="System health">
              <div className="plat-panel-head">
                <h2>System health</h2>
                {health ? (
                  <Tag tone={healthTone(health.status)}>{healthLabel(health.status)}</Tag>
                ) : (
                  <Tag tone="bad">Needs checking</Tag>
                )}
              </div>
              {health?.checks ? (
                <ul className="plat-checks">
                  {Object.entries(health.checks).map(([name, check]) => (
                    <li key={name}>
                      <span>{CHECK_NAMES[name] || name}</span>
                      <Tag tone={healthTone(check?.status)}>{healthLabel(check?.status)}</Tag>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">
                  A required service is down, or the health check could not run. Check the server now.
                </p>
              )}
            </section>
          ) : null}
          {newest.length > 0 ? (
            <section className="plat-panel" aria-label="Newest companies">
              <div className="plat-panel-head">
                <h2>Newest companies</h2>
                <Link href="/platform/tenants">View all</Link>
              </div>
              <ul className="plat-upcoming">
                {newest.map((row) => (
                  <li key={row.id}>
                    <span title={row.company_name}>
                      {row.company_name}
                      <small className="plat-small">
                        {industryLabel(row.industry)} · joined {timeAgo(row.created_at)}
                      </small>
                    </span>
                    <TenantStatus status={row.status} />
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
          <section className="plat-panel">
            <div className="plat-panel-head">
              <h2>Tenants by status</h2>
              <Link href="/platform/tenants">View all</Link>
            </div>
            <StatusSplit counts={counts} />
          </section>
          <section className="plat-panel">
            <div className="plat-panel-head">
              <h2>Tenants by industry</h2>
            </div>
            <IndustryBars rows={industries} />
          </section>
          {upcoming && upcoming.length > 0 ? (
            <section className="plat-panel">
              <div className="plat-panel-head">
                <h2>Coming up</h2>
                <Link href="/platform/reports">All renewals</Link>
              </div>
              <ul className="plat-upcoming">
                {upcoming.slice(0, 5).map((row) => (
                  <li key={`${row.tenant_id}-${row.kind}`}>
                    <span title={row.company_name}>{row.company_name}</span>
                    <Tag tone={(row.days_remaining ?? 0) < 0 ? 'bad' : (row.days_remaining ?? 0) <= 7 ? 'warn' : 'none'}>
                      {daysLeft(row.days_remaining)}
                    </Tag>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      </div>
    </div>
  );
}
