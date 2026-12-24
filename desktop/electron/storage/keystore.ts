/**
 * The database key. It is created once, sealed with the operating system (Windows DPAPI through
 * Electron's safeStorage) and stored next to the database. It is never written in the clear.
 * If the OS cannot seal it, opening the store fails instead of falling back to plain text.
 *
 * Durability: Electron keeps the master key that safeStorage uses in the profile's "Local State" file,
 * and Chromium writes that file about 10 seconds after it is first needed. If the app were killed in
 * that window, a key file sealed with the lost master key could never be opened again, and every sale
 * encrypted with it would be unreadable. So a NEW key is written only after `whenDurable` confirms the
 * master key is on disk. Until then the store is simply not available.
 */
import fs from 'node:fs';
import path from 'node:path';
import { newKey } from './crypto';

export type KeyProtector = {
  isAvailable: () => boolean | Promise<boolean>;
  seal: (plain: Buffer) => Buffer | Promise<Buffer>;
  unseal: (sealed: Buffer) => Buffer | Promise<Buffer>;
  /** Resolves true once the protector's own master key survives a crash. */
  whenDurable: () => Promise<boolean>;
};

export async function loadOrCreateKey(dir: string, protector: KeyProtector): Promise<Buffer> {
  if (!(await protector.isAvailable())) throw new Error('The operating system cannot protect the local database key');
  fs.mkdirSync(dir, { recursive: true });
  const file = path.join(dir, 'db.key');
  if (fs.existsSync(file)) {
    const key = await protector.unseal(fs.readFileSync(file));
    if (key.length !== 32) throw new Error('Local database key is damaged');
    return key;
  }
  const key = newKey();
  const sealed = await protector.seal(key); // this is what makes the OS create its master key
  if (!(await protector.whenDurable())) {
    throw new Error('The operating system key could not be saved in time; try again');
  }
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, sealed);
  fs.renameSync(tmp, file);
  return key;
}
