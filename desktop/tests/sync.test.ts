import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { OfflineStore } from '../electron/storage/database';
import { newKey } from '../electron/storage/crypto';
import { backoffMs, requestBody, SyncEngine, type SyncAuth } from '../electron/sync/engine';

const KEY = newKey();
const AUTH: SyncAuth = { accessToken: 'tok.abc.def-0123456789', tenantId: 't1', userId: 'u1', operatorToken: null, tillLocked: false };

function tmp(): string {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-sync-'));
}
function sale(id: string, over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    client_request_id: id, tenant_id: 't1', user_id: 'u1', store_id: 's1', device_id: 'dev-1', kind: 'sale', state: 'pending',
    retry_count: 0, created_at: '2026-12-23T10:00:00.000Z', local_receipt_number: 'OFF-' + id, grant_id: 'grant-1',
    payload: { items: [{ product_id: 'p1', quantity: 1 }], total: 4, payment_method: 'cash' }, ...over,
  };
}
type Call = { url: string; headers: Record<string, string>; body: Record<string, unknown> };
function fakeServer(handler: (call: Call, n: number) => { status: number; body?: unknown } | 'network') {
  const calls: Call[] = [];
  const fetchFn = (async (url: string, init: RequestInit) => {
    const call: Call = { url, headers: init.headers as Record<string, string>, body: JSON.parse(String(init.body)) };
    calls.push(call);
    const r = handler(call, calls.length);
    if (r === 'network') throw new TypeError('fetch failed');
    return new Response(JSON.stringify(r.body ?? {}), { status: r.status });
  }) as unknown as typeof fetch;
  return { calls, fetchFn };
}
function setup(handler: Parameters<typeof fakeServer>[0], now = () => new Date('2026-12-23T12:00:00.000Z')) {
  const dir = tmp();
  const store = OfflineStore.open(dir, KEY).store;
  const server = fakeServer(handler);
  const engine = new SyncEngine({ store: () => store, baseUrl: 'http://127.0.0.1:47831/api/v1', extraHeaders: { 'X-Ribdigi-Desktop': 'secret' }, fetchFn: server.fetchFn, now });
  return { dir, store, server, engine };
}
const OK = (id = 'srv-1') => ({ status: 200, body: { data: { id, reference: 'POS-1' } } });

test('sends a saved sale with the same body the web app sends and marks it synced', async () => {
  const { store, server, engine } = setup(() => OK());
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth(AUTH);
  const r = await engine.runOnce();
  assert.equal(r.synced, 1);
  const call = server.calls[0];
  assert.equal(call.url, 'http://127.0.0.1:47831/api/v1/pos/sales');
  assert.equal(call.headers.Authorization, 'Bearer tok.abc.def-0123456789');
  assert.equal(call.headers['X-Tenant-ID'], 't1');
  assert.equal(call.headers['X-Ribdigi-Desktop'], 'secret');
  assert.equal(call.body.client_request_id, 'req-0001-aaaa');
  assert.equal(call.body.offline_sync, true);
  assert.equal(call.body.offline_grant_id, 'grant-1');
  assert.equal(call.body.device_id, 'dev-1');
  assert.equal('total' in call.body, false, 'the server computes the total');
  const row = store.listSales('t1', 'u1')[0];
  assert.equal(row.state, 'synced');
  assert.equal(row.server_sale_id, 'srv-1');
  assert.equal(row.server_reference, 'POS-1');
  assert.equal((row.payload as { total: number }).total, 4, 'the saved sale is untouched');
  assert.equal(engine.status().last_sync_at !== null, true);
  const again = await engine.runOnce();
  assert.equal(again.sent, 0, 'a synced sale is never sent twice');
  store.close();
});

