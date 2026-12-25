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

import { renderPromptHtml } from '../electron/main/promptWindow';
test('prompt window text is escaped, never run as HTML', () => {
  const html = renderPromptHtml({ title: 't', heading: '<img src=x onerror=alert(1)>', note: '"quoted" & <b>', fields: [{ name: 'a"b', label: '<script>', type: 'text' }], buttons: [{ id: 'go', label: 'Go', primary: true }] });
  assert.ok(!html.includes('<img src=x'));
  assert.ok(!html.includes('<script>x'));
  assert.ok(html.includes('&lt;img src=x onerror=alert(1)&gt;'));
  assert.ok(html.includes('name="a&quot;b"'));
});

import { activateOnline, tidyCode, type FetchLike } from '../electron/licence/online';
const reply = (status: number, json: unknown): FetchLike => async () => ({ status, json: async () => json });

test('activation codes typed by hand are tidied', () => {
  assert.equal(tidyCode(' rib-ab2c-d3ef-gh4j '), 'RIB-AB2C-D3EF-GH4J');
  assert.equal(tidyCode('ab2cd3efgh4j'), 'RIB-AB2C-D3EF-GH4J');
});

test('online activation: a good licence is saved, bad answers give plain messages', async () => {
  const licence = signLicence(body({ machine: MACHINE }), priv);
  const base = { apiBase: 'https://x.test/api/v1/', code: 'RIB-AB2C-D3EF-GH4J', machine: MACHINE, publicKeyPem: pub };
  const ok = await activateOnline({ ...base, fetchFn: reply(200, { data: { licence } }) });
  assert.ok(ok.ok);
  // a licence for another computer, or signed by someone else, is not accepted even if the server sent it
  const other = await activateOnline({ ...base, machine: 'FFFF-FFFF-FFFF-FFFF-FFFF', fetchFn: reply(200, { data: { licence } }) });
  assert.ok(!other.ok);
  for (const [status, text] of [[404, 'not valid'], [409, 'another computer'], [429, 'Too many'], [503, 'not available']] as const) {
    const r = await activateOnline({ ...base, fetchFn: reply(status, {}) });
    assert.ok(!r.ok && r.message.includes(text), `${status}`);
  }
  const down = await activateOnline({ ...base, fetchFn: async () => { throw new Error('offline'); } });
  assert.ok(!down.ok && down.message.includes('internet'));
  assert.ok(!(await activateOnline({ ...base, code: 'hello', fetchFn: reply(200, {}) })).ok);
});

test('a licence signed by the Python server is accepted by this app (same bytes)', () => {
  // Produced by backend/app/licence_activation_api.py sign_licence with a throw-away key (see tests/fixtures).
  const fx = JSON.parse(require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'tests', 'fixtures', 'server-licence.json'), 'utf8'));
  assert.equal(checkLicence(fx.licence, fx.publicKey, fx.machine).ok, true);
});

test('the business type must be one the edition supports', () => {
  for (const industry of ['retail', 'wholesale', 'hotel', 'restaurant', 'fmcg', 'bakery', 'gym', 'hrm', 'pharmacy']) {
    assert.equal(checkLicence(signLicence(body({ industry }), priv), pub, MACHINE).ok, true, industry);
  }
  assert.deepEqual(checkLicence(signLicence(body({ industry: 'retial' }), priv), pub, MACHINE), { ok: false, reason: 'invalid-fields' });
});

test('message-box style prompts and choice cards escape their text and render the buttons', () => {
  const evil = '<img src=x onerror=alert(1)>';
  const box = renderPromptHtml({ title: 't', heading: evil, note: evil, tone: 'warning', fields: [], buttons: [{ id: '0', label: 'OK', primary: true }] });
  assert.ok(box.includes('tone-warning') && box.includes('data-id="0"'));
  assert.ok(!box.includes(evil));
  const cards = renderPromptHtml({ title: 't', heading: 'h', fields: [], cards: [{ id: 'server', icon: 'main', title: evil, text: evil, badge: 'Current' }], buttons: [{ id: 'cancel', label: 'Not now' }] });
  assert.ok(cards.includes('class="card"') && cards.includes('data-id="server"') && cards.includes('Current'));
  assert.ok(!cards.includes(evil));
});
