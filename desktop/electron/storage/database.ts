/**
 * Durable local store for offline sales (SQLite, WAL, synchronous=FULL).
 *
 * Rules the code enforces:
 *  - There is no way to delete a sale that is not synced. Only synced rows past the retention period are purged.
 *  - A saved sale's payload (items, prices, totals) never changes. Only its state fields move.
 *  - "synced" is final: a later write cannot send the sale back to pending (that would risk a second send).
 *  - Sale data is encrypted per row (AES-256-GCM); the key is sealed by the operating system.
 *  - A damaged database file is moved aside (never deleted) and the newest healthy backup is restored.
 *
 * Uses Node's built-in node:sqlite (no native module). Its API is still marked experimental in Node 24.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { decryptText, encryptText } from './crypto';
import { payloadHash, STATES, validateSale, type SaleRecord, type SaleState } from './validate';

export const SYNCED_RETENTION_DAYS = 30;
export type SaleOutcome = {
  state?: SaleState;
  retry_count?: number;
  synced_at?: string | null;
  server_sale_id?: string | null;
  server_reference?: string | null;
  last_attempt_at?: string | null;
  next_retry_at?: string | null;
  last_error_code?: string | null;
  last_error_message?: string | null;
  sync_event_id?: string | null;
  conflict?: unknown;
};
export const BACKUPS_TO_KEEP = 7;
export const MAX_CATALOG_BYTES = 16 * 1024 * 1024;
const DB_NAME = 'offline.db';
const KEY_CHECK = 'ribdigi-offline-store';

/** Keyed hash for identifier columns (company, user): lookups work, the file alone does not reveal who they are. */
function indexKeyOf(key: Buffer): Buffer {
  return crypto.createHmac('sha256', key).update('ribdigi-index-v1').digest();
}
function hid(key: Buffer, value: string): string {
  return crypto.createHmac('sha256', indexKeyOf(key)).update(value).digest('hex');
}

type Migration = string | ((db: DatabaseSync, key: Buffer) => void);

/** Version 1 schema, exported for the migration test. */
export const SCHEMA_V1 = `
  CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
  CREATE TABLE offline_sales (
    client_request_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    store_id TEXT,
    device_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    synced_at TEXT,
    server_sale_id TEXT,
    server_reference TEXT,
    payload_hash TEXT NOT NULL,
    record_enc TEXT NOT NULL
  );
  CREATE INDEX idx_sales_scope ON offline_sales (tenant_id, user_id, state);
  CREATE TABLE sync_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_request_id TEXT NOT NULL,
    at TEXT NOT NULL,
    outcome TEXT NOT NULL,
    http_status INTEGER,
    error_code TEXT
  );
  CREATE INDEX idx_attempts_sale ON sync_attempts (client_request_id);
  CREATE TABLE conflicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_request_id TEXT NOT NULL,
    code TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    details_enc TEXT
  );
  CREATE TABLE audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    details TEXT
  );
  `;

/**
 * Version 2: identifier columns become keyed hashes, the server ids move into the encrypted record only,
 * and the catalogue cache table is added. Rows are converted in place; nothing is dropped unconverted.
 */
