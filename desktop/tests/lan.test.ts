import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { CA_PATH, INSTALL_PATH, caFingerprint, lanAddresses, normaliseAddress, startLanProxy, type LanProxy } from '../electron/services/lanProxy';
import { ensureLanCert } from '../electron/services/lanCert';
import { DEFAULT_SETTINGS, loadSettings, saveSettings } from '../electron/services/settings';

const SECRET = crypto.randomBytes(32).toString('hex');
const toolsPy = path.join(__dirname, '..', '..', '..', 'backend', 'local_tools.py');
const python = process.env.PYTHON || 'python';

function certIn(dir: string, names: string[]): { key: string; cert: string; ca: string } {
  execFileSync(python, [toolsPy, 'cert', dir, ...names], { stdio: 'pipe' });
  return { key: fs.readFileSync(path.join(dir, 'key.pem'), 'utf8'), cert: fs.readFileSync(path.join(dir, 'cert.pem'), 'utf8'), ca: fs.readFileSync(path.join(dir, 'ca.pem'), 'utf8') };
}

/** A stand-in for the built-in web server: it echoes what it was sent, and can redirect. */
function upstream(): Promise<{ server: http.Server; port: number }> {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      if (req.url === '/redirect') {
        res.writeHead(307, { Location: `http://127.0.0.1:${(server.address() as { port: number }).port}/next` });
        return res.end();
      }
      let body = '';
      req.on('data', (c) => (body += c));
      req.on('end', () => {
        res.writeHead(200, { 'Content-Type': 'application/json', Connection: 'keep-alive' });
        res.end(JSON.stringify({ headers: req.headers, url: req.url, method: req.method, body }));
      });
    });
    server.listen(0, '127.0.0.1', () => resolve({ server, port: (server.address() as { port: number }).port }));
  });
}

function call(port: number, opts: { path?: string; method?: string; headers?: Record<string, string>; body?: string } = {}): Promise<{ status: number; headers: http.IncomingHttpHeaders; text: string }> {
  return new Promise((resolve, reject) => {
    const req = https.request({ host: '127.0.0.1', port, path: opts.path ?? '/', method: opts.method ?? 'GET', headers: opts.headers, rejectUnauthorized: false, agent: false }, (res) => {
      let text = '';
      res.on('data', (c) => (text += c));
      res.on('end', () => resolve({ status: res.statusCode ?? 0, headers: res.headers, text }));
    });
    req.on('error', reject);
    req.end(opts.body);
  });
}

