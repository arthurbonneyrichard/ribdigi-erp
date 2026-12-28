import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { canonical, checkLicence, signLicence, type LicenceBody } from '../electron/licence/licence';
import { EXTRA_BRANCH_PRICE_GHS, PLANS, limitsFor, priceOf } from '../electron/licence/plans';

const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
const PUB = publicKey.export({ type: 'spki', format: 'pem' }).toString();
const PRIV = privateKey.export({ type: 'pkcs8', format: 'pem' }).toString();
const base: LicenceBody = { v: 1, edition: 'lifetime-local', company: 'Acme Shop', slug: 'acme', adminEmail: 'b@acme.com', industry: 'restaurant', machine: null, issuedAt: '2026-12-26T10:00:00.000Z', id: 'lic-12345678' };
const M = 'AAAA-AAAA-AAAA-AAAA-AAAA';

test('prices are the ones agreed: Starter 3,500, Business 6,500, extra branch 3,000', () => {
  assert.equal(PLANS.starter.priceGhs, 3500);
  assert.equal(PLANS.business.priceGhs, 6500);
  assert.equal(EXTRA_BRANCH_PRICE_GHS, 3000);
  assert.equal(priceOf({ plan: 'starter', extraBranches: 0 }), 3500);
  assert.equal(priceOf({ plan: 'business', extraBranches: 2 }), 6500 + 6000);
  assert.equal(priceOf({}), null);
});

test('limits: devices per branch count the main computer; extra branches add the allowance again; no plan means no limits', () => {
  assert.deepEqual(limitsFor({ plan: 'starter', extraBranches: 0 }), { branches: 1, devices: 2, otherDevices: 1 });
  assert.deepEqual(limitsFor({ plan: 'business', extraBranches: 0 }), { branches: 1, devices: 8, otherDevices: 7 });
  assert.deepEqual(limitsFor({ plan: 'business', extraBranches: 2 }), { branches: 3, devices: 24, otherDevices: 23 });
  assert.deepEqual(limitsFor({}), { branches: null, devices: null, otherDevices: null });
});

test('a licence without a plan signs and checks exactly as before (old licences keep working)', () => {
  assert.equal(canonical(base), '{"v":1,"edition":"lifetime-local","company":"Acme Shop","slug":"acme","adminEmail":"b@acme.com","industry":"restaurant","machine":null,"issuedAt":"2026-12-26T10:00:00.000Z","id":"lic-12345678"}');
  const r = checkLicence(signLicence(base, PRIV), PUB, M);
  assert.ok(r.ok && r.licence.plan === undefined);
});

test('a plan is signed into the licence; adding, removing or changing it breaks the signature', () => {
  const withPlan: LicenceBody = { ...base, plan: 'business', extraBranches: 1 };
  const text = signLicence(withPlan, PRIV);
  const ok = checkLicence(text, PUB, M);
  assert.ok(ok.ok && ok.licence.plan === 'business' && ok.licence.extraBranches === 1);
  const file = JSON.parse(text);
  for (const change of [(l: Record<string, unknown>) => { l.plan = 'starter'; }, (l: Record<string, unknown>) => { l.extraBranches = 9; }, (l: Record<string, unknown>) => { delete l.plan; delete l.extraBranches; }]) {
    const t = structuredClone(file);
    change(t.licence);
    const r = checkLicence(JSON.stringify(t), PUB, M);
    assert.ok(!r.ok && r.reason === 'bad-signature', JSON.stringify(t.licence));
  }
  // a plan added to an old licence is refused too
  const old = JSON.parse(signLicence(base, PRIV));
  old.licence.plan = 'business';
  old.licence.extraBranches = 0;
  assert.equal((checkLicence(JSON.stringify(old), PUB, M) as { reason: string }).reason, 'bad-signature');
});

test('invalid plan fields are refused as an incomplete licence', () => {
  for (const bad of [{ plan: 'gold', extraBranches: 0 }, { plan: 'starter' }, { extraBranches: 2 }, { plan: 'starter', extraBranches: -1 }, { plan: 'starter', extraBranches: 51 }, { plan: 'starter', extraBranches: 1.5 }]) {
    const file = JSON.parse(signLicence(base, PRIV));
    Object.assign(file.licence, bad);
    const r = checkLicence(JSON.stringify(file), PUB, M);
    assert.ok(!r.ok && r.reason === 'invalid-fields', JSON.stringify(bad));
  }
});

test('door limit: the plan sets it and the environment can only lower it; no plan keeps the old default of 5', async () => {
  const { doorLimit } = await import('../electron/licence/plans');
  assert.equal(doorLimit(1, undefined), 1);
  assert.equal(doorLimit(7, '50'), 7); // cannot be raised
  assert.equal(doorLimit(7, '3'), 3); // can be lowered
  assert.equal(doorLimit(7, 'abc'), 7);
  assert.equal(doorLimit(undefined, undefined), 5);
  assert.equal(doorLimit(undefined, '12'), 12);
  assert.equal(doorLimit(null, '0'), 5);
});
