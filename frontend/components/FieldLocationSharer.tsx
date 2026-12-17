'use client';

/**
 * Field marketer live location, phone side. Positions are read only when all of these are true: the
 * company allows sharing, the marketer accepted the notice and switched sharing on, they are checked
 * in, and it is inside working hours. The banner is on screen the whole time it is happening, with a
 * button to stop. The server refuses anything else.
 *
 * Honest limit: a web page cannot read the location when the screen is locked or the app is closed.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import { clock, errorText, fixFrom, type Fix } from '../lib/field';

export type Sharing = {
  allowed: boolean;
  notice: string;
  notice_accepted: boolean;
  consented: boolean;
  on_duty: boolean;
  within_hours: boolean;
  active: boolean;
  reason: string | null;
  last_at: string | null;
  work_start: string;
  work_end: string;
};

const SEND_EVERY_MS = 60_000;
const MIN_GAP_MS = 20_000;
const MOVE_DEGREES = 0.0006; // roughly 60 metres

export default function FieldLocationSharer({ sharing, onChange }: { sharing: Sharing | null; onChange: () => void }) {
  const [note, setNote] = useState('');
  const [denied, setDenied] = useState(false);
  const [sentAt, setSentAt] = useState('');
  const [busy, setBusy] = useState(false);
  // Held in memory only: positions that could not be sent are never written to the phone's storage.
  const queue = useRef<Fix[]>([]);
  const last = useRef<{ at: number; fix: Fix | null }>({ at: 0, fix: null });
  const sending = useRef(false);
  const changed = useRef(onChange);
  changed.current = onChange;

  const flush = useCallback(async () => {
    if (sending.current || !queue.current.length) return;
    sending.current = true;
    const batch = queue.current.slice(0, 50);
    try {
      const res = await api('/field/pings', { method: 'POST', body: JSON.stringify({ points: batch }) });
      queue.current = queue.current.slice(batch.length);
      setNote('');
      if (res?.data?.accepted) setSentAt(new Date().toISOString());
      if (res?.data && !res.data.sharing) {
        queue.current = [];
        changed.current();
      }
    } catch (err) {
      queue.current = queue.current.slice(-50);
      setNote(errorText(err, 'No signal. Positions are sent when you are back online.'));
    } finally {
      sending.current = false;
    }
  }, []);

  const active = Boolean(sharing?.active);

  useEffect(() => {
    if (!active) {
      queue.current = [];
      return;
    }
    if (!('geolocation' in navigator)) {
      setNote('This phone or browser cannot share its location.');
      return;
    }
    let wake: { release: () => Promise<void> } | null = null;
    const keepAwake = async () => {
      try {
        const nav = navigator as Navigator & { wakeLock?: { request: (t: 'screen') => Promise<{ release: () => Promise<void> }> } };
        if (nav.wakeLock && document.visibilityState === 'visible') wake = await nav.wakeLock.request('screen');
      } catch {
        /* the phone may refuse; sharing still works while the screen is on */
      }
    };
    void keepAwake();
    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        void keepAwake();
        changed.current();
        void flush();
      }
    };
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('online', onVisible);
    const watch = navigator.geolocation.watchPosition(
      (pos) => {
        setDenied(false);
        const fix = fixFrom(pos);
        const now = Date.now();
        const prev = last.current;
        const moved = prev.fix
          ? Math.abs(prev.fix.latitude - fix.latitude) + Math.abs(prev.fix.longitude - fix.longitude) > MOVE_DEGREES
          : true;
        if (!(now - prev.at >= SEND_EVERY_MS || (moved && now - prev.at >= MIN_GAP_MS))) return;
        last.current = { at: now, fix };
        queue.current.push(fix);
        void flush();
      },
      (err) => {
        if (err.code === err.PERMISSION_DENIED) setDenied(true);
        else setNote('Waiting for a location signal…');
      },
      { enableHighAccuracy: true, maximumAge: 15_000, timeout: 30_000 },
    );
    const retry = window.setInterval(() => void flush(), 45_000);
    // Working hours can end while the page is open: ask the server again so the watch stops.
    const recheck = window.setInterval(() => changed.current(), 60_000);
    return () => {
      navigator.geolocation.clearWatch(watch);
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('online', onVisible);
      window.clearInterval(retry);
      window.clearInterval(recheck);
      void wake?.release().catch(() => undefined);
    };
  }, [active, flush]);

  async function stop() {
    setBusy(true);
    try {
      await api('/field/sharing', { method: 'POST', body: JSON.stringify({ enabled: false }) });
      queue.current = [];
      onChange();
    } catch (err) {
      setNote(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (!sharing?.active) return null;

  return (
    <div className="fm-sharing" role="status" aria-label="Your location is being shared">
      <span className="fm-sharing-dot" aria-hidden="true" />
      <span>
        <strong>Your location is being shared.</strong> Until you check out, stop, or {sharing.work_end}. Keep this page
        open.{sentAt ? ` Last sent ${clock(sentAt)}.` : ''}
        {denied ? <strong role="alert"> Allow location for this site in your browser settings.</strong> : null}
        {note ? <small> {note}</small> : null}
      </span>
      <button type="button" disabled={busy} onClick={stop}>
        Stop sharing
      </button>
    </div>
  );
}