test('sends in the order the sales were made and only this person\'s sales', async () => {
  const { store, server, engine } = setup(() => OK());
  store.putSale(sale('req-0002-bbbb', { created_at: '2026-12-23T10:05:00.000Z' }));
  store.putSale(sale('req-0001-aaaa', { created_at: '2026-12-23T10:00:00.000Z' }));
  store.putSale(sale('req-0003-cccc', { user_id: 'someone-else' }));
  store.putSale(sale('req-0004-dddd', { tenant_id: 'other-co' }));
  engine.setAuth(AUTH);
  await engine.runOnce();
  assert.deepEqual(server.calls.map((c) => c.body.client_request_id), ['req-0001-aaaa', 'req-0002-bbbb']);
  assert.equal(store.listSales('t1', 'someone-else')[0].state, 'pending');
  assert.equal(store.listSales('other-co', 'u1')[0].state, 'pending');
  store.close();
});

test('with no sign-in, or while the till is locked, nothing is sent and nothing is lost', async () => {
  const { store, server, engine } = setup(() => OK());
  store.putSale(sale('req-0001-aaaa'));
  assert.equal((await engine.runOnce()).stoppedFor, 'signin_required');
  assert.equal(engine.status().state, 'signin_required');
  engine.setAuth({ ...AUTH, tillLocked: true });
  assert.equal((await engine.runOnce()).stoppedFor, 'till_locked');
  assert.equal(server.calls.length, 0);
  assert.equal(store.counts().pending, 1);
  engine.setAuth(AUTH);
  assert.equal((await engine.runOnce()).synced, 1);
  store.close();
});

test('a server error or no network keeps the sale and backs off; later it goes through', async () => {
  let up = false;
  let clock = new Date('2026-12-23T12:00:00.000Z');
  const { store, server, engine } = setup(() => (up ? OK() : 'network'), () => clock);
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth(AUTH);
  let r = await engine.runOnce();
  assert.equal(r.retrying, 1);
  assert.equal(r.stoppedFor, 'offline');
  let row = store.listSales('t1', 'u1')[0];
  assert.equal(row.state, 'pending');
  assert.equal(row.retry_count, 1);
  assert.equal(row.last_error_code, 'NETWORK');
  assert.equal(Date.parse(String(row.next_retry_at)) - clock.getTime(), backoffMs(1));
  r = await engine.runOnce();
  assert.equal(server.calls.length, 1, 'not due yet, so not sent again');
  up = true;
  clock = new Date(clock.getTime() + 10_000);
  r = await engine.runOnce();
  assert.equal(r.synced, 1);
  row = store.listSales('t1', 'u1')[0];
  assert.equal(row.state, 'synced');
  assert.equal(row.last_error_code, null);
  store.close();
});

test('HTTP 500 and 429 retry, they do not flag the sale', async () => {
  let n = 0;
  const { store, engine } = setup(() => ({ status: ++n === 1 ? 500 : 429 }));
  store.putSale(sale('req-0001-aaaa'));
  store.putSale(sale('req-0002-bbbb', { created_at: '2026-12-23T10:01:00.000Z' }));
  engine.setAuth(AUTH);
  const r = await engine.runOnce();
  assert.equal(r.retrying, 2);
  assert.deepEqual(store.listSales('t1', 'u1').map((x) => x.state), ['pending', 'pending']);
  assert.equal(engine.status().next_retry_at !== null, true);
  store.close();
});

test('a conflict (409) flags the sale for review, keeps it whole and does not retry it', async () => {
  const { store, server, engine } = setup(() => ({ status: 409, body: { detail: { code: 'STOCK_CONFLICT', message: 'Not enough stock', sync_event_id: 'ev-9' } } }));
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth(AUTH);
  const r = await engine.runOnce();
  assert.equal(r.needsAttention, 1);
  const row = store.listSales('t1', 'u1')[0];
  assert.equal(row.state, 'needs_attention');
  assert.equal(row.last_error_code, 'STOCK_CONFLICT');
  assert.equal(row.sync_event_id, 'ev-9');
  assert.equal((row.payload as { total: number }).total, 4);
  await engine.runOnce();
  assert.equal(server.calls.length, 1, 'a flagged sale waits for a person, it is not re-sent by itself');
  assert.equal(store.counts().needs_attention, 1);
  store.close();
});

