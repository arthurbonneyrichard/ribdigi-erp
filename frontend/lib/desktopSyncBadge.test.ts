import assert from 'node:assert/strict';
import test from 'node:test';
import { syncBadgeText } from './desktopSyncText';
import type { DesktopSyncStatus } from './desktop';

const base: DesktopSyncStatus = { state: 'idle', pending: 0, needs_attention: 0, synced: 5, last_sync_at: null, last_error: null, next_retry_at: null };

test('says nothing when nothing is waiting, however many are already synced', () => {
  assert.equal(syncBadgeText(null), null);
  assert.equal(syncBadgeText(base), null);
  assert.equal(syncBadgeText({ ...base, state: 'error', last_error: 'x' }), null);
});

test('waiting sales are described by why they are waiting', () => {
  assert.match(syncBadgeText({ ...base, pending: 1, state: 'signin_required' })!.text, /1 sale is waiting.*Sign in to send it/);
  assert.match(syncBadgeText({ ...base, pending: 3, state: 'till_locked' })!.text, /3 sales are waiting.*Unlock the till/);
  assert.match(syncBadgeText({ ...base, pending: 2, state: 'offline' })!.text, /internet is back/);
  assert.match(syncBadgeText({ ...base, pending: 2, state: 'error' })!.text, /try again/);
  assert.match(syncBadgeText({ ...base, pending: 2, state: 'running' })!.text, /^Sending 2 sales/);
  assert.match(syncBadgeText({ ...base, pending: 2, state: 'idle' })!.text, /waiting on this PC to be sent/);
});

test('sales needing a decision come first and never say sent', () => {
  const m = syncBadgeText({ ...base, pending: 4, needs_attention: 1, state: 'idle' })!;
  assert.equal(m.tone, 'attention');
  assert.match(m.text, /1 sale needs your decision/);
  assert.doesNotMatch(m.text, /\bsent\b/);
});
