import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { DatabaseSync } from 'node:sqlite';
import { OfflineStore, SCHEMA_V1 } from '../electron/storage/database';
import { newKey, encryptText, decryptText } from '../electron/storage/crypto';
import { loadOrCreateKey, type KeyProtector } from '../electron/storage/keystore';
import { validateSale } from '../electron/storage/validate';

const KEY = newKey();
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-store-'));

function sale(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    client_request_id: 'pos-0001-aaaa',
    tenant_id: 't1',
    user_id: 'u1',
    store_id: 's1',
    device_id: 'dev-1',
    kind: 'sale',
    state: 'pending',
    retry_count: 0,
    created_at: '2026-12-23T10:00:00.000Z',
    local_receipt_number: 'OFF-1',
    payload: { items: [{ name: 'Secret Biscuits', quantity: 2, unit_price: 5 }], total: 10 },
    ...over,
  };
}

test('crypto round trip and tamper detection', () => {
  const packed = encryptText(KEY, 'hello');
  assert.equal(decryptText(KEY, packed), 'hello');
  assert.throws(() => decryptText(newKey(), packed));
  const parts = packed.split('.');
  parts[3] = Buffer.from('x').toString('base64url');
  assert.throws(() => decryptText(KEY, parts.join('.')));
});

test('a sale is saved, survives a restart, and is encrypted at rest', () => {
  const dir = tmp();
  const { store } = OfflineStore.open(dir, KEY);
  assert.deepEqual(store.putSale(sale()), { ok: true, created: true, unchanged: false });
  store.close();
  const raw = fs.readFileSync(path.join(dir, 'offline.db'));
  assert.equal(raw.includes(Buffer.from('Secret Biscuits')), false, 'item names must not be readable in the file');
  const again = OfflineStore.open(dir, KEY).store;
  const rows = again.listSales('t1', 'u1');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].local_receipt_number, 'OFF-1');
  assert.equal((rows[0].payload as { total: number }).total, 10);
  assert.deepEqual(again.listSales('t1', 'someone-else'), []);
  assert.deepEqual(again.listSales('other-company', 'u1'), []);
  again.close();
});

test('a saved sale cannot be changed; only its state moves; synced is final', () => {
  const { store } = OfflineStore.open(tmp(), KEY);
  store.putSale(sale());
  const changed = store.putSale(sale({ payload: { items: [], total: 1 } }));
  assert.equal(changed.ok, false);
  assert.equal((changed as { code: string }).code, 'PAYLOAD_MISMATCH');
  const otherUser = store.putSale(sale({ user_id: 'u2' }));
  assert.equal(otherUser.ok, false);

  assert.equal(store.putSale(sale({ state: 'needs_attention', retry_count: 2 })).ok, true);
  assert.equal(store.listSales('t1', 'u1')[0].state, 'needs_attention');

  store.putSale(sale({ state: 'synced', server_sale_id: 'srv-1', synced_at: '2026-12-23T10:05:00.000Z' }));
  const back = store.putSale(sale({ state: 'pending' }));
  assert.deepEqual(back, { ok: true, created: false, unchanged: true });
  const row = store.listSales('t1', 'u1')[0];
  assert.equal(row.state, 'synced');
  assert.equal(row.server_sale_id, 'srv-1');
  store.close();
});

test('only old synced sales can ever be deleted', () => {
  let now = new Date('2026-12-23T12:00:00Z');
  const { store } = OfflineStore.open(tmp(), KEY, () => now);
  store.putSale(sale({ client_request_id: 'pend-0001-aa' }));
  store.putSale(sale({ client_request_id: 'dism-0001-aa', state: 'dismissed' }));
  store.putSale(sale({ client_request_id: 'syn1-0001-aa', state: 'synced', server_sale_id: 'x', synced_at: '2026-10-01T00:00:00.000Z' }));
  store.putSale(sale({ client_request_id: 'syn2-0001-aa', state: 'synced', server_sale_id: 'y', synced_at: '2026-12-20T00:00:00.000Z' }));
  now = new Date('2027-06-01T00:00:00Z');
  assert.equal(store.purgeSynced(30), 2);
  assert.deepEqual(store.counts(), { pending: 1, dismissed: 1 });
  store.close();
});

test('sales left "syncing" by a crash go back to pending on open', () => {
  const dir = tmp();
  const a = OfflineStore.open(dir, KEY).store;
  a.putSale(sale({ state: 'syncing' }));
  a.close();
  const b = OfflineStore.open(dir, KEY).store;
  assert.equal(b.listSales('t1', 'u1')[0].state, 'pending');
  assert.equal(b.listUnsynced().length, 1);
  b.close();
});

