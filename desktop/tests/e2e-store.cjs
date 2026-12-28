'use strict';
// End-to-end for the local sales database inside the real app: save a sale through the page's bridge,
// kill the app abruptly, relaunch with the same profile and read the sale back. No sign-in needed.
//   node tests/e2e-store.cjs      (needs `npm run build` and a staged web app)
const fs = require('fs');
const path = require('path');
const L = require('./e2e-lib.cjs');

const SALE = {
  client_request_id: 'e2e-sale-0001',
  tenant_id: 'tenant-e2e',
  user_id: 'user-e2e',
  store_id: 'store-e2e',
  device_id: 'dev-e2e',
  kind: 'sale',
  state: 'pending',
  retry_count: 0,
  created_at: new Date().toISOString(),
  local_receipt_number: 'OFF-E2E-1',
  payload: { items: [{ name: 'E2E Plantain Chips', quantity: 3, unit_price: 4 }], total: 12 },
};

async function open(profile) {
  const child = L.launch(profile, ['--erp']);
  const c = L.cdp(await L.pageSocket());
  await c.ready;
  await L.waitFor(c, `location.origin === '${L.ORIGIN}' && !!(window.ribdigiDesktop && window.ribdigiDesktop.journalPut)`, 'bridge on the ERP page');
  return { child, c };
}

(async () => {
  await L.waitPortFree();
  const profile = L.newProfile();
  const out = {};
  let session;
  try {
    session = await open(profile);
    const { c } = session;
    // First run: the store opens once the OS master key is safely saved (about 10 s). Until then it says so.
    const t0 = Date.now();
    for (;;) {
      out.put = await c.eval(`window.ribdigiDesktop.journalPut(${JSON.stringify(SALE)})`);
      if (out.put.ok || out.put.code !== 'STORE_UNAVAILABLE' || Date.now() - t0 > 60000) break;
      out.waitedForStore = true;
      await L.sleep(500);
    }
    out.storeReadyAfterMs = Date.now() - t0;
    out.putAgain = await c.eval(`window.ribdigiDesktop.journalPut(${JSON.stringify({ ...SALE, state: 'needs_attention', retry_count: 1 })})`);
    out.changed = await c.eval(`window.ribdigiDesktop.journalPut(${JSON.stringify({ ...SALE, payload: { items: [], total: 1 } })})`);
    out.invalid = await c.eval(`window.ribdigiDesktop.journalPut({ nope: true })`);
    const CAT = JSON.stringify({ products: [{ name: 'E2E Catalogue Mango', selling_price: 5 }], customers: [{ name: 'E2E Customer Kofi' }] });
    out.catPut = await c.eval(`window.ribdigiDesktop.cachePut('scope-e2e', '2026-12-23T10:00:00.000Z', 1, ${JSON.stringify(CAT)})`);
    out.catBad = await c.eval(`window.ribdigiDesktop.cachePut('scope-e2e', 'nonsense', 1, ${JSON.stringify(CAT)})`);
    out.otherUser = await c.eval(`window.ribdigiDesktop.journalList('tenant-e2e', 'someone-else')`);
    await L.sleep(500);
    session.c.close();
    session.child.kill(); // abrupt: no clean shutdown
    await L.sleep(3000);

    session = await open(profile);
    const list = await session.c.eval(`window.ribdigiDesktop.journalList('tenant-e2e', 'user-e2e')`);
    out.afterKill = { ok: list.ok, count: list.records.length, state: list.records[0] && list.records[0].state, total: list.records[0] && list.records[0].payload.total, receipt: list.records[0] && list.records[0].local_receipt_number };
    out.catAfterKill = await session.c.eval(`window.ribdigiDesktop.cacheGet('scope-e2e')`);
    out.catOtherScope = await session.c.eval(`window.ribdigiDesktop.cacheGet('scope-other')`);
    out.catCleared = await session.c.eval(`window.ribdigiDesktop.cacheClear()`);
    out.catGone = await session.c.eval(`window.ribdigiDesktop.cacheGet('scope-e2e')`);
    out.saleSurvivesClear = (await session.c.eval(`window.ribdigiDesktop.journalList('tenant-e2e', 'user-e2e')`)).records.length;
    const dir = path.join(profile, 'offline-store');
    const db = Buffer.concat(['offline.db', 'offline.db-wal'].map((f) => (fs.existsSync(path.join(dir, f)) ? fs.readFileSync(path.join(dir, f)) : Buffer.alloc(0))));
    out.plaintextInFile = ['E2E Plantain Chips', 'E2E Catalogue Mango', 'E2E Customer Kofi', 'tenant-e2e', 'user-e2e', 'store-e2e', 'dev-e2e'].some((t) => db.includes(Buffer.from(t)));
    const keyFile = path.join(profile, 'offline-store', 'db.key');
    // Electron's sealed format starts with a version tag (v10) and is longer than the plain base64 key (44 characters).
    out.keyFileSealed = fs.existsSync(keyFile) && fs.readFileSync(keyFile).subarray(0, 3).toString() === 'v10' && fs.statSync(keyFile).size > 60;
    out.backups = fs.existsSync(path.join(profile, 'offline-store', 'backups')) ? fs.readdirSync(path.join(profile, 'offline-store', 'backups')).length : 0;

    const ok =
      out.put.ok && out.put.created === true &&
      out.putAgain.ok && out.changed.ok === false && out.changed.code === 'PAYLOAD_MISMATCH' &&
      out.invalid.ok === false && out.invalid.code === 'INVALID' &&
      out.otherUser.records.length === 0 &&
      out.afterKill.count === 1 && out.afterKill.state === 'needs_attention' && out.afterKill.total === 12 && out.afterKill.receipt === 'OFF-E2E-1' &&
      out.catPut.ok === true && out.catBad.ok === false &&
      out.catAfterKill.found === true && out.catAfterKill.data === CAT && out.catAfterKill.count === 1 &&
      out.catOtherScope.found === false && out.catCleared.ok === true && out.catGone.found === false && out.saleSurvivesClear === 1 &&
      out.plaintextInFile === false && out.keyFileSealed && out.backups >= 1;
    console.log(JSON.stringify(out));
    console.log(ok ? 'E2E STORE PASS' : 'E2E STORE FAIL');
    process.exitCode = ok ? 0 : 1;
  } catch (e) {
    console.error('E2E STORE FAIL:', e.message, JSON.stringify(out));
    process.exitCode = 1;
  } finally {
    try { session && session.c.close(); } catch { /* ignore */ }
    try { session && session.child.kill(); } catch { /* ignore */ }
    await L.sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
