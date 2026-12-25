/**
 * Background sync: sends sales saved on this PC to the server, from the main process, so it carries on while the
 * point-of-sale window is closed or being restarted. It talks to the same HTTP API the web app uses, through the
 * app's own address, and sends the same body with the same `client_request_id`, so the server's idempotency makes
 * a repeat harmless. The server stays the authority on prices, totals and permissions.
 *
 * Credentials: the engine keeps NO refresh token. The signed-in page hands over its current access token (and the
 * till operator token) and they live in memory only. Without them the engine waits; nothing is lost. The server
 * ends every session of a user when an already-rotated refresh token is replayed, so two holders of one refresh
 * token (the web app and this engine) would sign the user out. Never persist one here.
 */
import type { OfflineStore } from '../storage/database';
import type { SaleRecord } from '../storage/validate';

export type SyncAuth = {
  accessToken: string;
  tenantId: string;
  userId: string;
  operatorToken: string | null;
  tillLocked: boolean;
};

export type SyncState = 'idle' | 'running' | 'signin_required' | 'till_locked' | 'offline' | 'error';

export type SyncStatus = {
  state: SyncState;
  pending: number;
  needs_attention: number;
  synced: number;
  last_sync_at: string | null;
  last_error: string | null;
  next_retry_at: string | null;
};

export type RunResult = { sent: number; synced: number; retrying: number; needsAttention: number; stoppedFor: SyncState | null };

type Deps = {
  store: () => OfflineStore | null;
  baseUrl: string;
  extraHeaders?: Record<string, string>;
  fetchFn?: typeof fetch;
  now?: () => Date;
  isOnline?: () => boolean;
  log?: (level: 'info' | 'warn' | 'error', message: string) => void;
  timeoutMs?: number;
};

const MAX_BACKOFF_MS = 60 * 60 * 1000;
/** Same curve as the web app's queue. */
export function backoffMs(retryCount: number): number {
  return Math.min(MAX_BACKOFF_MS, 2000 * 2 ** Math.min(Math.max(0, retryCount), 11));
}

export function requestBody(rec: SaleRecord & Record<string, unknown>): Record<string, unknown> {
  if (rec.kind === 'quote') {
    const quote: Record<string, unknown> = { ...rec.payload, client_request_id: rec.client_request_id };
    delete quote.total;
    return quote;
  }
  const body: Record<string, unknown> = {
    ...rec.payload,
    offline_sync: true,
    offline_created_at: rec.created_at,
    device_id: rec.device_id,
    client_request_id: rec.client_request_id,
    local_receipt_number: rec.local_receipt_number,
  };
  if (rec.grant_id) body.offline_grant_id = rec.grant_id;
  else delete body.offline_grant_id;
  if (rec.resolution_event_id) body.resolution_event_id = rec.resolution_event_id;
  delete body.total;
  return body;
}

function detailOf(body: unknown): Record<string, unknown> {
  if (body && typeof body === 'object') {
    const d = (body as { detail?: unknown }).detail;
    if (d && typeof d === 'object' && !Array.isArray(d)) return d as Record<string, unknown>;
    if (typeof d === 'string') return { message: d };
    if (Array.isArray(d)) return { message: 'The server could not accept this sale as sent' };
  }
  return {};
}

export class SyncEngine {
  private auth: SyncAuth | null = null;
  private running: Promise<RunResult> | null = null;
  private timer: NodeJS.Timeout | null = null;
  private kickTimer: NodeJS.Timeout | null = null;
  private state: SyncState = 'idle';
  private lastSyncAt: string | null = null;
  private lastError: string | null = null;
  private nextRetryAt: string | null = null;

  constructor(private readonly deps: Deps) {}

  private now(): Date {
    return (this.deps.now ?? (() => new Date()))();
  }

  private log(level: 'info' | 'warn' | 'error', message: string): void {
    this.deps.log?.(level, message);
  }

  setAuth(auth: SyncAuth | null): void {
    const was = this.auth;
    this.auth = auth;
    if (!auth) {
      if (this.state !== 'running') this.state = 'signin_required';
      return;
    }
    if (!was || was.userId !== auth.userId || was.tenantId !== auth.tenantId || this.state === 'signin_required') this.kick();
  }

