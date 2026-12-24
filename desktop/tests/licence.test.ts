import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { canonical, checkLicence, machineCodeFrom, signLicence, type LicenceBody } from '../electron/licence/licence';

const pair = crypto.generateKeyPairSync('ed25519');
const priv = pair.privateKey.export({ type: 'pkcs8', format: 'pem' }) as string;
const pub = pair.publicKey.export({ type: 'spki', format: 'pem' }) as string;
const MACHINE = 'ABCD-1234-ABCD-1234-ABCD';

const body = (over: Partial<LicenceBody> = {}): LicenceBody => ({
  v: 1, edition: 'lifetime-local', company: 'Acme Shop', slug: 'acme', adminEmail: 'boss@acmeshop.com',
  industry: 'retail', machine: null, issuedAt: '2026-12-24T10:00:00.000Z', id: 'f3a1c2d4-1111-2222-3333-444455556666', ...over,
});

test('a genuine licence is accepted', () => {
  const r = checkLicence(signLicence(body(), priv), pub, MACHINE);
  assert.equal(r.ok, true);
});

test('any change after signing is refused', () => {
  const file = JSON.parse(signLicence(body(), priv));
  file.licence.company = 'Someone Else';
  assert.deepEqual(checkLicence(JSON.stringify(file), pub, MACHINE), { ok: false, reason: 'bad-signature' });
});

test('a licence signed with another key is refused', () => {
  const other = crypto.generateKeyPairSync('ed25519').privateKey.export({ type: 'pkcs8', format: 'pem' }) as string;
  assert.deepEqual(checkLicence(signLicence(body(), other), pub, MACHINE), { ok: false, reason: 'bad-signature' });
});

test('a licence locked to a computer works only there', () => {
  const file = signLicence(body({ machine: MACHINE }), priv);
  assert.equal(checkLicence(file, pub, MACHINE).ok, true);
  assert.deepEqual(checkLicence(file, pub, 'FFFF-FFFF-FFFF-FFFF-FFFF'), { ok: false, reason: 'wrong-machine' });
});

test('an unlocked licence works on any computer', () => {
  assert.equal(checkLicence(signLicence(body(), priv), pub, 'FFFF-FFFF-FFFF-FFFF-FFFF').ok, true);
});

test('garbage and other editions are refused', () => {
  assert.deepEqual(checkLicence('not json', pub, MACHINE), { ok: false, reason: 'unreadable' });
  assert.deepEqual(checkLicence('{}', pub, MACHINE), { ok: false, reason: 'unreadable' });
  const f = JSON.parse(signLicence(body(), priv));
  f.licence.edition = 'cloud';
  assert.deepEqual(checkLicence(JSON.stringify(f), pub, MACHINE), { ok: false, reason: 'wrong-edition' });
  f.licence = body({ slug: 'Bad Slug!' });
  assert.deepEqual(checkLicence(JSON.stringify(f), pub, MACHINE), { ok: false, reason: 'invalid-fields' });
});

test('machine code is stable, readable and does not show the raw id', () => {
  const a = machineCodeFrom('1234-abcd');
  assert.equal(a, machineCodeFrom(' 1234-ABCD '));
  assert.match(a, /^[0-9A-F]{4}(-[0-9A-F]{4}){4}$/);
  assert.notEqual(a, machineCodeFrom('1234-abce'));
  assert.ok(!a.toLowerCase().includes('1234abcd'));
  assert.ok(canonical(body()).startsWith('{"v":1,"edition"'));
});
