'use client';

// Inside Ribdigi ERP Desktop only: gives the desktop's background sync the signed-in person's current access
// token so queued sales keep going out while the till window is closed. Nothing is stored: the desktop keeps it
// in memory, and it is withdrawn on sign-out. In a normal browser this renders nothing and does nothing.
import { useEffect } from 'react';
import { api } from '../lib/api';
import { getAccessTokenSync } from '../lib/authStorage';
import { desktopSync } from '../lib/desktop';
import { isTillLocked, tillOperatorToken } from '../lib/posLock';

const PUSH_MS = 15_000;

export default function DesktopSyncBridge() {
  useEffect(() => {
    const sync = desktopSync();
    if (!sync) return undefined;
    let stopped = false;
    let ids: { tenantId: string; userId: string } | null = null;
    let lastMeAt = 0;

    async function push(forceFresh = false) {
      if (stopped || !sync) return;
      try {
        // A cheap signed-in call keeps the access token fresh (the API layer renews it when needed).
        if (forceFresh || !ids || Date.now() - lastMeAt > 5 * 60_000) {
          const me = (await api('/me', { errorDialog: false })) as { data?: { id?: string; tenant_id?: string } };
          lastMeAt = Date.now();
          const userId = String(me?.data?.id || '');
          const tenantId = String(me?.data?.tenant_id || '');
          ids = userId && tenantId ? { tenantId, userId } : null;
        }
        const token = getAccessTokenSync();
        if (!token || !ids) {
          await sync.syncSetAuth(null);
          return;
        }
        await sync.syncSetAuth({
          accessToken: token,
          tenantId: ids.tenantId,
          userId: ids.userId,
          operatorToken: tillOperatorToken(),
          tillLocked: isTillLocked(),
        });
        const status = await sync.syncStatus();
        if (status?.ok && status.status?.state === 'signin_required') {
          lastMeAt = 0; // the token was refused: renew it on the next round instead of waiting five minutes
        }
      } catch {
        /* the next round tries again; sales stay safe on the device */
      }
    }

    void push(true);
    const timer = setInterval(() => void push(), PUSH_MS);
    const onOnline = () => {
      void push();
      void sync.syncKick().catch(() => undefined);
    };
    window.addEventListener('online', onOnline);
    return () => {
      stopped = true;
      clearInterval(timer);
      window.removeEventListener('online', onOnline);
    };
  }, []);
  return null;
}
