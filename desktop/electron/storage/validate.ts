/**
 * Shape check for a queued sale coming from the web page. The page is not trusted to send arbitrary
 * data into the local database: shape, size and secret keys are checked here, and the server stays
 * the authority on every price, tax and permission when the sale is finally sent.
 */
import crypto from 'node:crypto';

export const STATES = ['pending', 'syncing', 'synced', 'needs_attention', 'dismissed'] as const;
export type SaleState = (typeof STATES)[number];

export const MAX_RECORD_BYTES = 256 * 1024;

const ID_RE = /^[A-Za-z0-9._:-]{8,64}$/;
const SHORT_ID_RE = /^[A-Za-z0-9._:-]{1,64}$/;

const SECRET_KEYS = new Set([
  'password', 'admin_password', 'access_token', 'refresh_token', 'authorization', 'secret',
  'totp_code', 'token', 'api_key', 'auth_token', 'password_enc', 'payload_enc',
]);

export type SaleRecord = {
  client_request_id: string;
  tenant_id: string;
  user_id: string;
  store_id: string | null;
  device_id: string;
  kind: 'sale' | 'quote';
  state: SaleState;
  retry_count: number;
  created_at: string;
  synced_at: string | null;
  server_sale_id: string | null;
  server_reference: string | null;
  payload: Record<string, unknown>;
  /** Everything else the web queue keeps (receipt number, errors, conflict details), without secrets. */
  extra: Record<string, unknown>;
};

export function scrub(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(scrub);
  if (!value || typeof value !== 'object') return value;
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    if (SECRET_KEYS.has(k.toLowerCase())) continue;
    out[k] = scrub(v);
  }
  return out;
}

function str(v: unknown, re: RegExp, name: string): string {
  if (typeof v !== 'string' || !re.test(v)) throw new Error(`Invalid ${name}`);
  return v;
}

function optStr(v: unknown, name: string, max = 200): string | null {
  if (v === null || v === undefined || v === '') return null;
  if (typeof v !== 'string' || v.length > max) throw new Error(`Invalid ${name}`);
  return v;
}

function iso(v: unknown, name: string): string {
  if (typeof v !== 'string' || Number.isNaN(Date.parse(v))) throw new Error(`Invalid ${name}`);
  return v;
}

const KNOWN = new Set([
  'client_request_id', 'tenant_id', 'user_id', 'store_id', 'device_id', 'kind', 'state', 'retry_count',
  'created_at', 'synced_at', 'server_sale_id', 'server_reference', 'payload',
]);

export function validateSale(input: unknown): SaleRecord {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('Record must be an object');
  const r = input as Record<string, unknown>;
  const payload = r.payload;
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new Error('Invalid payload');
  const state = r.state as SaleState;
  if (!STATES.includes(state)) throw new Error('Invalid state');
  const retry = Number(r.retry_count ?? 0);
  if (!Number.isInteger(retry) || retry < 0 || retry > 100000) throw new Error('Invalid retry_count');
  const extra: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(r)) {
    if (!KNOWN.has(k) && !SECRET_KEYS.has(k.toLowerCase())) extra[k] = scrub(v);
  }
  const rec: SaleRecord = {
    client_request_id: str(r.client_request_id, ID_RE, 'client_request_id'),
    tenant_id: str(r.tenant_id, SHORT_ID_RE, 'tenant_id'),
    user_id: str(r.user_id, SHORT_ID_RE, 'user_id'),
    store_id: optStr(r.store_id, 'store_id', 64),
    device_id: str(r.device_id ?? 'unknown-device', SHORT_ID_RE, 'device_id'),
    kind: r.kind === 'quote' ? 'quote' : 'sale',
    state,
    retry_count: retry,
    created_at: iso(r.created_at, 'created_at'),
    synced_at: r.synced_at ? iso(r.synced_at, 'synced_at') : null,
    server_sale_id: optStr(r.server_sale_id, 'server_sale_id', 64),
    server_reference: optStr(r.server_reference, 'server_reference', 120),
    payload: scrub(payload) as Record<string, unknown>,
    extra,
  };
  if (Buffer.byteLength(JSON.stringify(rec), 'utf8') > MAX_RECORD_BYTES) throw new Error('Record is too large');
  return rec;
}

/** Stable text for a payload, so the same sale always hashes the same. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') {
    const o = value as Record<string, unknown>;
    return `{${Object.keys(o).sort().map((k) => `${JSON.stringify(k)}:${canonical(o[k])}`).join(',')}}`;
  }
  return JSON.stringify(value ?? null);
}

/** With a key the hash is an HMAC, so someone holding only the database file cannot test guesses against it. */
export function payloadHash(payload: unknown, key?: Buffer): string {
  const text = canonical(payload);
  return key ? crypto.createHmac('sha256', key).update(text).digest('hex') : crypto.createHash('sha256').update(text).digest('hex');
}
