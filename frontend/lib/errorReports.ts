/**
 * Sends what this device saw go wrong to the company's error log.
 *
 * Kept on the device until the server takes it, so a lost connection is logged once it returns.
 * Everything here is best effort and silent: reporting a failure must never raise another one.
 */
import type { FailureEvent } from './errorAlerts';

export type Report = FailureEvent & { device_id?: string };
type Row = { tenant: string; report: Report };
type Store = Pick<Storage, 'getItem' | 'setItem'>;

export const QUEUE_KEY = 'ribdigi.errorReports.v1';
export const QUEUE_LIMIT = 30;
export const BATCH = 20;
export const REPEAT_QUIET_MS = 60_000;

export type ReporterDeps = {
  store: () => Store | null;
  /** The signed-in company, or '' when nobody is signed in. */
  tenant: () => string;
  /** Resolves to the HTTP status; rejects when no answer came back. */
  send: (reports: Report[]) => Promise<number>;
  deviceId?: () => string;
  now?: () => number;
};

const cut = (value: string | undefined, size: number) => (value || '').slice(0, size);

export function createReporter(deps: ReporterDeps) {
  const seen = new Map<string, number>();
  let sending = false;
  const now = deps.now || Date.now;

  function read(): Row[] {
    try {
      const rows = JSON.parse(deps.store()?.getItem(QUEUE_KEY) || '[]');
      return Array.isArray(rows) ? rows : [];
    } catch {
      return [];
    }
  }

  function write(rows: Row[]) {
    try {
      deps.store()?.setItem(QUEUE_KEY, JSON.stringify(rows.slice(-QUEUE_LIMIT)));
    } catch {
      /* storage full or blocked: the report is lost, the work is not */
    }
  }

  function add(event: FailureEvent): boolean {
    const tenant = deps.tenant();
    if (!tenant) return false;
    // Query strings can carry searches and tokens; they never leave the screen.
    const path = cut((event.path || '').split('?')[0], 600);
    const signature = [event.kind, event.method, path, event.status_code, event.title].join('|');
    const last = seen.get(signature);
    if (last !== undefined && now() - last < REPEAT_QUIET_MS) return false;
    seen.set(signature, now());
    const report: Report = {
      kind: event.kind,
      severity: event.severity,
      title: cut(event.title, 120) || 'ERROR',
      message: cut(event.message, 600),
      path,
    };
    if (event.method) report.method = event.method;
    if (event.status_code) report.status_code = event.status_code;
    if (event.error_code) report.error_code = cut(event.error_code, 80);
    if (event.reference && /^[A-Za-z0-9._:-]{4,64}$/.test(event.reference)) report.reference = event.reference;
    const device = deps.deviceId?.();
    if (device) report.device_id = cut(device, 64);
    write([...read(), { tenant, report }]);
    return true;
  }

  async function flush(): Promise<void> {
    const tenant = deps.tenant();
    if (sending || !tenant) return;
    const batch = read().filter((row) => row.tenant === tenant).slice(0, BATCH);
    if (!batch.length) return;
    sending = true;
    try {
      const status = await deps.send(batch.map((row) => row.report));
      // Keep them for later unless the server took them, or will never take them.
      if (status < 300 || status === 400 || status === 422) {
        const sent = new Set(batch.map((row) => JSON.stringify(row)));
        write(read().filter((row) => !sent.has(JSON.stringify(row))));
      }
    } catch {
      /* no answer: try again later */
    } finally {
      sending = false;
    }
  }

  return { add, flush, pending: () => read().length };
}