  status(): SyncStatus {
    const store = this.deps.store();
    let counts: Record<string, number> = {};
    try {
      counts = store ? store.counts() : {};
    } catch {
      /* a closing database must not break a status read */
    }
    return {
      state: this.auth ? this.state : this.state === 'running' ? 'running' : 'signin_required',
      pending: (counts.pending ?? 0) + (counts.syncing ?? 0),
      needs_attention: counts.needs_attention ?? 0,
      synced: counts.synced ?? 0,
      last_sync_at: this.lastSyncAt,
      last_error: this.lastError,
      next_retry_at: this.nextRetryAt,
    };
  }

  /** Run soon (debounced), for example after the page saved a sale or got back online. */
  kick(delayMs = 300): void {
    if (this.kickTimer) return;
    this.kickTimer = setTimeout(() => {
      this.kickTimer = null;
      this.runQuietly();
    }, delayMs);
    this.kickTimer.unref?.();
  }

  start(intervalMs = 30000): void {
    if (this.timer) return;
    this.timer = setInterval(() => this.runQuietly(), intervalMs);
    this.timer.unref?.();
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer);
    if (this.kickTimer) clearTimeout(this.kickTimer);
    this.timer = null;
    this.kickTimer = null;
  }

  /** A timer-driven run must never become an unhandled rejection in the main process (for example if the database closed). */
  private runQuietly(): void {
    this.runOnce().catch((err: unknown) => {
      this.state = 'error';
      this.lastError = 'The local database could not be read';
      this.log('error', `sync run failed: ${err instanceof Error ? err.message : 'unknown error'}`);
    });
  }

  /** Only one run at a time; a second call joins the one in flight. */
  runOnce(): Promise<RunResult> {
    if (this.running) return this.running;
    this.running = this.run().finally(() => {
      this.running = null;
    });
    return this.running;
  }

  private async run(): Promise<RunResult> {
    const result: RunResult = { sent: 0, synced: 0, retrying: 0, needsAttention: 0, stoppedFor: null };
    const store = this.deps.store();
    const auth = this.auth;
    if (!store) return result;
    if (!auth) {
      this.state = 'signin_required';
      result.stoppedFor = 'signin_required';
      return result;
    }
    if (auth.tillLocked) {
      // Behind the till lock nobody is the operator, so a sale would be sent under the wrong person.
      this.state = 'till_locked';
      result.stoppedFor = 'till_locked';
      return result;
    }
    if (this.deps.isOnline && !this.deps.isOnline()) {
      this.state = 'offline';
      result.stoppedFor = 'offline';
      return result;
    }
    this.state = 'running';
    this.nextRetryAt = null;
    const fetchFn = this.deps.fetchFn ?? fetch;
    for (const rec of store.listToSend(auth.tenantId, auth.userId)) {
      if (this.auth !== auth) break; // credentials changed mid-run: stop, the next run starts fresh
      const due = typeof rec.next_retry_at === 'string' ? Date.parse(rec.next_retry_at) : 0;
      if (due > this.now().getTime()) {
        result.retrying += 1;
        this.nextRetryAt = !this.nextRetryAt || due < Date.parse(this.nextRetryAt) ? new Date(due).toISOString() : this.nextRetryAt;
        continue;
      }
      const attemptNo = rec.retry_count + 1;
      store.updateOutcome(rec.client_request_id, { state: 'syncing', retry_count: attemptNo, last_attempt_at: this.now().toISOString() });
      result.sent += 1;
      let status = 0;
      let body: unknown = null;
      let networkError: string | null = null;
      try {
        const response = await fetchFn(this.deps.baseUrl + (rec.kind === 'quote' ? '/sales/quotations' : '/pos/sales'), {
          method: 'POST',
          headers: {
            ...(this.deps.extraHeaders ?? {}),
            'Content-Type': 'application/json',
            Authorization: `Bearer ${auth.accessToken}`,
            'X-Tenant-ID': auth.tenantId,
            ...(auth.operatorToken ? { 'X-Pos-Operator': auth.operatorToken } : {}),
          },
          body: JSON.stringify(requestBody(rec)),
          cache: 'no-store',
          signal: AbortSignal.timeout(this.deps.timeoutMs ?? 20000),
        });
        status = response.status;
        body = await response.json().catch(() => null);
      } catch (err) {
        networkError = (err as Error).name === 'TimeoutError' ? 'The server did not answer in time' : 'The server could not be reached';
      }

      if (networkError || status >= 500 || status === 429 || status === 408) {
        const code = networkError ? 'NETWORK' : `HTTP_${status}`;
        const next = new Date(this.now().getTime() + backoffMs(attemptNo)).toISOString();
        store.updateOutcome(rec.client_request_id, {
          state: 'pending', next_retry_at: next, last_error_code: code,
          last_error_message: networkError ?? String(detailOf(body).message ?? 'Server not reachable. Will retry'),
        });
        store.recordAttempt(rec.client_request_id, 'retry', status || null, code);
        this.lastError = networkError ?? `The server answered ${status}`;
        this.nextRetryAt = !this.nextRetryAt || next < this.nextRetryAt ? next : this.nextRetryAt;
        result.retrying += 1;
        // A dead connection will fail every other sale the same way; stop and let the timer come back.
        if (networkError) {
          this.state = 'offline';
          result.stoppedFor = 'offline';
          break;
        }
        continue;
      }
      if (status === 401) {
        store.updateOutcome(rec.client_request_id, {
          state: 'pending', retry_count: Math.max(0, attemptNo - 1), last_error_code: 'SIGN_IN_REQUIRED',
          last_error_message: 'Sign in again to sync. The sale is kept on this device.',
        });
        store.recordAttempt(rec.client_request_id, 'auth_required', 401, 'SIGN_IN_REQUIRED');
        this.auth = null; // the page hands over a fresh token when the person signs in again
        this.state = 'signin_required';
        this.lastError = 'Sign in again to sync';
        result.stoppedFor = 'signin_required';
        break;
      }
      if (status === 423) {
        store.updateOutcome(rec.client_request_id, { state: 'pending', retry_count: Math.max(0, attemptNo - 1) });
        store.recordAttempt(rec.client_request_id, 'till_locked', 423, 'POS_LOCKED');
        this.state = 'till_locked';
        result.stoppedFor = 'till_locked';
        break;
      }
      const data = (body as { data?: { id?: unknown; reference?: unknown; quotation_number?: unknown } } | null)?.data;
      const serverId = status >= 200 && status < 300 ? String(data?.id ?? '').trim() : '';
      const serverRef = String(data?.reference ?? data?.quotation_number ?? '').trim();
      if (status >= 200 && status < 300) {
        if (!serverId) {
          const next = new Date(this.now().getTime() + backoffMs(attemptNo)).toISOString();
          store.updateOutcome(rec.client_request_id, {
            state: 'pending', next_retry_at: next, last_error_code: 'SYNC_UNCONFIRMED',
            last_error_message: 'The server did not confirm this sale. It stays on this device.',
          });
          store.recordAttempt(rec.client_request_id, 'unconfirmed', status, 'SYNC_UNCONFIRMED');
          result.retrying += 1;
          continue;
        }
        store.updateOutcome(rec.client_request_id, {
          state: 'synced', synced_at: this.now().toISOString(), server_sale_id: serverId, server_reference: serverRef || null,
          last_error_code: null, last_error_message: null, next_retry_at: null, conflict: null,
        });
        store.recordAttempt(rec.client_request_id, 'synced', status, null);
        this.lastSyncAt = this.now().toISOString();
        this.lastError = null;
        result.synced += 1;
        continue;
      }
      // Any other 4xx: the server refused the sale as sent (price or stock conflict, bad data). Keep it, flag it.
      const detail = detailOf(body);
      const code = String(detail.code ?? `HTTP_${status}`);
      store.updateOutcome(rec.client_request_id, {
        state: 'needs_attention', last_error_code: code,
        last_error_message: String(detail.message ?? 'Needs review. The sale was kept'),
        sync_event_id: typeof detail.sync_event_id === 'string' ? detail.sync_event_id : null,
        conflict: detail, next_retry_at: null,
      });
      store.recordAttempt(rec.client_request_id, 'needs_attention', status, code);
      result.needsAttention += 1;
    }
    if (!result.stoppedFor) this.state = 'idle';
    else this.state = result.stoppedFor;
    return result;
  }
}
