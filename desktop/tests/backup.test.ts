import { test } from 'node:test';
import assert from 'node:assert/strict';
import { FORMAT, pack, safeName, unpack, type BackupMeta } from '../electron/backup/archive';

const meta: BackupMeta = { format: FORMAT, slug: 'acme', company: 'Acme Shop', appVersion: '0.1.0', createdAt: '2026-12-24T10:00:00.000Z' };
const files = [
  { name: 'ribdigi-local.db', data: Buffer.from('SQLite format 3\0 pretend database') },
  { name: 'local-keys.json', data: Buffer.from('{"JWT_SECRET_KEY":"x"}') },
  { name: 'media/logo.png', data: Buffer.alloc(5000, 7) },
];

test('a backup restores exactly what was put in, with the right password', () => {
  const r = unpack(pack(meta, files, 'correct horse battery'), 'correct horse battery');
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.deepEqual(r.meta, meta);
  assert.deepEqual(r.files.map((f) => f.name), files.map((f) => f.name));
  r.files.forEach((f, i) => assert.ok(f.data.equals(files[i].data)));
});

test('a wrong password, a changed byte and a cut-off file are all refused', () => {
  const file = pack(meta, files, 'correct horse battery');
  assert.deepEqual(unpack(file, 'wrong password'), { ok: false, reason: 'wrong-password-or-damaged' });
  const flipped = Buffer.from(file);
  flipped[flipped.length - 40] ^= 1;
  assert.deepEqual(unpack(flipped, 'correct horse battery'), { ok: false, reason: 'wrong-password-or-damaged' });
  assert.deepEqual(unpack(file.subarray(0, file.length - 30), 'correct horse battery'), { ok: false, reason: 'wrong-password-or-damaged' });
});

test('something that is not a backup is recognised', () => {
  assert.deepEqual(unpack(Buffer.from('hello world, definitely not a backup file at all'), 'x'.repeat(8)), { ok: false, reason: 'not-a-backup' });
});

test('the file does not contain the data or the keys in the clear', () => {
  const file = pack(meta, files, 'correct horse battery');
  assert.ok(!file.includes('JWT_SECRET_KEY'));
  assert.ok(!file.includes('pretend database'));
});

test('short passwords and unsafe names are refused', () => {
  assert.throws(() => pack(meta, files, 'short'));
  assert.throws(() => pack(meta, [{ name: '../evil.txt', data: Buffer.from('x') }], 'long enough pw'));
  for (const bad of ['', '/etc/passwd', 'C:/x', 'a\\b', 'a/../b', 'a//b', '.']) assert.equal(safeName(bad), false, bad);
  for (const good of ['ribdigi-local.db', 'media/a.png']) assert.equal(safeName(good), true, good);
});