async function withProxy(over: Partial<Parameters<typeof startLanProxy>[0]>, run: (p: LanProxy, up: number) => Promise<void>): Promise<void> {
  const up = await upstream();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lan-'));
  const { key, cert, ca } = certIn(dir, ['127.0.0.1']);
  const proxy = await startLanProxy({ port: 0, bind: '127.0.0.1', upstreamPort: up.port, secret: SECRET, key, cert, ca, maxDevices: 3, ...over });
  try {
    await run(proxy, up.port);
  } finally {
    await proxy.stop();
    up.server.closeAllConnections();
    up.server.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

test('a request is forwarded with the launch secret, the local host and the real client address', async () => {
  await withProxy({}, async (proxy, upPort) => {
    const r = await call(proxy.port, {
      path: '/api/v1/ping?x=1', method: 'POST', body: 'hello',
      // A device trying to be someone else, or to supply its own secret:
      headers: { 'x-ribdigi-desktop': 'forged', 'x-forwarded-for': '8.8.8.8', 'x-real-ip': '8.8.8.8', origin: 'https://192.168.1.50:47832', referer: 'https://192.168.1.50:47832/sales?a=1' },
    });
    assert.equal(r.status, 200);
    const seen = JSON.parse(r.text);
    assert.equal(seen.headers['x-ribdigi-desktop'], SECRET);
    assert.equal(seen.headers.host, `127.0.0.1:${upPort}`);
    assert.equal(seen.headers['x-forwarded-for'], '127.0.0.1'); // not 8.8.8.8
    assert.equal(seen.headers['x-real-ip'], undefined);
    assert.equal(seen.headers['x-forwarded-proto'], 'https');
    assert.equal(seen.headers.origin, `http://127.0.0.1:${upPort}`);
    assert.equal(seen.headers.referer, `http://127.0.0.1:${upPort}/sales?a=1`);
    assert.equal(seen.url, '/api/v1/ping?x=1');
    assert.equal(seen.body, 'hello');
  });
});

test('a redirect never sends a phone to 127.0.0.1', async () => {
  await withProxy({}, async (proxy) => {
    const r = await call(proxy.port, { path: '/redirect', headers: { host: '192.168.1.20:47832' } });
    assert.equal(r.status, 307);
    assert.equal(r.headers.location, 'https://192.168.1.20:47832/next');
  });
});

test('only shop-network addresses are served; the internet is refused', async () => {
  for (const ip of ['8.8.8.8', '203.0.113.9', '::ffff:1.2.3.4', '2001:db8::1', '']) {
    await withProxy({ addressOf: () => ip }, async (proxy) => {
      const r = await call(proxy.port);
      assert.equal(r.status, 403, ip);
      assert.match(r.text, /shop network/);
    });
  }
  for (const ip of ['192.168.1.50', '10.1.2.3', '172.20.0.5', '::ffff:192.168.0.9', '127.0.0.1']) {
    await withProxy({ addressOf: () => ip }, async (proxy) => {
      assert.equal((await call(proxy.port)).status, 200, ip);
    });
  }
});

test('the number of different devices is limited, and a device already connected is never turned away', async () => {
  let clock = 1_000_000;
  let from = '192.168.1.11';
  await withProxy({ maxDevices: 2, addressOf: () => from, now: () => clock }, async (proxy) => {
    assert.equal((await call(proxy.port)).status, 200);
    from = '192.168.1.12';
    assert.equal((await call(proxy.port)).status, 200);
    from = '192.168.1.13';
    const third = await call(proxy.port);
    assert.equal(third.status, 503);
    assert.match(third.text, /limit is 2/);
    from = '192.168.1.11';
    assert.equal((await call(proxy.port)).status, 200); // already known
    assert.deepEqual(proxy.devices().sort(), ['192.168.1.11', '192.168.1.12']);
    clock += 16 * 60_000; // idle devices drop off after 15 minutes
    from = '192.168.1.13';
    assert.equal((await call(proxy.port)).status, 200);
    assert.deepEqual(proxy.devices(), ['192.168.1.13']);
  });
});

test('plain http typed by mistake gets a redirect to https, never the page, and never from outside the shop network', async () => {
  await withProxy({}, async (proxy) => {
    const plain = (path: string, host: string) => new Promise<{ status: number; location?: string; body: string }>((resolve, reject) => {
      const req = http.request({ host: '127.0.0.1', port: proxy.port, path, headers: { host }, agent: false }, (res) => {
        let body = '';
        res.on('data', (c) => (body += c));
        res.on('end', () => resolve({ status: res.statusCode ?? 0, location: res.headers.location, body }));
      });
      req.on('error', reject);
      req.end();
    });
    const r = await plain('/sales?x=1', '192.168.1.20:47833');
    assert.equal(r.status, 308);
    assert.equal(r.location, 'https://192.168.1.20:47833/sales?x=1');
    assert.equal(r.body, '');
    assert.equal((await plain('//evil.example/x', '192.168.1.20:47833')).location, 'https://192.168.1.20:47833/'); // never an open redirect
    // https still works on the same port afterwards
    assert.equal((await call(proxy.port)).status, 200);
  });
  await withProxy({ addressOf: () => '8.8.8.8' }, async (proxy) => {
    const status = await new Promise<number>((resolve, reject) => {
      const req = http.request({ host: '127.0.0.1', port: proxy.port, path: '/', agent: false }, (res) => resolve(res.statusCode ?? 0));
      req.on('error', reject);
      req.end();
    });
    assert.equal(status, 403);
  });
});

test('address helpers', () => {
  assert.equal(normaliseAddress('::ffff:192.168.1.5'), '192.168.1.5');
  const found = lanAddresses({
    Ethernet: [{ address: '192.168.1.20', family: 'IPv4', internal: false } as never],
    Loopback: [{ address: '127.0.0.1', family: 'IPv4', internal: true } as never],
    Public: [{ address: '41.0.0.5', family: 'IPv4', internal: false } as never],
    V6: [{ address: 'fe80::1', family: 'IPv6', internal: false } as never],
  });
  assert.deepEqual(found, ['192.168.1.20']);
});

test('the certificate names this PC\'s addresses, is reused, and is made again when the addresses change', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lancert-'));
  let made = 0;
  const run = async (args: string[]) => {
    made += 1;
    execFileSync(python, [toolsPy, 'cert', ...args], { stdio: 'pipe' });
  };
  const first = await ensureLanCert(dir, ['192.168.1.20', 'localhost'], run);
  const x = new crypto.X509Certificate(first.cert);
  assert.match(x.subjectAltName ?? '', /IP Address:192\.168\.1\.20/);
  assert.match(x.subjectAltName ?? '', /DNS:localhost/);
  await ensureLanCert(dir, ['localhost', '192.168.1.20'], run);
  assert.equal(made, 1); // same names (any order): reused
  const moved = await ensureLanCert(dir, ['192.168.1.99', 'localhost'], run);
  assert.equal(made, 2);
  assert.match(new crypto.X509Certificate(moved.cert).subjectAltName ?? '', /192\.168\.1\.99/);
  assert.equal(moved.ca, first.ca, 'devices that trusted the authority keep trusting it after the address changes');
  assert.ok(new crypto.X509Certificate(moved.cert).verify(new crypto.X509Certificate(moved.ca).publicKey));
  // About to expire: made again.
  await ensureLanCert(dir, ['192.168.1.99', 'localhost'], run, Date.now() + 5 * 365 * 86_400_000);
  assert.equal(made, 3);
  fs.rmSync(dir, { recursive: true, force: true });
});

test('the network door is off by default and the setting is remembered', () => {
  assert.equal(DEFAULT_SETTINGS.lanEnabled, false);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lanset-'));
  assert.equal(loadSettings(dir).lanEnabled, false);
  saveSettings(dir, { ...DEFAULT_SETTINGS, lanEnabled: true });
  assert.equal(loadSettings(dir).lanEnabled, true);
  fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ lanEnabled: 'yes' }));
  assert.equal(loadSettings(dir).lanEnabled, false); // only a real true turns it on
  fs.rmSync(dir, { recursive: true, force: true });
});


