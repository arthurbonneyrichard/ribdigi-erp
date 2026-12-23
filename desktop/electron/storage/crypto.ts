/** AES-256-GCM for rows stored in the local database. Format: v1.<iv>.<tag>.<ciphertext>, all base64url. */
import crypto from 'node:crypto';

const PREFIX = 'v1';

export function newKey(): Buffer {
  return crypto.randomBytes(32);
}

export function encryptText(key: Buffer, plain: string): string {
  if (key.length !== 32) throw new Error('Key must be 32 bytes');
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
  const ct = Buffer.concat([cipher.update(plain, 'utf8'), cipher.final()]);
  return [PREFIX, iv.toString('base64url'), cipher.getAuthTag().toString('base64url'), ct.toString('base64url')].join('.');
}

export function decryptText(key: Buffer, packed: string): string {
  const parts = String(packed).split('.');
  if (parts.length !== 4 || parts[0] !== PREFIX) throw new Error('Unknown record format');
  const decipher = crypto.createDecipheriv('aes-256-gcm', key, Buffer.from(parts[1], 'base64url'));
  decipher.setAuthTag(Buffer.from(parts[2], 'base64url'));
  return Buffer.concat([decipher.update(Buffer.from(parts[3], 'base64url')), decipher.final()]).toString('utf8');
}
