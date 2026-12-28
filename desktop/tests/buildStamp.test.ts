import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { buildStamp, takeCacheReset } from '../electron/services/buildStamp';

test('the cache is cleared once per installed build, not on every start', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'stamp-'));
  try {
    const a = buildStamp('0.1.0', 1000.4);
    assert.equal(takeCacheReset(dir, a), true); // first run
    assert.equal(takeCacheReset(dir, a), false); // same build again
    const b = buildStamp('0.1.0', 2000); // a new installer with the same version number
    assert.notEqual(a, b);
    assert.equal(takeCacheReset(dir, b), true);
    assert.equal(takeCacheReset(dir, b), false);
    assert.equal(takeCacheReset(dir, buildStamp('0.2.0', 2000)), true); // new version
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