test('401 stops the run, forgets the token, and keeps the sale without counting a try', async () => {
  const { store, server, engine } = setup(() => ({ status: 401 }));
  store.putSale(sale('req-0001-aaaa'));
  store.putSale(sale('req-0002-bbbb', { created_at: '2026-12-23T10:01:00.000Z' }));
  engine.setAuth(AUTH);
  const r = await engine.runOnce();
  assert.equal(r.stoppedFor, 'signin_required');
  assert.equal(server.calls.length, 1, 'stops at the first refusal');
  assert.equal(engine.status().state, 'signin_required');
  const rows = store.listSales('t1', 'u1');
  assert.deepEqual(rows.map((x) => [x.state, x.retry_count]), [['pending', 0], ['pending', 0]]);
  await engine.runOnce();
  assert.equal(server.calls.length, 1, 'no token, no request');
  store.close();
});

test('423 (till locked on the server) pauses without touching the sale', async () => {
  const { store, engine } = setup(() => ({ status: 423 }));
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth(AUTH);
  const r = await engine.runOnce();
  assert.equal(r.stoppedFor, 'till_locked');
  const row = store.listSales('t1', 'u1')[0];
  assert.equal(row.state, 'pending');
  assert.equal(row.retry_count, 0);
  store.close();
});

test('the till operator token is sent when the page handed one over', async () => {
  const { store, server, engine } = setup(() => OK());
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth({ ...AUTH, operatorToken: 'op.tok.123456789' });
  await engine.runOnce();
  assert.equal(server.calls[0].headers['X-Pos-Operator'], 'op.tok.123456789');
  store.close();
});

test('a 200 without a sale id is not trusted as saved', async () => {
  const { store, engine } = setup(() => ({ status: 200, body: { data: {} } }));
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth(AUTH);
  await engine.runOnce();
  const row = store.listSales('t1', 'u1')[0];
  assert.equal(row.state, 'pending');
  assert.equal(row.last_error_code, 'SYNC_UNCONFIRMED');
  store.close();
});

test('a sale left "syncing" by a crash is sent again after restart, and the server sees the same request id', async () => {
  const dir = tmp();
  let store = OfflineStore.open(dir, KEY).store;
  store.putSale(sale('req-0001-aaaa'));
  const crashed = new SyncEngine({ store: () => store, baseUrl: 'http://x/api/v1', fetchFn: (async () => { store.close(); throw new Error('process died'); }) as unknown as typeof fetch });
  crashed.setAuth(AUTH);
  await crashed.runOnce().catch(() => undefined);
  // hard stop: reopen without a clean shutdown of the engine
  store = OfflineStore.open(dir, KEY).store;
  assert.equal(store.listSales('t1', 'u1')[0].state, 'pending', 'syncing goes back to pending on open');
  const server = fakeServer(() => OK());
  const engine = new SyncEngine({ store: () => store, baseUrl: 'http://x/api/v1', fetchFn: server.fetchFn });
  engine.setAuth(AUTH);
  assert.equal((await engine.runOnce()).synced, 1);
  assert.equal(server.calls[0].body.client_request_id, 'req-0001-aaaa');
  store.close();
});

test('two overlapping runs send a sale once', async () => {
  const { store, server, engine } = setup(() => OK());
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth(AUTH);
  await Promise.all([engine.runOnce(), engine.runOnce(), engine.runOnce()]);
  assert.equal(server.calls.length, 1);
  store.close();
});

test('quotes go to the quotation route without a total', () => {
  const body = requestBody(sale('req-0001-aaaa', { kind: 'quote', payload: { lines: [], total: 5 } }) as never);
  assert.equal('total' in body, false);
  assert.equal(body.client_request_id, 'req-0001-aaaa');
});

