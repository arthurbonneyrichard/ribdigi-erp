'use client';

/** Draws the pop-ups, bars and short notes raised through lib/errorAlerts. Mounted once per screen tree. */

import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch, unreachableApiMessage } from '../lib/api';
import { getAccessTokenSync } from '../lib/authStorage';
import { probeApi } from '../lib/connectivity';
import {
  CONNECTION_KEY,
  alertState,
  connectionLost,
  connectionRestored,
  dismissNotice,
  isConnectionDown,
  leaveScreen,
  raiseNotice,
  sessionEndNotice,
  setFailureRecorder,
  subscribeAlerts,
  type AlertState,
  type Notice,
} from '../lib/errorAlerts';
import { createReporter } from '../lib/errorReports';
import { hydrateDeviceId } from '../lib/posOffline';
import './error-center.css';

let deviceId = '';
const reporter = createReporter({
  store: () => (typeof localStorage === 'undefined' ? null : localStorage),
  tenant: () => (typeof window !== 'undefined' && getAccessTokenSync() ? localStorage.getItem('tenant') || '' : ''),
  deviceId: () => deviceId,
  send: async (reports) =>
    (await apiFetch('/error-reports', { method: 'POST', body: JSON.stringify({ reports }), errorDialog: false })).status,
});
const sendReports = () => {
  if (!isConnectionDown()) void reporter.flush();
};

const ICON: Record<Notice['severity'], string> = { critical: '!', error: '!', warning: '!', info: 'i', success: '✓' };

