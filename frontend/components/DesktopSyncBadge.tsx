'use client';

// Inside Ribdigi ERP Desktop only: a small status note for sales stored on this PC that the server does not have yet.
// It appears only when something is waiting or needs a person's decision, and says exactly that. In a normal browser it
// renders nothing. It never claims a sale is sent unless the desktop reports it as synced.
import { useCallback, useEffect, useState } from 'react';
import { desktopSync, type DesktopSyncStatus } from '../lib/desktop';
import { syncBadgeText } from '../lib/desktopSyncText';

const POLL_MS = 10_000;

export default function DesktopSyncBadge() {
  const [status, setStatus] = useState<DesktopSyncStatus | null>(null);

  const read = useCallback(async () => {
    const sync = desktopSync();
    if (!sync) return;
    try {
      const r = await sync.syncStatus();
      setStatus(r?.ok && r.status ? r.status : null);
    } catch {
      /* the next poll tries again */
    }
  }, []);

  useEffect(() => {
    if (!desktopSync()) return undefined;
    void read();
    const t = setInterval(() => void read(), POLL_MS);
    return () => clearInterval(t);
  }, [read]);

  const msg = syncBadgeText(status);
  if (!msg) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      aria-label="Sales waiting to be sent"
      style={{
        position: 'fixed',
        left: 12,
        bottom: 12,
        zIndex: 60,
        maxWidth: 360,
        padding: '8px 12px',
        borderRadius: 10,
        fontSize: 13,
        lineHeight: 1.35,
        background: 'var(--surface, #fff)',
        color: 'var(--ink, #10211B)',
        border: `1px solid ${msg.tone === 'attention' ? '#B45309' : 'var(--line, #D4E5C4)'}`,
        boxShadow: '0 2px 10px rgba(0,0,0,.15)',
        display: 'flex',
        gap: 10,
        alignItems: 'center',
      }}
    >
      <span>{msg.text}</span>
      {status && status.pending > 0 && status.state !== 'running' ? (
        <button
          type="button"
          aria-label="Send waiting sales now"
          className="btn"
          onClick={() => {
            void desktopSync()?.syncKick().then(read).catch(() => undefined);
          }}
        >
          Send now
        </button>
      ) : null}
    </div>
  );
}