test('the access token is never written to the database or the log', async () => {
  const logs: string[] = [];
  const dir = tmp();
  const store = OfflineStore.open(dir, KEY).store;
  const engine = new SyncEngine({ store: () => store, baseUrl: 'http://x/api/v1', fetchFn: fakeServer(() => OK()).fetchFn, log: (_l, m) => logs.push(m) });
  store.putSale(sale('req-0001-aaaa'));
  engine.setAuth({ ...AUTH, accessToken: 'SECRET-TOKEN-VALUE-0123456789' });
  await engine.runOnce();
  store.close();
  const files = fs.readdirSync(dir).filter((f) => f.startsWith('offline.db'));
  for (const f of files) assert.equal(fs.readFileSync(path.join(dir, f)).includes(Buffer.from('SECRET-TOKEN-VALUE')), false);
  assert.equal(logs.join('\n').includes('SECRET-TOKEN-VALUE'), false);
});

import { parseSyncAuth } from '../electron/sync/auth';
test('credentials from the page are shape-checked before the engine uses them', () => {
  const good = { accessToken: 'a.b.c-0123456789abcdef', tenantId: 't1', userId: 'u1', operatorToken: null, tillLocked: false };
  assert.deepEqual(parseSyncAuth(good), good);
  assert.equal(parseSyncAuth({ ...good, accessToken: 'short' }), null);
  assert.equal(parseSyncAuth({ ...good, accessToken: 'has space in it 0123456789' }), null);
  assert.equal(parseSyncAuth({ ...good, tenantId: '' }), null);
  assert.equal(parseSyncAuth({ ...good, userId: 'x'.repeat(65) }), null);
  assert.equal(parseSyncAuth({ ...good, operatorToken: 'bad token' }), null);
  assert.equal(parseSyncAuth('nope'), null);
  assert.equal(parseSyncAuth(null), null);
  assert.equal(parseSyncAuth({ ...good, tillLocked: 'yes' })?.tillLocked, false);
});

test('a sale without a grant sends none; a resolution event is passed through; signing out makes sync wait for a sign-in', async () => {
  const { store, server, engine } = setup(() => OK());
  store.putSale(sale('req-0002-bbbb', { grant_id: null, resolution_event_id: 'evt-9' }));
  engine.setAuth(AUTH);
  await engine.runOnce();
  const body = server.calls[0].body;
  assert.equal('offline_grant_id' in body, false);
  assert.equal(body.resolution_event_id, 'evt-9');
  engine.setAuth(null);
  assert.equal(engine.status().state, 'signin_required');
  const idle = await engine.runOnce();
  assert.equal(idle.sent, 0);
  store.close();
});

test('the periodic timer starts once, runs the engine, and stop() ends it', async () => {
  const { store, server, engine } = setup(() => OK());
  store.putSale(sale('req-0003-cccc'));
  engine.setAuth(AUTH);
  engine.start(40);
  engine.start(40); // a second start is ignored
  await new Promise((r) => setTimeout(r, 250));
  engine.stop();
  const n = server.calls.length;
  assert.equal(n >= 1, true);
  await new Promise((r) => setTimeout(r, 150));
  assert.equal(server.calls.length, n, 'nothing runs after stop');
  store.close();
});

test('a timer-driven run on a database that has closed is logged and does not become an unhandled rejection', async () => {
  const dir = tmp();
  const store = OfflineStore.open(dir, KEY).store;
  const lines: string[] = [];
  const engine = new SyncEngine({ store: () => store, baseUrl: 'http://x/api/v1', fetchFn: (async () => new Response('{}')) as unknown as typeof fetch, log: (_l, m) => void lines.push(m) });
  store.putSale(sale('req-0004-dddd'));
  store.close();
  let unhandled = 0;
  const onUnhandled = () => (unhandled += 1);
  process.on('unhandledRejection', onUnhandled);
  engine.setAuth(AUTH); // schedules a run, which will find the database closed
  await new Promise((r) => setTimeout(r, 700));
  process.off('unhandledRejection', onUnhandled);
  assert.equal(unhandled, 0);
  assert.equal(lines.some((m) => m.startsWith('sync run failed')), true);
  assert.equal(engine.status().state === 'error' || engine.status().state === 'signin_required' || engine.status().state === 'idle', true);
  engine.stop();
});