export default function ErrorCenter() {
  const [state, setState] = useState<AlertState>(alertState);
  const [checking, setChecking] = useState(false);
  const [stillDown, setStillDown] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const current = state.dialogs[0];
  const currentKey = current?.key;

  useEffect(() => subscribeAlerts(setState), []);

  useEffect(() => {
    void hydrateDeviceId()
      .then((id) => {
        deviceId = id || '';
      })
      .catch(() => undefined);
    let soon = 0;
    setFailureRecorder((event) => {
      if (!reporter.add(event)) return;
      window.clearTimeout(soon);
      soon = window.setTimeout(sendReports, 1500);
    });
    const timer = window.setInterval(sendReports, 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const pathname = usePathname();
  const lastPath = useRef(pathname);
  useEffect(() => {
    if (lastPath.current === pathname) return;
    lastPath.current = pathname;
    leaveScreen();
  }, [pathname]);

  const check = useCallback(async () => {
    const phase = await probeApi();
    if (phase === 'online') connectionRestored();
    return phase;
  }, []);

  useEffect(() => {
    // "offline" from the browser only means no internet; a shop server may still answer.
    const gone = async () => {
      const phase = await check();
      if (phase !== 'online') connectionLost(phase === 'offline' ? 'offline' : 'unreachable', unreachableApiMessage());
    };
    const back = () => {
      if (isConnectionDown()) void check();
    };
    window.addEventListener('offline', gone);
    window.addEventListener('online', back);
    const timer = window.setInterval(back, 10_000);
    return () => {
      window.removeEventListener('offline', gone);
      window.removeEventListener('online', back);
      window.clearInterval(timer);
    };
  }, [check]);

  useEffect(() => {
    const url = new URL(window.location.href);
    const notice = sessionEndNotice(url.searchParams.get('reason'));
    if (!notice) return;
    raiseNotice(notice);
    url.searchParams.delete('reason');
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
  }, []);

  useEffect(() => {
    if (!state.toasts.length) return;
    const key = state.toasts[0].key;
    const timer = window.setTimeout(() => dismissNotice(key), 6000);
    return () => window.clearTimeout(timer);
  }, [state.toasts]);

  useEffect(() => {
    if (!currentKey) return;
    setStillDown(false);
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    panel.current?.querySelector<HTMLElement>('[data-primary]')?.focus();
    // Capture on window so Escape and Tab never reach a form dialog open behind this one.
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        dismissNotice(currentKey);
        return;
      }
      if (e.key !== 'Tab' || !panel.current) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const buttons = Array.from(panel.current.querySelectorAll<HTMLElement>('button:not([disabled])'));
      if (!buttons.length) return;
      const at = buttons.indexOf(document.activeElement as HTMLElement);
      buttons[(at + (e.shiftKey ? -1 : 1) + buttons.length) % buttons.length].focus();
    };
    window.addEventListener('keydown', onKey, true);
    return () => {
      window.removeEventListener('keydown', onKey, true);
      before?.focus?.();
    };
  }, [currentKey]);

  async function retry() {
    setChecking(true);
    setStillDown(false);
    const phase = await check();
    setChecking(false);
    if (phase !== 'online') setStillDown(true);
  }

  const waiting = state.dialogs.length - 1;

  return (
    <>
      {state.banners.length ? (
        <div className="errc-banners">
          {state.banners.map((n) => (
            <div key={n.key} className={`errc-banner is-${n.severity}`} role="status">
              <span>
                <strong>{n.title}</strong> {n.operation ? `${n.operation}: ` : ''}
                {n.message}
              </span>
              {n.key === CONNECTION_KEY ? (
                <button type="button" onClick={() => void retry()} disabled={checking} aria-label="Retry connection from notice bar">
                  {checking ? 'Checking…' : 'Retry'}
                </button>
              ) : (
                <button type="button" onClick={() => dismissNotice(n.key)} aria-label={`Dismiss notice ${n.title}`}>
                  Dismiss
                </button>
              )}
            </div>
          ))}
        </div>
      ) : null}

      {state.toasts.length ? (
        <div className="errc-toasts" role="status" aria-live="polite">
          {state.toasts.map((n) => (
            <div key={n.key} className={`errc-toast is-${n.severity}`}>
              <strong>{n.title}</strong>
              <span>{n.message}</span>
              <button type="button" onClick={() => dismissNotice(n.key)} aria-label={`Close notice ${n.title}`}>
                Close
              </button>
            </div>
          ))}
        </div>
      ) : null}

      {current ? (
        <div className="errc-root">
          <div ref={panel} className={`errc-dialog is-${current.severity}`} role="alertdialog" aria-modal="true" aria-labelledby="errc-title" aria-describedby="errc-body">
            <div className="errc-head">
              <span className="errc-icon" aria-hidden>
                {ICON[current.severity]}
              </span>
              <div>
                <h2 id="errc-title">{current.title}</h2>
                {current.operation ? <p className="errc-op">{current.operation}</p> : null}
              </div>
            </div>
            <div id="errc-body" className="errc-body">
              <p>{current.message}</p>
              {current.saved ? <p className="errc-saved">{current.saved}</p> : null}
              {current.advice ? (
                <p>
                  <strong>What to do:</strong> {current.advice}
                </p>
              ) : null}
              {current.reference ? <p className="errc-ref">Reference: {current.reference}</p> : null}
              {stillDown ? (
                <p className="errc-saved" role="status">
                  Still no connection.
                </p>
              ) : null}
              {waiting > 0 ? (
                <p className="errc-ref">
                  {waiting} more {waiting === 1 ? 'notice' : 'notices'} after this one.
                </p>
              ) : null}
            </div>
            <div className="errc-foot">
              {current.actions?.includes('reload') ? (
                <button type="button" onClick={() => window.location.reload()} aria-label="Reload page">
                  Reload page
                </button>
              ) : null}
              {current.actions?.includes('retry-connection') ? (
                <>
                  <button type="button" onClick={() => dismissNotice(current.key)} aria-label="Dismiss alert">
                    Dismiss
                  </button>
                  <button type="button" data-primary className="errc-primary" onClick={() => void retry()} disabled={checking} aria-label="Retry connection">
                    {checking ? 'Checking…' : 'Retry connection'}
                  </button>
                </>
              ) : (
                <button type="button" data-primary className="errc-primary" onClick={() => dismissNotice(current.key)} aria-label="Acknowledge alert">
                  OK
                </button>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
