/**
 * Copy of a queued sale that lives on this PC, outside browser site data.
 * Inside Ribdigi ERP Desktop the desktop's local database keeps it; otherwise the till print agent does.
 * IndexedDB is still the working queue. With neither, the sale stays in the browser only.
 */

import { desktopJournal } from './desktop';
import type { QueuedSale } from './posOffline';

/** Local till-agent journal. Call `setOutsideJournalBase` with this only when the helper is installed. */
export const TILL_JOURNAL_DEFAULT_BASE = 'http://127.0.0.1:8765';
const DEFAULT_BASE = TILL_JOURNAL_DEFAULT_BASE;
const SECRET_KEYS = new Set([
  'password',
  'admin_password',
  'access_token',
  'refresh_token',
  'authorization',
  'secret',
  'totp_code',
  'token',
  'api_key',
  'auth_token',
  'password_enc',
  'payload_enc',
]);

let baseOverride: string | null | undefined;

export function setOutsideJournalBase(url: string | null): void {
  baseOverride = url;
}

function journalBase(): string | null {
  if (baseOverride !== undefined) return baseOverride;
  // Do not probe 127.0.0.1:8765 unless a till helper URL was set. The agent is optional.
  return null;
}

function scrub(value: unknown): unknown {
  if (Array.isArray(value)) return value.map((item) => scrub(item));
  if (!value || typeof value !== 'object') return value;
  const out: Record<string, unknown> = {};
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    if (SECRET_KEYS.has(key.toLowerCase())) continue;
    out[key] = scrub(item);
  }
  return out;
}

export async function mirrorSaleToOutsideJournal(rec: QueuedSale): Promise<void> {
  const desktop = desktopJournal();
  if (desktop) {
    // Ribdigi ERP Desktop keeps the durable copy in its own database. The shell checks the record again.
    const body = scrub({ ...rec, payload_enc: undefined }) as Record<string, unknown>;
    delete body.payload_enc;
    const result = await desktop.journalPut(body);
    if (!result?.ok) {
      const err = new Error(result?.message || 'The desktop database did not accept the sale') as Error & { code?: string };
      err.code = result?.code;
      throw err;
    }
    return;
  }
  const base = journalBase();
  if (!base || !rec.client_request_id || !rec.tenant_id || !rec.user_id) return;
  const body = scrub({ ...rec, payload_enc: undefined }) as Record<string, unknown>;
  delete body.payload_enc;
  const response = await fetch(new URL('/v1/offline-sales', base), {
    method: 'POST',
    credentials: 'omit',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(2000),
  });
  if (!response.ok) {
    throw new Error('Till journal did not accept the sale');
  }
}

export async function fetchOutsideJournal(tenantId: string, userId: string): Promise<QueuedSale[]> {
  const desktop = desktopJournal();
  if (desktop) {
    try {
      const result = await desktop.journalList(tenantId, userId);
      return result?.ok && Array.isArray(result.records) ? (result.records as QueuedSale[]) : [];
    } catch {
      return [];
    }
  }
  const base = journalBase();
  if (!base || !tenantId || !userId) return [];
  try {
    const url = new URL('/v1/offline-sales', base);
    url.searchParams.set('tenant_id', tenantId);
    url.searchParams.set('user_id', userId);
    const response = await fetch(url, {
      credentials: 'omit',
      signal: AbortSignal.timeout(2000),
    });
    if (!response.ok) return [];
    const body = (await response.json()) as { records?: QueuedSale[] };
    return Array.isArray(body?.records) ? body.records : [];
  } catch {
    return [];
  }
}