function migrateV2(db: DatabaseSync, key: Buffer): void {
  db.exec(`
    ALTER TABLE offline_sales RENAME TO offline_sales_v1;
    DROP INDEX idx_sales_scope;
    CREATE TABLE offline_sales (
      client_request_id TEXT PRIMARY KEY,
      tenant_h TEXT NOT NULL,
      user_h TEXT NOT NULL,
      state TEXT NOT NULL,
      retry_count INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      synced_at TEXT,
      payload_hash TEXT NOT NULL,
      record_enc TEXT NOT NULL
    );
    CREATE INDEX idx_sales_scope ON offline_sales (tenant_h, user_h, state);
    CREATE TABLE catalog_cache (
      scope_h TEXT PRIMARY KEY,
      cached_at TEXT NOT NULL,
      item_count INTEGER NOT NULL DEFAULT 0,
      blob_enc TEXT NOT NULL
    );
  `);
  const insert = db.prepare(
    `INSERT INTO offline_sales (client_request_id, tenant_h, user_h, state, retry_count, created_at, updated_at, synced_at, payload_hash, record_enc)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  );
  for (const row of db.prepare('SELECT * FROM offline_sales_v1').all() as Row[]) {
    let rec: SaleRecord;
    try {
      rec = JSON.parse(decryptText(key, String(row.record_enc))) as SaleRecord;
    } catch {
      throw new Error('KEY_MISMATCH: the local database key does not match this database');
    }
    rec.server_sale_id = (row.server_sale_id as string | null) ?? rec.server_sale_id;
    rec.server_reference = (row.server_reference as string | null) ?? rec.server_reference;
    insert.run(
      String(row.client_request_id), hid(key, String(row.tenant_id)), hid(key, String(row.user_id)), String(row.state),
      Number(row.retry_count), String(row.created_at), String(row.updated_at), (row.synced_at as string | null) ?? null,
      payloadHash(rec.payload, indexKeyOf(key)), encryptText(key, JSON.stringify(rec)),
    );
  }
  db.exec('DROP TABLE offline_sales_v1');
}

const MIGRATIONS: Migration[] = [
  SCHEMA_V1,
  migrateV2,
];

export type PutResult =
  | { ok: true; created: boolean; unchanged: boolean }
  | { ok: false; code: 'INVALID' | 'PAYLOAD_MISMATCH' | 'STORE_ERROR'; message: string };

export type OpenResult = { store: OfflineStore; quarantined: string | null; restoredFrom: string | null };

type Row = Record<string, unknown>;

function stamp(d: Date): string {
  return d.toISOString().replace(/[-:]/g, '').replace(/\..*$/, '').replace('T', '-');
}

function integrityOk(db: DatabaseSync): boolean {
  const row = db.prepare('PRAGMA integrity_check').get() as Row | undefined;
  return !!row && Object.values(row)[0] === 'ok';
}

function openChecked(file: string): DatabaseSync | null {
  let db: DatabaseSync | null = null;
  try {
    db = new DatabaseSync(file);
    if (integrityOk(db)) return db;
  } catch {
    /* unreadable or not a database */
  }
  try {
    db?.close(); // release the file so it can be moved aside
  } catch {
    /* already closed */
  }
  return null;
}

export class OfflineStore {
  private constructor(
    private readonly db: DatabaseSync,
    private readonly key: Buffer,
    private readonly dir: string,
    private readonly now: () => Date,
  ) {}

  /** Opens (and if needed recovers) the database in `dir`. Throws when the key does not match the data. */
  static open(dir: string, key: Buffer, now: () => Date = () => new Date()): OpenResult {
    fs.mkdirSync(path.join(dir, 'backups'), { recursive: true });
    const file = path.join(dir, DB_NAME);
    let quarantined: string | null = null;
    let restoredFrom: string | null = null;
    let db: DatabaseSync | null = null;

    if (fs.existsSync(file)) {
      db = openChecked(file);
      if (!db) {
        quarantined = `offline.damaged-${stamp(now())}.db`;
        for (const suffix of ['', '-wal', '-shm']) {
          if (fs.existsSync(file + suffix)) fs.renameSync(file + suffix, path.join(dir, quarantined + suffix));
        }
        const backups = fs
          .readdirSync(path.join(dir, 'backups'))
          .filter((f) => /^offline-.*\.db$/.test(f))
          .sort()
          .reverse();
        for (const name of backups) {
          const candidate = path.join(dir, 'backups', name);
          const probe = openChecked(candidate);
          if (probe) {
            probe.close();
            fs.copyFileSync(candidate, file);
            restoredFrom = name;
            break;
          }
        }
        db = openChecked(file) ?? null;
      }
    }
    const fresh = !db;
    if (!db) db = new DatabaseSync(file);

    db.exec('PRAGMA journal_mode = WAL');
    db.exec('PRAGMA synchronous = FULL');
    db.exec('PRAGMA foreign_keys = ON');
    db.exec('PRAGMA secure_delete = ON'); // deleted content is overwritten, not left in free pages
    db.exec('PRAGMA busy_timeout = 5000');
    const store = new OfflineStore(db, key, dir, now);
    store.migrate();
    store.checkKey(fresh || quarantined !== null);
    if (quarantined) {
      store.audit('db_quarantined', { moved_to: quarantined, restored_from: restoredFrom });
    }
    const reset = store.resetInterrupted();
    if (reset) store.audit('syncing_reset', { count: reset });
    return { store, quarantined, restoredFrom };
  }

  private migrate(): void {
    const current = Number((this.db.prepare('PRAGMA user_version').get() as Row).user_version ?? 0);
    for (let v = current; v < MIGRATIONS.length; v += 1) {
      this.db.exec('BEGIN IMMEDIATE');
      try {
        const step = MIGRATIONS[v];
        if (typeof step === 'string') this.db.exec(step);
        else step(this.db, this.key);
        this.db.exec(`PRAGMA user_version = ${v + 1}`);
        this.db.exec('COMMIT');
      } catch (err) {
        this.db.exec('ROLLBACK');
        throw err;
      }
    }
    if (current > 0 && current < MIGRATIONS.length) {
      // Old readable columns were dropped; compact the file and flush the log so no copy of them stays behind.
      this.db.exec('VACUUM');
      this.db.exec('PRAGMA wal_checkpoint(TRUNCATE)');
    }
  }

  /** A wrong key must stop the store, never "start fresh" over existing sales. */
  private checkKey(allowCreate: boolean): void {
    const row = this.db.prepare("SELECT value FROM meta WHERE key = 'key_check'").get() as Row | undefined;
    if (!row) {
      const hasSales = Number((this.db.prepare('SELECT COUNT(*) AS c FROM offline_sales').get() as Row).c) > 0;
      if (hasSales && !allowCreate) throw new Error('Local database has data but no key check');
      this.db.prepare("INSERT INTO meta (key, value) VALUES ('key_check', ?)").run(encryptText(this.key, KEY_CHECK));
      return;
    }
    let plain = '';
    try {
      plain = decryptText(this.key, String(row.value));
    } catch {
      /* fall through */
    }
    if (plain !== KEY_CHECK) throw new Error('KEY_MISMATCH: the local database key does not match this database');
  }

  private resetInterrupted(): number {
    return this.db
      .prepare("UPDATE offline_sales SET state = 'pending', updated_at = ? WHERE state = 'syncing'")
      .run(this.now().toISOString()).changes as number;
  }

  audit(kind: string, details: Record<string, unknown> = {}): void {
    this.db
      .prepare('INSERT INTO audit_events (at, kind, details) VALUES (?, ?, ?)')
      .run(this.now().toISOString(), kind, JSON.stringify(details));
  }

  putSale(input: unknown): PutResult {
    let rec: SaleRecord;
    try {
      rec = validateSale(input);
    } catch (err) {
      return { ok: false, code: 'INVALID', message: (err as Error).message };
    }
    const hash = payloadHash(rec.payload, indexKeyOf(this.key));
    const tenantH = hid(this.key, rec.tenant_id);
    const userH = hid(this.key, rec.user_id);
    const at = this.now().toISOString();
    try {
      this.db.exec('BEGIN IMMEDIATE');
      const existing = this.db
        .prepare('SELECT payload_hash, state, tenant_h, user_h FROM offline_sales WHERE client_request_id = ?')
        .get(rec.client_request_id) as Row | undefined;
      let result: PutResult;
      if (!existing) {
        this.db
          .prepare(
            `INSERT INTO offline_sales (client_request_id, tenant_h, user_h, state, retry_count, created_at, updated_at,
               synced_at, payload_hash, record_enc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
          )
          .run(
            rec.client_request_id, tenantH, userH, rec.state, rec.retry_count, rec.created_at, at, rec.synced_at, hash,
            encryptText(this.key, JSON.stringify(rec)),
          );
        result = { ok: true, created: true, unchanged: false };
      } else if (existing.tenant_h !== tenantH || existing.user_h !== userH || existing.payload_hash !== hash) {
        this.audit('payload_mismatch', { client_request_id: rec.client_request_id });
        result = { ok: false, code: 'PAYLOAD_MISMATCH', message: 'A saved sale cannot be changed' };
      } else if (existing.state === 'synced') {
        result = { ok: true, created: false, unchanged: true };
      } else {
        this.db
          .prepare(
            `UPDATE offline_sales SET state = ?, retry_count = ?, updated_at = ?, synced_at = ?, record_enc = ?
             WHERE client_request_id = ?`,
          )
          .run(rec.state, rec.retry_count, at, rec.synced_at, encryptText(this.key, JSON.stringify(rec)), rec.client_request_id);
        result = { ok: true, created: false, unchanged: false };
      }
      this.db.exec('COMMIT');
      return result;
    } catch (err) {
      try {
        this.db.exec('ROLLBACK');
      } catch {
        /* no open transaction */
      }
      return { ok: false, code: 'STORE_ERROR', message: (err as Error).message };
    }
  }

  private reveal(row: Row): SaleRecord & Record<string, unknown> {
    const rec = JSON.parse(decryptText(this.key, String(row.record_enc))) as SaleRecord;
    // The state columns are the source of truth for what changes after the sale was saved.
    return {
      ...rec.extra,
      ...rec,
      state: row.state as SaleState,
      retry_count: Number(row.retry_count),
      synced_at: (row.synced_at as string | null) ?? null,
    };
  }

  /** Every sale this person saved on this device (the web page decides what to restore). */
  listSales(tenantId: string, userId: string): Array<SaleRecord & Record<string, unknown>> {
    const rows = this.db
      .prepare('SELECT * FROM offline_sales WHERE tenant_h = ? AND user_h = ? ORDER BY created_at')
      .all(hid(this.key, tenantId), hid(this.key, userId)) as Row[];
    return rows.map((r) => this.reveal(r));
  }

  /** For the background sync engine: sales that still have to reach the server. */
  listUnsynced(): Array<SaleRecord & Record<string, unknown>> {
    const rows = this.db
      .prepare("SELECT * FROM offline_sales WHERE state IN ('pending', 'needs_attention') ORDER BY created_at")
      .all() as Row[];
    return rows.map((r) => this.reveal(r));
  }

  /** Sales this person still has to send (not yet attempted or waiting to retry), oldest first. */
  listToSend(tenantId: string, userId: string): Array<SaleRecord & Record<string, unknown>> {
    const rows = this.db
      .prepare("SELECT * FROM offline_sales WHERE tenant_h = ? AND user_h = ? AND state = 'pending' ORDER BY created_at")
      .all(hid(this.key, tenantId), hid(this.key, userId)) as Row[];
    return rows.map((r) => this.reveal(r));
  }

  /**
   * Records what happened when a sale was sent. Never touches the items, prices or totals, and a synced sale is final.
   * Returns false when the sale is unknown or already synced.
   */
  updateOutcome(clientRequestId: string, patch: SaleOutcome): boolean {
    const row = this.db.prepare('SELECT * FROM offline_sales WHERE client_request_id = ?').get(clientRequestId) as Row | undefined;
    if (!row || row.state === 'synced') return false;
    const rec = JSON.parse(decryptText(this.key, String(row.record_enc))) as SaleRecord;
    const state = patch.state ?? (row.state as SaleState);
    if (!STATES.includes(state)) return false;
    rec.state = state;
    rec.retry_count = patch.retry_count ?? rec.retry_count;
    if (patch.synced_at !== undefined) rec.synced_at = patch.synced_at;
    if (patch.server_sale_id !== undefined) rec.server_sale_id = patch.server_sale_id;
    if (patch.server_reference !== undefined) rec.server_reference = patch.server_reference;
    for (const k of ['last_attempt_at', 'next_retry_at', 'last_error_code', 'last_error_message', 'sync_event_id', 'conflict'] as const) {
      if (patch[k] !== undefined) rec.extra[k] = patch[k];
    }
    this.db
      .prepare('UPDATE offline_sales SET state = ?, retry_count = ?, updated_at = ?, synced_at = ?, record_enc = ? WHERE client_request_id = ?')
      .run(rec.state, rec.retry_count, this.now().toISOString(), rec.synced_at, encryptText(this.key, JSON.stringify(rec)), clientRequestId);
    return true;
  }

  counts(): Record<string, number> {
    const out: Record<string, number> = {};
    for (const r of this.db.prepare('SELECT state, COUNT(*) AS c FROM offline_sales GROUP BY state').all() as Row[]) {
      out[String(r.state)] = Number(r.c);
    }
    return out;
  }

  recordAttempt(clientRequestId: string, outcome: string, httpStatus: number | null, errorCode: string | null): void {
    this.db
      .prepare('INSERT INTO sync_attempts (client_request_id, at, outcome, http_status, error_code) VALUES (?, ?, ?, ?, ?)')
      .run(clientRequestId, this.now().toISOString(), outcome, httpStatus, errorCode);
  }

  /** Durable copy of the offline product, price and customer cache (the web app keeps the working copy). */
  putCatalog(scope: string, cachedAt: string, itemCount: number, data: string): { ok: boolean; message?: string } {
    if (!scope || scope.length > 300 || Number.isNaN(Date.parse(cachedAt))) return { ok: false, message: 'Invalid catalogue' };
    if (Buffer.byteLength(data, 'utf8') > MAX_CATALOG_BYTES) return { ok: false, message: 'Catalogue is too large' };
    try {
      JSON.parse(data);
    } catch {
      return { ok: false, message: 'Catalogue is not valid JSON' };
    }
    this.db
      .prepare(
        `INSERT INTO catalog_cache (scope_h, cached_at, item_count, blob_enc) VALUES (?, ?, ?, ?)
         ON CONFLICT(scope_h) DO UPDATE SET cached_at = excluded.cached_at, item_count = excluded.item_count, blob_enc = excluded.blob_enc`,
      )
      .run(hid(this.key, scope), cachedAt, Math.max(0, Math.trunc(itemCount) || 0), encryptText(this.key, data));
    return { ok: true };
  }

  getCatalog(scope: string): { cached_at: string; count: number; data: string } | null {
    const row = this.db.prepare('SELECT * FROM catalog_cache WHERE scope_h = ?').get(hid(this.key, scope)) as Row | undefined;
    if (!row) return null;
    return { cached_at: String(row.cached_at), count: Number(row.item_count), data: decryptText(this.key, String(row.blob_enc)) };
  }

  /** Sign-out removes cached catalogues and customers, like the web app does. Sales are never touched. */
  clearCatalogs(): number {
    return this.db.prepare('DELETE FROM catalog_cache').run().changes as number;
  }

  integrityOk(): boolean {
    return integrityOk(this.db);
  }

  /** Healthy copy of the database in backups/. Keeps the newest few. */
  backup(): string {
    const name = `offline-${stamp(this.now())}.db`;
    const target = path.join(this.dir, 'backups', name);
    if (fs.existsSync(target)) fs.rmSync(target);
    this.db.prepare('VACUUM INTO ?').run(target);
    const all = fs.readdirSync(path.join(this.dir, 'backups')).filter((f) => /^offline-.*\.db$/.test(f)).sort();
    for (const old of all.slice(0, Math.max(0, all.length - BACKUPS_TO_KEEP))) {
      fs.rmSync(path.join(this.dir, 'backups', old), { force: true });
    }
    return name;
  }

  /** The only deletion in the store: synced sales older than the retention period. */
  purgeSynced(days: number = SYNCED_RETENTION_DAYS): number {
    const cutoff = new Date(this.now().getTime() - days * 86_400_000).toISOString();
    return this.db
      .prepare("DELETE FROM offline_sales WHERE state = 'synced' AND synced_at IS NOT NULL AND synced_at < ?")
      .run(cutoff).changes as number;
  }

  close(): void {
    try {
      this.db.exec('PRAGMA wal_checkpoint(TRUNCATE)');
    } finally {
      this.db.close();
    }
  }
}