test('input is validated and secrets are never stored', () => {
  assert.throws(() => validateSale(null));
  assert.throws(() => validateSale(sale({ client_request_id: 'x' })));
  assert.throws(() => validateSale(sale({ state: 'weird' })));
  assert.throws(() => validateSale(sale({ payload: [] })));
  assert.throws(() => validateSale(sale({ created_at: 'yesterday' })));
  assert.throws(() => validateSale(sale({ payload: { blob: 'x'.repeat(300 * 1024) } })));
  const dir = tmp();
  const { store } = OfflineStore.open(dir, KEY);
  store.putSale(sale({ access_token: 'TOPSECRET', payload: { total: 1, password: 'hunter2', items: [] } }));
  const back = JSON.stringify(store.listSales('t1', 'u1'));
  assert.equal(back.includes('TOPSECRET'), false);
  assert.equal(back.includes('hunter2'), false);
  const bad = store.putSale({ nope: true });
  assert.equal(bad.ok, false);
  store.close();
});

test('a sale saved just before the app is killed is still there afterwards', () => {
  const dir = tmp();
  const dbModule = path.join(__dirname, '..', 'electron', 'storage', 'database.js');
  const child = spawnSync(
    process.execPath,
    [
      '-e',
      `const { OfflineStore } = require(${JSON.stringify(dbModule)});
       const key = Buffer.from(${JSON.stringify(KEY.toString('hex'))}, 'hex');
       const { store } = OfflineStore.open(${JSON.stringify(dir)}, key);
       const r = store.putSale(${JSON.stringify(sale({ client_request_id: 'crash-0001-aa' }))});
       if (!r.ok) process.exit(3);
       process.kill(process.pid, 'SIGKILL');`,
    ],
    { encoding: 'utf8' },
  );
  assert.notEqual(child.status, 3, child.stderr);
  assert.ok(child.status === null || child.status !== 0, 'child should have been killed');
  const { store } = OfflineStore.open(dir, KEY);
  assert.equal(store.listSales('t1', 'u1').length, 1);
  assert.equal(store.integrityOk(), true);
  store.close();
});

test('a damaged database is moved aside and the newest healthy backup is restored', () => {
  const dir = tmp();
  const a = OfflineStore.open(dir, KEY).store;
  a.putSale(sale());
  const backup = a.backup();
  a.putSale(sale({ client_request_id: 'later-0001-aa' }));
  a.close();
  fs.writeFileSync(path.join(dir, 'offline.db'), Buffer.from('this is not a database file at all'.repeat(40)));
  for (const s of ['-wal', '-shm']) fs.rmSync(path.join(dir, 'offline.db' + s), { force: true });
  const r = OfflineStore.open(dir, KEY);
  assert.ok(r.quarantined && fs.existsSync(path.join(dir, r.quarantined)), 'damaged file kept');
  assert.equal(r.restoredFrom, backup);
  assert.equal(r.store.listSales('t1', 'u1').length, 1, 'restored the backup copy');
  const events = r.store.listSales('t1', 'u1');
  assert.ok(events.length >= 1);
  r.store.close();
});

test('a damaged database with no backup starts fresh but keeps the damaged file', () => {
  const dir = tmp();
  fs.writeFileSync(path.join(dir, 'offline.db'), Buffer.from('garbage'.repeat(100)));
  const r = OfflineStore.open(dir, KEY);
  assert.ok(r.quarantined);
  assert.equal(r.restoredFrom, null);
  assert.equal(r.store.integrityOk(), true);
  assert.ok(fs.existsSync(path.join(dir, r.quarantined!)));
  r.store.close();
});

test('the wrong key refuses to open instead of starting over', () => {
  const dir = tmp();
  const a = OfflineStore.open(dir, KEY).store;
  a.putSale(sale());
  a.close();
  assert.throws(() => OfflineStore.open(dir, newKey()), /KEY_MISMATCH/);
  const ok = OfflineStore.open(dir, KEY).store;
  assert.equal(ok.listSales('t1', 'u1').length, 1);
  ok.close();
});

test('backups rotate and keep the newest seven', () => {
  let t = Date.parse('2026-12-23T10:00:00Z');
  const { store } = OfflineStore.open(tmp(), KEY, () => new Date(t));
  const dir = (store as unknown as { dir: string }).dir;
  for (let i = 0; i < 10; i += 1) {
    t += 60_000;
    store.backup();
  }
  assert.equal(fs.readdirSync(path.join(dir, 'backups')).length, 7);
  store.close();
});

