import assert from 'node:assert/strict';
import test from 'node:test';
import { RETRY_WINDOW_MS, isGuardedWrite, keyFor, settle, slotFor } from './retryKey';

test('guards money and stock writes only', () => {
  assert.equal(isGuardedWrite('post', '/sales/payments'), true);
  assert.equal(isGuardedWrite('POST', '/sales/invoices/abc/post'), true);
  assert.equal(isGuardedWrite('POST', '/inventory/adjust/abc?x=1'), true);
  assert.equal(isGuardedWrite('POST', '/pos/layaways/abc/payments'), true);
  assert.equal(isGuardedWrite('GET', '/sales/payments'), false);
  assert.equal(isGuardedWrite('POST', '/sales/payments/abc/send'), false);
  // Till sales already carry their own client_request_id.
  assert.equal(isGuardedWrite('POST', '/pos/sales'), false);
});

test('an unanswered attempt reuses its key; a clear answer drops it', () => {
  const slot = slotFor('t1', '/sales/payments', '{"amount":20}');
  const key = keyFor(slot, 1000);
  assert.equal(keyFor(slot, 2000), key);
  settle(slot, 502);
  assert.equal(keyFor(slot, 3000), key);
  settle(slot, 409, 'IDEMPOTENCY_UNCONFIRMED');
  assert.equal(keyFor(slot, 3500), key);
  settle(slot, 200);
  const second = keyFor(slot, 4000);
  assert.notEqual(second, key);
  settle(slot, 422);
  assert.notEqual(keyFor(slot, 5000), second);
});

test('different bodies and companies never share a key, and old keys expire', () => {
  const a = slotFor('t1', '/sales/payments', '{"amount":50}');
  assert.notEqual(a, slotFor('t1', '/sales/payments', '{"amount":21}'));
  assert.notEqual(a, slotFor('t2', '/sales/payments', '{"amount":50}'));
  const key = keyFor(a, 0);
  assert.notEqual(keyFor(a, RETRY_WINDOW_MS + 1), key);
});
