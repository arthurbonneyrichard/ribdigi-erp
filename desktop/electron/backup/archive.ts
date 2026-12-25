/**
 * The backup file of the lifetime edition: one password-protected file a customer can keep on a USB stick or in cloud storage
 * and restore on another computer.
 *
 *   "RIBBAK1\n" | salt(16) | iv(12) | AES-256-GCM( gzip( [u32 header length][header JSON][file bytes...] ) ) | tag(16)
 *
 * The key comes from the password with scrypt. A wrong password and a damaged file both fail the GCM check, so a restore
 * never starts from half-readable data. The company's own secret keys travel inside (they are needed to read stored
 * secrets), which is why the file is encrypted and the password must be kept safe: lost password = lost backup.
 */
import crypto from 'node:crypto';
import zlib from 'node:zlib';

export const MAGIC = Buffer.from('RIBBAK1\n');
export const FORMAT = 1;
export const MIN_PASSWORD = 8;

export type BackupMeta = { format: number; slug: string; company: string; appVersion: string; createdAt: string; /** 'lifetime-export' = made to be imported into the Ribdigi server; absent = an ordinary backup. */ kind?: 'lifetime-export' };
export type BackupFile = { name: string; data: Buffer };

const SCRYPT = { N: 1 << 15, r: 8, p: 1, maxmem: 128 * 1024 * 1024 };
const key = (password: string, salt: Buffer) => crypto.scryptSync(password.normalize('NFC'), salt, 32, SCRYPT);

/** Names stay inside the data folder: no drive letters, no "..", no absolute paths. */
export function safeName(name: string): boolean {
  return (
    name.length > 0 &&
    name.length < 260 &&
    !name.includes('\\') &&
    !name.startsWith('/') &&
    !/^[A-Za-z]:/.test(name) &&
    !name.split('/').some((p) => p === '' || p === '.' || p === '..')
  );
}

export function pack(meta: BackupMeta, files: BackupFile[], password: string): Buffer {
  if (password.length < MIN_PASSWORD) throw new Error(`The password must have at least ${MIN_PASSWORD} characters.`);
  for (const f of files) if (!safeName(f.name)) throw new Error(`Unsafe file name in backup: ${f.name}`);
  const header = Buffer.from(JSON.stringify({ meta, files: files.map((f) => ({ name: f.name, size: f.data.length })) }), 'utf8');
  const len = Buffer.alloc(4);
  len.writeUInt32BE(header.length);
  const body = zlib.gzipSync(Buffer.concat([len, header, ...files.map((f) => f.data)]));
  const salt = crypto.randomBytes(16);
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', key(password, salt), iv);
  const enc = Buffer.concat([cipher.update(body), cipher.final()]);
  return Buffer.concat([MAGIC, salt, iv, enc, cipher.getAuthTag()]);
}

export type Unpacked = { ok: true; meta: BackupMeta; files: BackupFile[] } | { ok: false; reason: 'not-a-backup' | 'wrong-password-or-damaged' | 'unsupported' };

export function unpack(file: Buffer, password: string): Unpacked {
  if (file.length < MAGIC.length + 16 + 12 + 16 || !file.subarray(0, MAGIC.length).equals(MAGIC)) return { ok: false, reason: 'not-a-backup' };
  const salt = file.subarray(MAGIC.length, MAGIC.length + 16);
  const iv = file.subarray(MAGIC.length + 16, MAGIC.length + 28);
  const tag = file.subarray(file.length - 16);
  const enc = file.subarray(MAGIC.length + 28, file.length - 16);
  let plain: Buffer;
  try {
    const d = crypto.createDecipheriv('aes-256-gcm', key(password, salt), iv);
    d.setAuthTag(tag);
    plain = zlib.gunzipSync(Buffer.concat([d.update(enc), d.final()]));
  } catch {
    return { ok: false, reason: 'wrong-password-or-damaged' };
  }
  try {
    const hl = plain.readUInt32BE(0);
    const h = JSON.parse(plain.subarray(4, 4 + hl).toString('utf8')) as { meta: BackupMeta; files: { name: string; size: number }[] };
    if (h.meta.format !== FORMAT) return { ok: false, reason: 'unsupported' };
    let at = 4 + hl;
    const files: BackupFile[] = [];
    for (const f of h.files) {
      if (!safeName(f.name) || !Number.isInteger(f.size) || f.size < 0 || at + f.size > plain.length) return { ok: false, reason: 'wrong-password-or-damaged' };
      files.push({ name: f.name, data: plain.subarray(at, at + f.size) });
      at += f.size;
    }
    return { ok: true, meta: h.meta, files };
  } catch {
    return { ok: false, reason: 'wrong-password-or-damaged' };
  }
}
