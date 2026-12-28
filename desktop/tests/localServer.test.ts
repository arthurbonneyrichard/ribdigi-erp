import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { nodeLauncher, probe, resolveEntry, startLocalServer } from '../electron/services/localServer';

const SECRET = crypto.randomBytes(32).toString('hex');

function freePort(): Promise<number> {
  return new Promise((resolve) => {
    const s = http.createServer();
    s.listen(0, '127.0.0.1', () => {
      const p = (s.address() as { port: number }).port;
      s.close(() => resolve(p));
    });
  });
}

/** A staged web root whose "app" echoes the headers it receives, like the real one would. */
function stagedRoot(): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'web-'));
  fs.copyFileSync(path.join(__dirname, '..', '..', 'resources', 'desktop-entry.cjs'), path.join(dir, ENTRY));
  fs.writeFileSync(
    path.join(dir, 'serve.cjs'),
    "require('http').createServer((q,r)=>r.end(JSON.stringify({headers:q.headers,raw:q.rawHeaders}))).listen(Number(process.env.PORT), process.env.HOSTNAME);",
  );
  return dir;
}
const ENTRY = 'desktop-entry.cjs';

function get(port: number, headers: Record<string, string>): Promise<{ status: number; body: string }> {
  return new Promise((resolve, reject) => {
    http
      .get({ host: '127.0.0.1', port, path: '/', headers }, (res) => {
        let body = '';
        res.on('data', (c) => (body += c));
        res.on('end', () => resolve({ status: res.statusCode ?? 0, body }));
      })
      .on('error', reject);
  });
}

test('resolveEntry fails clearly when nothing is staged', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'web-'));
  assert.throws(() => resolveEntry(dir), /stage-web/);
  fs.writeFileSync(path.join(dir, ENTRY), '');
  assert.equal(path.basename(resolveEntry(dir)), ENTRY);
});

test('startLocalServer refuses a port that is already taken', async () => {
  const taken = http.createServer((_q, r) => r.end('x'));
  await new Promise<void>((r) => taken.listen(0, '127.0.0.1', r));
  const port = (taken.address() as { port: number }).port;
  await assert.rejects(startLocalServer(nodeLauncher(), os.tmpdir(), port, SECRET), /already in use/);
  taken.close();
});

test('the server answers only the desktop window and hides the secret from the app', async () => {
  const root = stagedRoot();
  const port = await freePort();
  const srv = await startLocalServer(nodeLauncher(), root, port, SECRET);
  try {
    assert.equal(await probe(port), true);
    assert.equal((await get(port, {})).status, 403, 'no secret');
    assert.equal((await get(port, { 'x-ribdigi-desktop': 'f'.repeat(64) })).status, 403, 'wrong secret');
    assert.equal((await get(port, { 'x-ribdigi-desktop': 'short' })).status, 403, 'wrong length');
    assert.equal((await get(port, { 'x-ribdigi-desktop': SECRET, host: 'evil.example.com' })).status, 403, 'wrong host');
    const ok = await get(port, { 'x-ribdigi-desktop': SECRET });
    assert.equal(ok.status, 200);
    const seen = JSON.parse(ok.body) as { headers: Record<string, string>; raw: string[] };
    assert.equal(seen.headers['x-ribdigi-desktop'], undefined, 'secret must not reach the app');
    assert.equal(seen.raw.some((h) => h.toLowerCase() === 'x-ribdigi-desktop'), false);
    assert.equal(ok.body.includes(SECRET), false);
  } finally {
    srv.stop();
    await srv.exited;
  }
  assert.equal(await probe(port, 500), false);
});

test('the server will not start without a valid secret', async () => {
  await assert.rejects(startLocalServer(nodeLauncher(), os.tmpdir(), 50999, 'nope'), /Invalid launch secret/);
});
