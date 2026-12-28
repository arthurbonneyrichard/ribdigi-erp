'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';

type Step = {
  id: string;
  title: string;
  description: string;
  href: string;
  completed: boolean;
  auto_completed: boolean;
  skipped: boolean;
};

type Checklist = {
  steps: Step[];
  completed_count: number;
  total_count: number;
  progress_pct: number;
  dismissed: boolean;
  dismissible: boolean;
  visible: boolean;
  dismiss_threshold_pct: number;
};

const EXPANDED_KEY = 'ribdigi.onboarding.expanded';

export default function OnboardingChecklist({
  canManage,
}: {
  canManage: boolean;
}) {
  const [data, setData] = useState<Checklist | null>(null);
  const pathname = usePathname() || '';
  // Each industry's home page, where a dismissed checklist can be brought back.
  const onDashboard = pathname.startsWith('/dashboard') || pathname === '/restaurant' || pathname === '/hotel';
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    let saved: string | null = null;
    try {
      saved = localStorage.getItem(EXPANDED_KEY);
    } catch {
      /* private window: fall back to the page default */
    }
    // Closed unless this person opened it: the full list pushed every page below the fold.
    setExpanded(saved === '1');
  }, []);

  function toggleExpanded() {
    setExpanded((v) => {
      try {
        localStorage.setItem(EXPANDED_KEY, v ? '0' : '1');
      } catch {
        /* ignore */
      }
      return !v;
    });
  }

  const load = useCallback(async () => {
    try {
      const r = await api('/onboarding/checklist');
      setData(r.data || null);
      setError('');
    } catch (err: any) {
      // Hide quietly for roles without access or transient errors.
      setData(null);
      setError(err?.message || '');
    }
  }, []);

  useEffect(() => {
    load().catch(() => undefined);
    const onRefresh = () => {
      load().catch(() => undefined);
    };
    window.addEventListener('ribdigi-onboarding-refresh', onRefresh);
    return () => window.removeEventListener('ribdigi-onboarding-refresh', onRefresh);
  }, [load, pathname]);

  async function run(path: string) {
    setBusy(true);
    setError('');
    try {
      const r = await api(path, { method: 'POST', body: '{}' });
      setData(r.data || null);
    } catch (err: any) {
      setError(err.message || 'Action failed');
    } finally {
      setBusy(false);
    }
  }

  if (!data) return null;

  const pct = Math.max(0, Math.min(100, Number(data.progress_pct) || 0));

  if (!data.visible) {
    // A dismissed checklist is offered again on the dashboard only, not above every page.
    if (!(canManage && data.dismissed && pct < 100) || !onDashboard) return null;
    return (
      <div
        className="card no-print"
        style={{
          marginBottom: 16,
          display: 'flex',
          gap: 10,
          flexWrap: 'wrap',
          alignItems: 'center',
        }}
        data-testid="onboarding-checklist-restore"
      >
        <span className="muted" style={{ flex: 1, minWidth: 160 }}>
          Getting started: {pct}% done.
        </span>
        <button
          type="button"
          disabled={busy}
          onClick={() => run('/onboarding/checklist/restore')}
          aria-label="Restore onboarding checklist"
        >
          Show steps
        </button>
        {error && <p style={{ color: 'var(--danger)', margin: 0, width: '100%' }}>{error}</p>}
      </div>
    );
  }

  const nextStep = data.steps.find((step) => !step.completed && !step.skipped);

  return (
    <div
      className={`card no-print onboard${expanded ? ' is-open' : ''}`}
      data-testid="onboarding-checklist"
    >
      <div className="onboard-head">
        <strong className="onboard-title">Getting started</strong>
        <span className="muted onboard-count">
          {data.completed_count} of {data.total_count} done
        </span>
        {nextStep && !expanded ? (
          <Link href={nextStep.href} className="onboard-next">
            Next: {nextStep.title} <span aria-hidden="true">→</span>
          </Link>
        ) : null}
        <button
          type="button"
          onClick={toggleExpanded}
          disabled={busy}
          aria-label={expanded ? 'Collapse onboarding checklist' : 'Expand onboarding checklist'}
        >
          {expanded ? 'Hide steps' : 'All steps'}
        </button>
        {canManage && data.dismissible && (
          <button
            type="button"
            onClick={() => run('/onboarding/checklist/dismiss')}
            disabled={busy}
            aria-label="Dismiss onboarding checklist"
          >
            Dismiss
          </button>
        )}
      </div>
      <div
        className="onboard-track"
        style={{
          borderRadius: 999,
          background: 'var(--line, #D4E5C4)',
          overflow: 'hidden',
        }}
        aria-label={`Onboarding progress ${pct} percent`}
      >
        <div
          style={{
            width: `${pct}%`,
            height: '100%',
            background: 'var(--brand, #4AB012)',
            transition: 'width 200ms ease',
          }}
        />
      </div>
      {error && <p style={{ color: 'var(--danger)', margin: 0 }}>{error}</p>}
      {expanded && (
        <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: 8 }}>
          {data.steps.map((step) => (
            <li
              key={step.id}
              style={{
                display: 'flex',
                gap: 10,
                flexWrap: 'wrap',
                alignItems: 'center',
                padding: '8px 0',
                borderTop: '1px solid var(--line, #D4E5C4)',
              }}
            >
              <span aria-hidden style={{ width: 18, textAlign: 'center' }}>
                {step.completed ? '✓' : '○'}
              </span>
              <div style={{ flex: 1, minWidth: 180 }}>
                <div>
                  <Link href={step.href} style={{ fontWeight: 600 }}>
                    {step.title}
                  </Link>
                  {step.skipped ? (
                    <span className="muted"> · skipped</span>
                  ) : step.auto_completed ? (
                    <span className="muted"> · done</span>
                  ) : null}
                </div>
                <div className="muted" style={{ fontSize: 13 }}>
                  {step.description}
                </div>
              </div>
              {canManage && !step.auto_completed && (
                <button
                  type="button"
                  disabled={busy}
                  aria-label={
                    step.skipped
                      ? `Onboarding unskip ${step.id}`
                      : `Onboarding skip ${step.id}`
                  }
                  onClick={() =>
                    run(
                      step.skipped
                        ? `/onboarding/checklist/steps/${step.id}/unskip`
                        : `/onboarding/checklist/steps/${step.id}/skip`,
                    )
                  }
                >
                  {step.skipped ? 'Undo skip' : 'Skip'}
                </button>
              )}
              {!step.completed && (
                <Link href={step.href}>
                  <button type="button" aria-label={`Open onboarding step ${step.id}`}>
                    Open
                  </button>
                </Link>
              )}
            </li>
          ))}
        </ul>
      )}
      {expanded && canManage && !data.dismissible && (
        <p className="muted" style={{ margin: 0, fontSize: 12 }}>
          Dismiss available after {data.dismiss_threshold_pct}% complete (skip counts).
        </p>
      )}
    </div>
  );
}
