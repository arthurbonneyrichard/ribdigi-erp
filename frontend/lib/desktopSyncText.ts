import type { DesktopSyncStatus } from './desktop';

/** What to tell the person. Returns null when there is nothing to say. Exported for tests. */
export function syncBadgeText(s: DesktopSyncStatus | null): { text: string; tone: 'wait' | 'attention' } | null {
  if (!s) return null;
  const n = (c: number, one: string, many: string) => `${c} ${c === 1 ? one : many}`;
  if (s.needs_attention > 0) {
    return {
      tone: 'attention',
      text: `${n(s.needs_attention, 'sale needs', 'sales need')} your decision in the web screen. It is kept safely on this PC.`,
    };
  }
  if (s.pending <= 0) return null;
  const waiting = n(s.pending, 'sale is', 'sales are');
  switch (s.state) {
    case 'signin_required':
      return { tone: 'wait', text: `${waiting} waiting on this PC. Sign in to send ${s.pending === 1 ? 'it' : 'them'}.` };
    case 'till_locked':
      return { tone: 'wait', text: `${waiting} waiting on this PC. Unlock the till to send ${s.pending === 1 ? 'it' : 'them'}.` };
    case 'offline':
      return { tone: 'wait', text: `${waiting} waiting on this PC. It will send when the internet is back.` };
    case 'error':
      return { tone: 'wait', text: `${waiting} waiting on this PC. The last try did not work; it will try again.` };
    case 'running':
      return { tone: 'wait', text: `Sending ${n(s.pending, 'sale', 'sales')}…` };
    default:
      return { tone: 'wait', text: `${waiting} waiting on this PC to be sent.` };
  }
}
