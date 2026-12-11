import assert from 'node:assert/strict';
import test from 'node:test';
import { describeDevice, type DeviceFacts } from './deviceHealth';

const facts = (extra: Partial<DeviceFacts> = {}): DeviceFacts => ({
  browserOnline: true, server: 'online', waiting: 0, needsAttention: 0, storage: true, ...extra,
});
const by = (f: DeviceFacts) => Object.fromEntries(describeDevice(f).map((i) => [i.key, i]));

test("the device's network and the ERP server are told apart", () => {
  const down = by(facts({ server: 'api_down' }));
  assert.deepEqual([down.network.status, down.server.status], ['operational', 'unavailable']);
  assert.match(down.server.detail, /has a network/);
});

test('waiting sales are flagged, an unreadable list is unknown, and a printer is never guessed', () => {
  assert.equal(by(facts({ waiting: 2 })).queue.status, 'degraded');
  assert.equal(by(facts({ waiting: null })).queue.status, 'unknown');
  assert.equal(by(facts()).queue.status, 'operational');
  assert.equal(by(facts())['device-printer'].status, 'unknown');
});
