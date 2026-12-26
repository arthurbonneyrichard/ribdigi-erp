/**
 * The front door for other devices on the shop's own network (Lifetime edition, "Let other devices connect").
 *
 * The ERP itself keeps listening only on this PC (127.0.0.1). This small HTTPS server is the only thing that listens on the
 * network, and it does four things before a request reaches the ERP:
 *   - it refuses anyone who is not on a private (shop) network address, so it can never be used from the internet even if the
 *     router forwards a port by mistake;
 *   - it limits how many different devices may be connected at once;
 *   - it speaks HTTPS only (self-signed), so passwords never cross the wifi in plain text;
 *   - it is the only thing that carries the launch secret, so nothing else on the network can talk to the built-in web server.
 * It always sets the forwarded address itself (a client cannot pretend to be another device), and rewrites redirects so a
 * phone is never sent to "127.0.0.1", which on a phone is the phone itself.
 */
import http from 'node:http';
import crypto from 'node:crypto';
import https from 'node:https';
import net from 'node:net';
import os from 'node:os';
import { isPrivateAddress } from '../hardware/transport';

const SECRET_HEADER = 'x-ribdigi-desktop';
const HOP_BY_HOP = new Set(['connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'proxy-connection', 'te', 'trailer', 'transfer-encoding', 'upgrade']);

export type LanProxyOptions = {
  /** Port to listen on for other devices. */
  port: number;
  /** The built-in web server on this PC (127.0.0.1). */
  upstreamPort: number;
  secret: string;
  key: string | Buffer;
  cert: string | Buffer;
  /** The shop's certificate authority (public part). When given, the door offers it for download so devices can trust it. */
  ca?: string;
  /** Most different devices connected within `activeMinutes`. */
  maxDevices: number;
  activeMinutes?: number;
  bind?: string;
  /** Tests only: where a request came from. */
  addressOf?: (req: http.IncomingMessage) => string;
  now?: () => number;
};

export type LanProxy = {
  port: number;
  stop: () => Promise<void>;
  /** Addresses of the devices seen recently. */
  devices: () => string[];
};

export function normaliseAddress(raw: string | undefined): string {
  return String(raw || '').replace(/^::ffff:/i, '');
}

/** The shop-network addresses of this PC, for telling the person what to type on the other device. */
export function lanAddresses(interfaces: ReturnType<typeof os.networkInterfaces> = os.networkInterfaces()): string[] {
  const out: string[] = [];
  for (const rows of Object.values(interfaces)) {
    for (const row of rows ?? []) {
      if (row.family === 'IPv4' && !row.internal && isPrivateAddress(row.address) && !out.includes(row.address)) out.push(row.address);
    }
  }
  return out;
}

export const CA_PATH = '/ribdigi-certificate';
export const INSTALL_PATH = '/install-certificate';

export function caFingerprint(caPem: string): string {
  return new crypto.X509Certificate(caPem).fingerprint256;
}

function installPage(fingerprint: string): string {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Trust this shop's ERP</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:24px auto;padding:0 16px;color:#10211b}a.b{display:inline-block;background:#4ab012;color:#10211b;padding:12px 18px;border-radius:8px;text-decoration:none;font-weight:600}code{word-break:break-all;font-size:13px}h2{margin-top:28px}</style></head><body>
<h1>Trust this shop's ERP</h1>
<p>This removes the "not secure" warning on this device. Do it once. The certificate can only vouch for addresses on a private (shop) network, never for public websites.</p>
<p><a class="b" href="${CA_PATH}">Download the certificate</a></p>
<p>Check that this matches the number shown on the main computer (Window, then Other devices on this network):<br><code>${fingerprint}</code></p>
<h2>Android</h2><p>Settings, then Security (or Security and privacy), then More security settings, then Encryption and credentials, then Install a certificate, then CA certificate. Choose Install anyway, and pick the downloaded file.</p>
<h2>iPhone and iPad</h2><p>Open this page in Safari and allow the download. Then Settings, then Profile Downloaded, then Install. After that: Settings, then General, then About, then Certificate Trust Settings, and switch on full trust for "Ribdigi ERP shop network".</p>
<h2>Windows</h2><p>Open the downloaded file, choose Install Certificate, Current User, then "Place all certificates in the following store", Trusted Root Certification Authorities.</p>
<h2>Then</h2><p>Close the browser and open the shop address again, starting with <b>https://</b>.</p>
</body></html>`;
}

function serveInstall(req: http.IncomingMessage, res: http.ServerResponse, caPem: string): boolean {
  const path = (req.url || '').split('?')[0];
  if (req.method !== 'GET' && req.method !== 'HEAD') return false;
  const headers = { 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store' };
  if (path === CA_PATH) {
    res.writeHead(200, { ...headers, 'Content-Type': 'application/x-x509-ca-cert', 'Content-Disposition': 'attachment; filename="ribdigi-erp-shop.crt"', 'Content-Length': Buffer.byteLength(caPem) });
    res.end(req.method === 'HEAD' ? undefined : caPem);
    return true;
  }
  if (path === INSTALL_PATH) {
    const html = installPage(caFingerprint(caPem));
    res.writeHead(200, { ...headers, 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'", 'Content-Length': Buffer.byteLength(html) });
    res.end(req.method === 'HEAD' ? undefined : html);
    return true;
  }
  return false;
}

function refuse(res: http.ServerResponse, status: number, text: string): void {
  if (res.headersSent) {
    res.destroy();
    return;
  }
  res.writeHead(status, { 'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': Buffer.byteLength(text), 'X-Content-Type-Options': 'nosniff' });
  res.end(text);
}

export function startLanProxy(opts: LanProxyOptions): Promise<LanProxy> {
  if (!/^[0-9a-f]{64}$/.test(opts.secret)) throw new Error('Invalid launch secret');
  const now = opts.now ?? Date.now;
  const windowMs = (opts.activeMinutes ?? 15) * 60_000;
  const seen = new Map<string, number>();
  const upstreamOrigin = `http://127.0.0.1:${opts.upstreamPort}`;
  const addressOf = opts.addressOf ?? ((req: http.IncomingMessage) => req.socket.remoteAddress ?? '');

  const active = (): string[] => {
    const cutoff = now() - windowMs;
    for (const [ip, at] of seen) if (at < cutoff) seen.delete(ip);
    return [...seen.keys()];
  };

  const server = https.createServer({ key: opts.key, cert: opts.cert, minVersion: 'TLSv1.2' }, (req, res) => {
    const client = normaliseAddress(addressOf(req));
    if (!isPrivateAddress(client)) return refuse(res, 403, 'Only devices on the shop network can connect.');
    if (opts.ca && serveInstall(req, res, opts.ca)) return;
    if (!seen.has(client) && active().length >= opts.maxDevices) {
      return refuse(res, 503, `Too many devices are connected (the limit is ${opts.maxDevices}). Close the ERP on another device and try again.`);
    }
    seen.set(client, now());

    const headers: http.OutgoingHttpHeaders = {};
    for (const [name, value] of Object.entries(req.headers)) {
      const key = name.toLowerCase();
      if (HOP_BY_HOP.has(key) || key === SECRET_HEADER || key.startsWith('x-forwarded-') || key === 'forwarded' || key === 'x-real-ip') continue;
      headers[key] = value;
    }
    headers.host = `127.0.0.1:${opts.upstreamPort}`;
    headers[SECRET_HEADER] = opts.secret;
    headers['x-forwarded-for'] = client;
    headers['x-forwarded-proto'] = 'https';
    if (typeof headers.origin === 'string') headers.origin = upstreamOrigin;
    if (typeof headers.referer === 'string') headers.referer = headers.referer.replace(/^https?:\/\/[^/]+/i, upstreamOrigin);

    const outside = String(req.headers.host || '').replace(/[^A-Za-z0-9.:[\]-]/g, '');
    const up = http.request({ host: '127.0.0.1', port: opts.upstreamPort, method: req.method, path: req.url, headers }, (reply) => {
      const out: http.OutgoingHttpHeaders = {};
      for (const [name, value] of Object.entries(reply.headers)) {
        if (!HOP_BY_HOP.has(name.toLowerCase())) out[name] = value;
      }
      const location = out.location;
      if (typeof location === 'string' && location.startsWith(upstreamOrigin)) out.location = `https://${outside}${location.slice(upstreamOrigin.length)}`;
      out['x-content-type-options'] = 'nosniff';
      res.writeHead(reply.statusCode ?? 502, out);
      reply.pipe(res);
    });
    up.setTimeout(120_000, () => up.destroy(new Error('timeout')));
    up.on('error', () => refuse(res, 502, 'The ERP on the main computer is not responding.'));
    res.on('close', () => up.destroy());
    req.pipe(up);
  });
  server.on('upgrade', (_req, socket) => socket.destroy());
  server.on('clientError', (_err, socket) => socket.destroy());
  server.headersTimeout = 20_000;

  // Phones often drop "https://" from a typed address and try plain http on the same port. Looking at the first byte of a
  // connection (a TLS handshake starts with 0x16) lets plain http get a short redirect to https instead of a silent hang-up.
  const redirector = http.createServer((req, res) => {
    const client = normaliseAddress(addressOf(req));
    if (!isPrivateAddress(client)) return refuse(res, 403, 'Only devices on the shop network can connect.');
    if (opts.ca && serveInstall(req, res, opts.ca)) return; // the certificate has to be reachable before it is trusted
    const host = String(req.headers.host || '').replace(/[^A-Za-z0-9.:[\]-]/g, '');
    if (!host) return refuse(res, 400, 'Use https:// in the address.');
    res.writeHead(308, { Location: `https://${host}${/^\/[^/\\]/.test(req.url || '') || req.url === '/' ? req.url : '/'}`, 'Content-Length': 0, 'X-Content-Type-Options': 'nosniff' });
    res.end();
  });
  redirector.on('clientError', (_err, socket) => socket.destroy());
  const front = net.createServer((socket) => {
    socket.on('error', () => socket.destroy());
    socket.setTimeout(20_000, () => socket.destroy());
    socket.once('data', (chunk) => {
      socket.setTimeout(0);
      socket.pause();
      socket.unshift(chunk);
      (chunk[0] === 0x16 ? server : redirector).emit('connection', socket);
      process.nextTick(() => socket.resume());
    });
  });

  return new Promise((resolve, reject) => {
    front.once('error', reject);
    front.listen(opts.port, opts.bind ?? '0.0.0.0', () => {
      const bound = (front.address() as { port: number }).port;
      resolve({
        port: bound,
        devices: active,
        stop: () => new Promise<void>((done) => {
          server.closeAllConnections();
          redirector.closeAllConnections();
          front.close(() => done());
          front.unref();
        }),
      });
    });
  });
}