test('the key is sealed on disk and a missing OS protector is an error, not plain text', async () => {
  const dir = tmp();
  const sealer: KeyProtector = {
    isAvailable: () => true,
    seal: (b) => Buffer.from(b.toString('hex').split('').reverse().join('')),
    unseal: (b) => Buffer.from(b.toString().split('').reverse().join(''), 'hex'),
    whenDurable: async () => true,
  };
  const k1 = await loadOrCreateKey(dir, sealer);
  assert.equal(k1.length, 32);
  assert.equal(fs.readFileSync(path.join(dir, 'db.key')).includes(k1), false, 'the raw key is not in the file');
  assert.deepEqual(await loadOrCreateKey(dir, sealer), k1);
  await assert.rejects(loadOrCreateKey(tmp(), { ...sealer, isAvailable: () => false }), /cannot protect/);
});

test('a new key file is written only after the OS master key is durable', async () => {
  const dir = tmp();
  let release: (v: boolean) => void = () => undefined;
  const gate = new Promise<boolean>((r) => (release = r));
  const p: KeyProtector = { isAvailable: () => true, seal: (b) => b, unseal: (b) => b, whenDurable: () => gate };
  const pending = loadOrCreateKey(dir, p);
  await new Promise((r) => setTimeout(r, 50));
  assert.equal(fs.existsSync(path.join(dir, 'db.key')), false, 'no key file while the master key is not saved');
  release(true);
  assert.equal((await pending).length, 32);
  assert.equal(fs.existsSync(path.join(dir, 'db.key')), true);

  const dir2 = tmp();
  await assert.rejects(loadOrCreateKey(dir2, { ...p, whenDurable: async () => false }), /could not be saved/);
  assert.equal(fs.existsSync(path.join(dir2, 'db.key')), false, 'nothing is written when it never became durable');
});

test('one sync attempt log row can be written per try', () => {
  const { store } = OfflineStore.open(tmp(), KEY);
  store.putSale(sale());
  store.recordAttempt('pos-0001-aaaa', 'network_error', null, 'ECONNRESET');
  store.recordAttempt('pos-0001-aaaa', 'accepted', 200, null);
  store.close();
});

test('who the sales belong to is not readable in the database file', () => {
  const dir = tmp();
  const { store } = OfflineStore.open(dir, KEY);
  store.putSale(sale({ tenant_id: 'tenant-needle-77', user_id: 'user-needle-88', store_id: 'store-needle-99', device_id: 'device-needle-11', server_reference: 'REF-NEEDLE-5' }));
  store.putSale(sale({ tenant_id: 'tenant-needle-77', user_id: 'user-needle-88', state: 'synced', client_request_id: 'syn-0001-needle', server_sale_id: 'srv-needle-6', server_reference: 'REF-NEEDLE-5', synced_at: '2026-12-23T10:05:00.000Z' }));
  assert.equal(store.listSales('tenant-needle-77', 'user-needle-88').length, 2);
  store.close();
  const raw = fs.readFileSync(path.join(dir, 'offline.db')).toString('latin1');
  for (const needle of ['tenant-needle-77', 'user-needle-88', 'store-needle-99', 'device-needle-11', 'REF-NEEDLE-5', 'srv-needle-6']) {
    assert.equal(raw.includes(needle), false, needle + ' must not be readable');
  }
  const again = OfflineStore.open(dir, KEY).store;
  assert.equal(again.listSales('tenant-needle-77', 'user-needle-88').find((r) => r.state === 'synced')?.server_reference, 'REF-NEEDLE-5');
  assert.deepEqual(again.listSales('tenant-needle-77', 'other'), []);
  again.close();
});