test('the certificate is genuinely valid: a client that trusts only the shop authority connects with full checking on', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lanca-'));
  const { key, cert, ca } = certIn(dir, ['127.0.0.1', 'localhost']);
  const up = await upstream();
  const proxy = await startLanProxy({ port: 0, bind: '127.0.0.1', upstreamPort: up.port, secret: SECRET, key, cert, ca, maxDevices: 3 });
  const strict = (host: string, trust?: string) => new Promise<number | string>((resolve) => {
    const req = https.request({ host: '127.0.0.1', servername: host, port: proxy.port, path: '/', ca: trust, agent: false, rejectUnauthorized: true }, (res) => resolve(res.statusCode ?? 0));
    req.on('error', (e) => resolve((e as NodeJS.ErrnoException).code || e.message));
    req.end();
  });
  try {
    assert.equal(await strict('127.0.0.1', ca), 200);
    assert.notEqual(await strict('127.0.0.1'), 200); // without installing the authority the browser still warns
    assert.notEqual(await strict('192.168.9.9', ca), 200); // a name the certificate does not carry
    // The authority itself may only vouch for private addresses: a certificate for a public one does not verify.
    const other = fs.mkdtempSync(path.join(os.tmpdir(), 'lanca2-'));
    execFileSync(python, [toolsPy, 'cert', other, '8.8.8.8'], { stdio: 'pipe' });
    const leaf = new crypto.X509Certificate(fs.readFileSync(path.join(other, 'cert.pem')));
    const authority = new crypto.X509Certificate(fs.readFileSync(path.join(other, 'ca.pem')));
    assert.ok(leaf.verify(authority.publicKey)); // signed by it, but a validating client refuses the name:
    const check = (() => { try { execFileSync('openssl', ['verify', '-CAfile', path.join(other, 'ca.pem'), path.join(other, 'cert.pem')], { stdio: 'pipe' }); return 'ok'; } catch (e) { return String((e as { stdout?: Buffer }).stdout); } })();
    assert.notEqual(check, 'ok', 'permitted-subtree violation expected');
    fs.rmSync(other, { recursive: true, force: true });
  } finally {
    await proxy.stop();
    up.server.closeAllConnections();
    up.server.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('the authority is offered for download, on https and on plain http, only to the shop network', async () => {
  await withProxy({}, async (proxy) => {
    const viaHttps = await call(proxy.port, { path: CA_PATH });
    assert.equal(viaHttps.status, 200);
    assert.equal(viaHttps.headers['content-type'], 'application/x-x509-ca-cert');
    assert.match(viaHttps.text, /BEGIN CERTIFICATE/);
    assert.doesNotMatch(viaHttps.text, /PRIVATE KEY/);
    const fp = caFingerprint(viaHttps.text);
    const page = await call(proxy.port, { path: INSTALL_PATH });
    assert.equal(page.status, 200);
    assert.ok(page.text.includes(fp), 'the page shows the same security number');
    assert.match(String(page.headers['content-security-policy']), /default-src 'none'/);
    const plain = await new Promise<{ status: number; text: string }>((resolve, reject) => {
      const req = http.request({ host: '127.0.0.1', port: proxy.port, path: CA_PATH, agent: false }, (res) => { let t = ''; res.on('data', (c) => (t += c)); res.on('end', () => resolve({ status: res.statusCode ?? 0, text: t })); });
      req.on('error', reject);
      req.end();
    });
    assert.equal(plain.status, 200);
    assert.equal(plain.text, viaHttps.text);
  });
  await withProxy({ addressOf: () => '8.8.8.8' }, async (proxy) => {
    assert.equal((await call(proxy.port, { path: CA_PATH })).status, 403);
    assert.equal((await call(proxy.port, { path: INSTALL_PATH })).status, 403);
  });
});
