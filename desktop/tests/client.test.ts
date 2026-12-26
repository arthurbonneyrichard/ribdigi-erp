import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { isRequestAllowed } from '../electron/security/egress';
import { checkCaPem, clientConfig, downloadCa, fingerprintOf, loadPairing, parseAddress, savePairing, verifyServerCertificate, type Pairing } from '../electron/services/clientPairing';

const toolsPy = path.join(__dirname, '..', '..', '..', 'backend', 'local_tools.py');
const python = process.env.PYTHON || 'python';

function shop(names: string[]): { dir: string; ca: string; leaf: string } {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cli-'));
  execFileSync(python, [toolsPy, 'cert', dir, ...names], { stdio: 'pipe' });
  return { dir, ca: fs.readFileSync(path.join(dir, 'ca.pem'), 'utf8'), leaf: fs.readFileSync(path.join(dir, 'cert.pem'), 'utf8') };
}
const pairingFor = (host: string, ca: string): Pairing => ({ host, port: 47833, ca, fingerprint: fingerprintOf(ca) });

test('addresses: only a private IPv4 address, with or without port and scheme', () => {
  assert.deepEqual(parseAddress('192.168.1.104'), { host: '192.168.1.104', port: 47833 });
  assert.deepEqual(parseAddress(' https://10.0.0.5:48000/sales '), { host: '10.0.0.5', port: 48000 });
  for (const bad of ['', 'shop-pc', '8.8.8.8', '41.0.0.5:47833', '192.168.1.1.1', '192.168.1.104:80', '192.168.1.104:99999', 'http://evil.example', '169.254.1.1']) {
    assert.throws(() => parseAddress(bad), /./, bad);
  }
});

test('a certificate is accepted only if it is signed by the paired authority and names the address', () => {
  const a = shop(['192.168.1.104', 'localhost']);
  const p = pairingFor('192.168.1.104', a.ca);
  assert.equal(verifyServerCertificate(p, '192.168.1.104', a.leaf), true);
  assert.equal(verifyServerCertificate(p, '192.168.1.105', a.leaf), false, 'another address');
  assert.equal(verifyServerCertificate(p, 'localhost', a.leaf), false, 'host must be the paired address');
  // Another shop's authority (a neighbour with the same product) is not trusted.
  const b = shop(['192.168.1.104']);
  assert.equal(verifyServerCertificate(p, '192.168.1.104', b.leaf), false, 'signed by a different authority');
  assert.equal(verifyServerCertificate(pairingFor('192.168.1.104', b.ca), '192.168.1.104', a.leaf), false);
  // Out of date.
  assert.equal(verifyServerCertificate(p, '192.168.1.104', a.leaf, new Date(Date.now() + 900 * 86_400_000)), false);
  assert.equal(verifyServerCertificate(p, '192.168.1.104', a.leaf, new Date(Date.now() - 5 * 86_400_000)), false);
  // The authority itself is not a server certificate, and the stored number must match.
  assert.equal(verifyServerCertificate(p, '192.168.1.104', a.ca), false);
  assert.equal(verifyServerCertificate({ ...p, fingerprint: fingerprintOf(b.ca) }, '192.168.1.104', a.leaf), false);
  assert.equal(verifyServerCertificate(p, '192.168.1.104', 'junk'), false);
  // After the main computer's address list changes, the door's new certificate is still accepted (same authority).
  fs.rmSync(path.join(a.dir, 'names.json'), { force: true });
  execFileSync(python, [toolsPy, 'cert', a.dir, '192.168.1.104', '192.168.1.77'], { stdio: 'pipe' });
  assert.equal(fs.readFileSync(path.join(a.dir, 'ca.pem'), 'utf8'), a.ca);
  assert.equal(verifyServerCertificate(p, '192.168.1.104', fs.readFileSync(path.join(a.dir, 'cert.pem'), 'utf8')), true);
});

test('only one CA certificate is accepted from the main computer, never a key or a plain certificate', () => {
  const a = shop(['192.168.1.104']);
  assert.ok(checkCaPem(a.ca).includes('BEGIN CERTIFICATE'));
  assert.throws(() => checkCaPem(a.leaf), /not a shop certificate authority/);
  assert.throws(() => checkCaPem(a.ca + fs.readFileSync(path.join(a.dir, 'ca-key.pem'), 'utf8')), /not a certificate/);
  assert.throws(() => checkCaPem(a.ca + a.ca), /one certificate/);
  assert.throws(() => checkCaPem('hello'), /one certificate/);
});

test('download: gets the authority from the main computer, and reports a door that is off', async () => {
  const a = shop(['127.0.0.1']);
  const door = http.createServer((req, res) => {
    if (req.url === '/ribdigi-certificate') { res.writeHead(200, { 'Content-Type': 'application/x-x509-ca-cert' }); res.end(a.ca); } else { res.writeHead(404); res.end(); }
  });
  await new Promise<void>((r) => door.listen(0, '127.0.0.1', r));
  const port = (door.address() as { port: number }).port;
  try {
    assert.equal(fingerprintOf(await downloadCa('127.0.0.1', port)), fingerprintOf(a.ca));
  } finally {
    door.closeAllConnections();
    door.close();
  }
  await assert.rejects(downloadCa('127.0.0.1', port, 1500), /Could not reach|did not answer/);
  const off = http.createServer((_q, s) => { s.writeHead(404); s.end(); });
  await new Promise<void>((r) => off.listen(0, '127.0.0.1', r));
  try {
    await assert.rejects(downloadCa('127.0.0.1', (off.address() as { port: number }).port), /answered 404/);
  } finally {
    off.closeAllConnections();
    off.close();
  }
});

test('the pairing is saved, reloaded and rebuilt from scratch (the stored number is never trusted)', () => {
  const a = shop(['192.168.1.104']);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'clip-'));
  assert.equal(loadPairing(dir), null);
  savePairing(dir, pairingFor('192.168.1.104', a.ca));
  const back = loadPairing(dir);
  assert.ok(back);
  assert.equal(back.fingerprint, fingerprintOf(a.ca));
  const file = JSON.parse(fs.readFileSync(path.join(dir, 'client.json'), 'utf8'));
  assert.equal(file.fingerprint, undefined);
  fs.writeFileSync(path.join(dir, 'client.json'), JSON.stringify({ host: '8.8.8.8', port: 47833, ca: a.ca }));
  assert.equal(loadPairing(dir), null, 'a public address is refused even if the file is edited');
  fs.writeFileSync(path.join(dir, 'client.json'), 'junk');
  assert.equal(loadPairing(dir), null);
  const cfg = clientConfig(pairingFor('192.168.1.104', a.ca));
  assert.equal(cfg.erpUrl, 'https://192.168.1.104:47833/');
  assert.deepEqual(cfg.allowedOrigins, ['https://192.168.1.104:47833']);
});

test('the client window may reach only the paired main computer on the shop network, nothing else there', () => {
  const origins = ['https://192.168.1.104:47833'];
  assert.equal(isRequestAllowed('https://192.168.1.104:47833/api/v1/me', origins), true);
  assert.equal(isRequestAllowed('https://192.168.1.105:47833/', origins), false);
  assert.equal(isRequestAllowed('https://192.168.1.104:9100/', origins), false);
  assert.equal(isRequestAllowed('http://192.168.1.104:47833/', origins), false);
  assert.equal(isRequestAllowed('https://192.168.1.1/', origins), false);
  assert.equal(isRequestAllowed('https://127.0.0.1:47840/', origins), false);
});