test('a version 1 database is upgraded in place without losing or exposing sales', () => {
  const dir = tmp();
  fs.mkdirSync(path.join(dir, 'backups'), { recursive: true });
  const v1 = new DatabaseSync(path.join(dir, 'offline.db'));
  v1.exec(SCHEMA_V1);
  v1.exec('PRAGMA user_version = 1');
  v1.prepare("INSERT INTO meta (key, value) VALUES ('key_check', ?)").run(encryptText(KEY, 'ribdigi-offline-store'));
  const rec = validateSale(sale({ tenant_id: 'old-tenant-x', user_id: 'old-user-x' }));
  v1.prepare(
    `INSERT INTO offline_sales (client_request_id, tenant_id, user_id, store_id, device_id, kind, state, retry_count, created_at,
       updated_at, synced_at, server_sale_id, server_reference, payload_hash, record_enc)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  ).run(rec.client_request_id, 'old-tenant-x', 'old-user-x', 's1', 'dev-1', 'sale', 'pending', 0, rec.created_at, rec.created_at, null, null, null, 'oldhash', encryptText(KEY, JSON.stringify(rec)));
  v1.close();
  const { store } = OfflineStore.open(dir, KEY);
  const rows = store.listSales('old-tenant-x', 'old-user-x');
  assert.equal(rows.length, 1);
  assert.equal((rows[0].payload as { total: number }).total, 10);
  assert.equal(store.putSale(sale({ tenant_id: 'old-tenant-x', user_id: 'old-user-x', state: 'needs_attention' })).ok, true, 'same payload still accepted');
  assert.equal(store.putSale(sale({ tenant_id: 'old-tenant-x', user_id: 'old-user-x', payload: { total: 99 } })).ok, false, 'changed payload still refused');
  store.close();
  assert.equal(fs.readFileSync(path.join(dir, 'offline.db')).toString('latin1').includes('old-tenant-x'), false);
  assert.throws(() => OfflineStore.open(dir, newKey()), /KEY_MISMATCH/);
});

test('a version 1 database with the wrong key is refused, not converted', () => {
  const dir = tmp();
  fs.mkdirSync(path.join(dir, 'backups'), { recursive: true });
  const v1 = new DatabaseSync(path.join(dir, 'offline.db'));
  v1.exec(SCHEMA_V1);
  v1.exec('PRAGMA user_version = 1');
  const rec = validateSale(sale());
  v1.prepare("INSERT INTO meta (key, value) VALUES ('key_check', ?)").run(encryptText(KEY, 'ribdigi-offline-store'));
  v1.prepare(
    `INSERT INTO offline_sales (client_request_id, tenant_id, user_id, store_id, device_id, kind, state, retry_count, created_at,
       updated_at, synced_at, server_sale_id, server_reference, payload_hash, record_enc)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  ).run(rec.client_request_id, 't1', 'u1', 's1', 'dev-1', 'sale', 'pending', 0, rec.created_at, rec.created_at, null, null, null, 'h', encryptText(KEY, JSON.stringify(rec)));
  v1.close();
  assert.throws(() => OfflineStore.open(dir, newKey()), /KEY_MISMATCH/);
  const ok = OfflineStore.open(dir, KEY).store;
  assert.equal(ok.listSales('t1', 'u1').length, 1);
  ok.close();
});

test('the catalogue copy round-trips encrypted, is limited in size and is cleared on sign-out without touching sales', () => {
  const dir = tmp();
  const { store } = OfflineStore.open(dir, KEY);
  store.putSale(sale());
  const data = JSON.stringify({ products: [{ name: 'Catalogue Needle Rice', selling_price: 7 }], customers: [{ name: 'Customer Needle' }] });
  assert.deepEqual(store.putCatalog('scope-a', '2026-12-23T10:00:00.000Z', 1, data), { ok: true });
  assert.deepEqual(store.getCatalog('scope-a'), { cached_at: '2026-12-23T10:00:00.000Z', count: 1, data });
  assert.equal(store.getCatalog('scope-b'), null);
  assert.equal(store.putCatalog('scope-a', 'not a date', 1, data).ok, false);
  assert.equal(store.putCatalog('scope-a', '2026-12-23T10:00:00.000Z', 1, 'not json').ok, false);
  assert.equal(store.putCatalog('scope-a', '2026-12-23T10:00:00.000Z', 1, JSON.stringify({ x: 'y'.repeat(17 * 1024 * 1024) })).ok, false);
  store.putCatalog('scope-a', '2026-12-24T10:00:00.000Z', 2, data);
  assert.equal(store.getCatalog('scope-a')?.count, 2, 'a newer copy replaces the older one');
  store.close();
  const raw = fs.readFileSync(path.join(dir, 'offline.db')).toString('latin1');
  assert.equal(raw.includes('Catalogue Needle Rice'), false);
  assert.equal(raw.includes('Customer Needle'), false);
  const again = OfflineStore.open(dir, KEY).store;
  assert.equal(again.clearCatalogs(), 1);
  assert.equal(again.getCatalog('scope-a'), null);
  assert.equal(again.listSales('t1', 'u1').length, 1, 'sales survive a catalogue clear');
  again.close();
});

test('the database key works with an asynchronous protector (the operating system async API) and is never written in the clear', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-asynckey-'));
  const protector: KeyProtector = {
    isAvailable: async () => true,
    seal: async (plain) => Buffer.concat([Buffer.from('v10'), Buffer.from(plain).reverse()]),
    unseal: async (sealed) => Buffer.from(sealed.subarray(3)).reverse(),
    whenDurable: async () => true,
  };
  const first = await loadOrCreateKey(dir, protector);
  const again = await loadOrCreateKey(dir, protector);
  assert.equal(first.length, 32);
  assert.equal(first.equals(again), true);
  assert.equal(fs.readFileSync(path.join(dir, 'db.key')).includes(first), false);
  await assert.rejects(loadOrCreateKey(fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-nokey-')), { ...protector, isAvailable: async () => false }), /cannot protect/);
});
