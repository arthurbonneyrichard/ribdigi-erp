import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { probe, resolveEntry, startLocalServer } from '../electron/services/localServer';

test('resolveEntry prefers serve.cjs and fails clearly when nothing is staged', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'web-'));
  assert.throws(() => resolveEntry(dir), /stage-web/);
  fs.writeFileSync(path.join(dir, 'server.js'), '');
  assert.equal(path.basename(resolveEntry(dir)), 'server.js');
  fs.writeFileSync(path.join(dir, 'serve.cjs'), '');
  assert.equal(path.basename(resolveEntry(dir)), 'serve.cjs');
});

test('startLocalServer refuses a port that is already taken', async () => {
  const taken = http.createServer((_q, r) => r.end('x'));
  await new Promise<void>((r) => taken.listen(0, '127.0.0.1', r));
  const port = (taken.address() as { port: number }).port;
  assert.equal(await probe(port), true);
  await assert.rejects(startLocalServer(process.execPath, os.tmpdir(), port), /already in use/);
  taken.close();
});

test('startLocalServer runs a staged server on loopback and stops it', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'web-'));
  fs.writeFileSync(
    path.join(dir, 'server.js'),
    "require('http').createServer((q,r)=>r.end(JSON.stringify({host:process.env.HOSTNAME,run:process.env.ELECTRON_RUN_AS_NODE}))).listen(Number(process.env.PORT), process.env.HOSTNAME);",
  );
  const probeServer = http.createServer();
  await new Promise<void>((r) => probeServer.listen(0, '127.0.0.1', r));
  const port = (probeServer.address() as { port: number }).port;
  await new Promise<void>((r) => probeServer.close(() => r()));
  const srv = await startLocalServer(process.execPath, dir, port);
  assert.equal(await probe(port), true);
  srv.stop();
  await srv.exited;
  assert.equal(await probe(port, 500), false);
});
