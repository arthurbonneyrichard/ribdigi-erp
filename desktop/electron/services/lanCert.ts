/**
 * The self-signed certificate for the shop network. It is made once with the bundled Python (Node cannot make one), kept in
 * the app's own data folder, and made again only when this PC's network addresses change or it is about to expire.
 * The private key never leaves the PC and is never sent anywhere.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

/** `ca` is the shop's own certificate authority (public part): the file other devices install once to trust the door. */
export type LanCert = { key: string; cert: string; ca: string };
const DAY = 86_400_000;

function sameNames(a: string[], b: string[]): boolean {
  return a.length === b.length && [...a].sort().every((n, i) => n === [...b].sort()[i]);
}

/** `run` gets the arguments after `local_tools.py cert`: the folder, then every address or name to put on the certificate. */
export async function ensureLanCert(dir: string, names: string[], run: (args: string[]) => Promise<void>, now = Date.now()): Promise<LanCert> {
  const keyFile = path.join(dir, 'key.pem');
  const certFile = path.join(dir, 'cert.pem');
  const caFile = path.join(dir, 'ca.pem');
  const metaFile = path.join(dir, 'names.json');
  const fresh = (): boolean => {
    try {
      const saved = JSON.parse(fs.readFileSync(metaFile, 'utf8')) as { names?: string[]; v?: number };
      if (saved.v !== 2 || !fs.existsSync(caFile) || !Array.isArray(saved.names) || !sameNames(saved.names, names)) return false;
      const x = new crypto.X509Certificate(fs.readFileSync(certFile));
      return Date.parse(x.validTo) - now > 30 * DAY;
    } catch {
      return false;
    }
  };
  if (!fresh()) {
    fs.mkdirSync(dir, { recursive: true });
    await run([dir, ...names]);
    if (!fs.existsSync(keyFile) || !fs.existsSync(certFile) || !fs.existsSync(caFile)) throw new Error('The certificate for the shop network could not be made.');
    fs.writeFileSync(metaFile, JSON.stringify({ v: 2, names }), 'utf8');
  }
  return { key: fs.readFileSync(keyFile, 'utf8'), cert: fs.readFileSync(certFile, 'utf8'), ca: fs.readFileSync(caFile, 'utf8') };
}
