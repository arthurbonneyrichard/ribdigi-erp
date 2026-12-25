/**
 * The Client edition connects to one main Lifetime computer on the shop network and trusts only that shop.
 *
 * Pairing: the person types the main computer's address; the app downloads the shop's certificate authority from it over plain
 * http (that file is public) and shows its security number. The person compares that number with the one on the main
 * computer. Only after they confirm is it saved. From then on the app accepts the main computer's certificate only when it is
 * signed by exactly that authority, names that address, and is in date. Nothing else, however it looks, is accepted.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { isPrivateAddress } from '../hardware/transport';
import type { DesktopConfig } from './config';

export const DEFAULT_DOOR_PORT = 47833;
export const CA_DOWNLOAD_PATH = '/ribdigi-certificate';

export type Pairing = { host: string; port: number; ca: string; fingerprint: string };

/** "192.168.1.20", "192.168.1.20:47833" or "https://192.168.1.20:47833/". Only a private IPv4 address is accepted. */
export function parseAddress(input: string): { host: string; port: number } {
  const text = input.trim().replace(/^https?:\/\//i, '').replace(/\/.*$/, '');
  const m = /^(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?$/.exec(text);
  if (!m) throw new Error('Type the main computer\'s address as numbers, for example 192.168.1.20');
  if (!isPrivateAddress(m[1])) throw new Error('That is not an address on a shop network (it should start with 192.168, 10 or 172.16 to 172.31).');
  const port = m[2] ? Number(m[2]) : DEFAULT_DOOR_PORT;
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('The port number is not valid.');
  return { host: m[1], port };
}

export function fingerprintOf(caPem: string): string {
  return new crypto.X509Certificate(caPem).fingerprint256;
}

/** Throws unless the text is one CA certificate (never a private key, never a leaf). */
export function checkCaPem(text: string): string {
  if (/PRIVATE KEY/.test(text)) throw new Error('The main computer sent something that is not a certificate.');
  const blocks = text.match(/-----BEGIN CERTIFICATE-----[\s\S]+?-----END CERTIFICATE-----/g) ?? [];
  if (blocks.length !== 1) throw new Error('The main computer did not send one certificate.');
  let x: crypto.X509Certificate;
  try {
    x = new crypto.X509Certificate(blocks[0]);
  } catch {
    throw new Error('The certificate from the main computer could not be read.');
  }
  if (!x.ca) throw new Error('That is not a shop certificate authority.');
  return blocks[0] + '\n';
}

/** Downloads the authority over plain http from a private address. Nothing secret travels in it. */
export function downloadCa(host: string, port: number, timeoutMs = 8000): Promise<string> {
  return new Promise((resolve, reject) => {
    const req = http.request({ host, port, path: CA_DOWNLOAD_PATH, method: 'GET', agent: false, timeout: timeoutMs }, (res) => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', (c: string) => {
        body += c;
        if (body.length > 20_000) req.destroy(new Error('too large'));
      });
      res.on('end', () => {
        try {
          if (res.statusCode !== 200) throw new Error(`The main computer answered ${res.statusCode}. Is "Other devices on this network" turned on there?`);
          resolve(checkCaPem(body));
        } catch (e) {
          reject(e);
        }
      });
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', (e) =>
      reject(new Error(/timeout/.test(e.message) ? 'The main computer did not answer. Check the address, that it is on, and that both are on the same network.' : `Could not reach the main computer (${e.message}).`)),
    );
    req.end();
  });
}

/** True only for a certificate signed by the paired authority that names this address and is in date. */
export function verifyServerCertificate(pairing: Pairing, hostname: string, leafPem: string, now = new Date()): boolean {
  try {
    if (hostname !== pairing.host) return false;
    const ca = new crypto.X509Certificate(pairing.ca);
    if (ca.fingerprint256 !== pairing.fingerprint || !ca.ca) return false;
    const leaf = new crypto.X509Certificate(leafPem);
    if (leaf.ca) return false;
    if (!leaf.verify(ca.publicKey)) return false;
    if (leaf.issuer !== ca.subject) return false;
    if (now < new Date(leaf.validFrom) || now > new Date(leaf.validTo)) return false;
    if (now < new Date(ca.validFrom) || now > new Date(ca.validTo)) return false;
    return leaf.checkIP(hostname) !== undefined;
  } catch {
    return false;
  }
}

export function loadPairing(dir: string): Pairing | null {
  try {
    const raw = JSON.parse(fs.readFileSync(path.join(dir, 'client.json'), 'utf8')) as Partial<Pairing>;
    if (typeof raw.host !== 'string' || typeof raw.ca !== 'string' || typeof raw.port !== 'number') return null;
    const { host, port } = parseAddress(`${raw.host}:${raw.port}`);
    const ca = checkCaPem(raw.ca);
    return { host, port, ca, fingerprint: fingerprintOf(ca) };
  } catch {
    return null;
  }
}

export function savePairing(dir: string, p: Pairing): void {
  fs.mkdirSync(dir, { recursive: true });
  const target = path.join(dir, 'client.json');
  const tmp = `${target}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify({ host: p.host, port: p.port, ca: p.ca }), 'utf8');
  fs.renameSync(tmp, target);
}

export function clientConfig(p: Pairing): DesktopConfig {
  const origin = `https://${p.host}:${p.port}`;
  return { mode: 'remote', erpUrl: `${origin}/`, erpOrigin: origin, localPort: null, allowedOrigins: [origin] };
}

/** Before a main computer is chosen the window has nowhere it may go. */
export function unpairedConfig(): DesktopConfig {
  return { mode: 'remote', erpUrl: 'about:blank', erpOrigin: 'https://pairing.invalid', localPort: null, allowedOrigins: [] };
}
