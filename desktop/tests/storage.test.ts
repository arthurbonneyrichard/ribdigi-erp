import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { OfflineStore } from '../electron/storage/database';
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
