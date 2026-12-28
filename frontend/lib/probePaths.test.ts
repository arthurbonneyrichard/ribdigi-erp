import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isProbePath, probeLogLine } from './probePaths';

test('secret files and foreign admin pages are probes', () => {
  for (const p of ['/.env', '/.env.production', '/app/.git/config', '/.aws/credentials', '/dump.sql', '/site.bak', '/wp-login.php', '/blog/wp-admin/', '/phpmyadmin']) {
    assert.ok(isProbePath(p), p);
  }
});

test('the app own addresses are not', () => {
  for (const p of ['/', '/pos', '/.well-known/security.txt', '/menu/abc123', '/storefront', '/book/wp-hotel', '/brand/logo-full.png', '/sw.js', '/environment', '/api/v1/.env']) {
    assert.ok(!isProbePath(p), p);
  }
});

test('the log line names the visitor the proxy saw and is capped', () => {
  assert.equal(JSON.parse(probeLogLine('/.env', '1.2.3.4, 35.1.2.3', 1_000_000)!).ip, '35.1.2.3');
  let lines = 1;
  for (let i = 0; i < 100; i += 1) if (probeLogLine('/.env', null, 1_000_001)) lines += 1;
  assert.equal(lines, 30);
  assert.ok(probeLogLine('/.env', null, 1_070_000));
});
