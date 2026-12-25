'use strict';
// End-to-end offline selling inside the real app (needs the test API with a store, a stocked product and the company login):
//   cash sale while offline -> copy in the local database -> app killed -> relaunch -> browser data wiped -> sale restored from
//   the local database -> online -> sent to the server exactly once.
//   E2E_COMPANY=<code> E2E_EMAIL=<email> E2E_PASSWORD=<password> [E2E_API=http://127.0.0.1:8000/api/v1] node tests/e2e-offline.cjs
const fs = require('fs');
const L = require('./e2e-lib.cjs');

const API = process.env.E2E_API || 'http://127.0.0.1:8000/api/v1';
const click = (t) => `(() => { const b = [...document.querySelectorAll('button')].find((b) => b.offsetParent && (b.getAttribute('aria-label') || b.textContent).trim().startsWith(${JSON.stringify(t)})); if (!b) throw new Error('no button ' + ${JSON.stringify(t)}); b.click(); return true; })()`;
const text = 'document.body.innerText';

async function api(method, p, body, token) {
  const r = await fetch(API + p, { method, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return { status: r.status, body: JSON.parse(t) }; } catch { return { status: r.status, body: t }; }
}

async function start(profile, cred) {
  const child = L.launch(profile, ['--pos']);
  const c = L.cdp(await L.pageSocket());
  await c.ready;
  return { child, c };
}

async function waitStore(c, tenant, user) {
  await L.waitFor(c, `window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)}).then((r) => r.ok)`, 'local database open', 90000);
}

(async () => {
  const cred = L.credentials();
  await L.waitPortFree();
  const login = await api('POST', '/auth/login', { tenant_id: cred.company, email: cred.email, password: cred.password, portal: 'admin' });
  const token = (login.body.data || login.body).access_token;
  const me = (await api('GET', '/me', null, token)).body;
  const meData = me.data || me;
  const tenant = meData.tenant_id;
  const user = meData.id || meData.user_id;
  const profile = L.newProfile();
  // This test covers the browser-side restore and send path, so the desktop's own background sync is switched off here.
  fs.writeFileSync(require('path').join(profile, 'settings.json'), JSON.stringify({ lastMode: 'pos', syncEnabled: false }));
  const out = { tenant: !!tenant, user: !!user };
  let s;
  const serverCount = async () => {
    const r = await api('GET', '/pos/receipts', null, token);
    const rows = (r.body.data || r.body || []);
    return Array.isArray(rows) ? rows.length : -1;
  };
  try {
    out.serverBefore = await serverCount();
    s = await start(profile, cred);
    let { c } = s;
    await L.signIn(c, cred);
    await L.waitFor(c, `location.pathname === '/pos'`, 'till page', 30000);
    await L.sleep(4000);
    await c.eval(click('Refresh offline selling'));
    await L.waitFor(c, `${text}.includes('Offline selling is ready')`, 'offline ready', 60000);
    await waitStore(c, tenant, user);
    out.catalogCopied = true;

    await c.send('Network.enable');
    await c.send('Network.emulateNetworkConditions', { offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
    await L.waitFor(c, 'navigator.onLine === false', 'offline');
    await c.eval(click('Add E2E Plantain Chips'));
    await L.sleep(600);
    await c.eval(click('Cash'));
    await L.sleep(600);
    await c.eval(click('Charge'));
    await L.waitFor(c, `${text}.includes('PENDING SYNC')`, 'offline receipt', 30000);
    out.offlineReceipt = true;
    await L.waitFor(c, `window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)}).then((r) => r.records.length === 1)`, 'sale copied to the local database', 20000).catch(() => undefined);
    const mine = await c.eval(`window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)})`);
    out.localCopy = { count: mine.records.length, state: mine.records[0] && mine.records[0].state, total: mine.records[0] && mine.records[0].payload && mine.records[0].payload.total };
    const requestId = mine.records[0] && mine.records[0].client_request_id;
    out.serverStillEmpty = (await serverCount()) === out.serverBefore;

    // Kill the app (still offline) and start it again.
    c.close();
    s.child.kill();
    await L.sleep(3500);
    await L.waitPortFree();
    s = await start(profile, cred);
    c = s.c;
    await L.waitFor(c, `location.origin === '${L.ORIGIN}' && !!window.ribdigiDesktop`, 'relaunch bridge', 60000);
    await waitStore(c, tenant, user);
    const afterKill = await c.eval(`window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)})`);
    out.afterKill = { count: afterKill.records.length, same: afterKill.records[0] && afterKill.records[0].client_request_id === requestId };

    // Wipe everything the web app keeps in the browser (queue, keys, session), as if site data were cleared.
    await c.send('Storage.clearDataForOrigin', { origin: L.ORIGIN, storageTypes: 'indexeddb,local_storage,cache_storage,service_workers' });
    await c.eval('location.reload()');
    await L.sleep(4000);
    // Clearing everything under a running page can leave it half-loaded; a real user would simply reload.
    for (let i = 0; i < 3; i++) {
      const ready = await L.waitFor(c, `(() => { const b = document.querySelector('[aria-label="Sign in"]'); return !!b && !b.disabled; })()`, 'login form', 20000).then(() => true, () => false);
      if (ready) break;
      out.reloadedAfterWipe = (out.reloadedAfterWipe || 0) + 1;
      await c.eval('location.reload()');
      await L.sleep(3000);
    }
    if (process.env.E2E_DEBUG) console.log('AFTER WIPE', await c.eval('location.href'), (await c.eval('document.body.innerText')).slice(0, 400).replace(/\n/g, ' | '), 'bridge', await c.eval('typeof window.ribdigiDesktop'));
    await L.signIn(c, cred);
    await L.waitFor(c, `location.pathname === '/pos'`, 'till page after wipe', 45000);
    await L.waitFor(c, `window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)}).then((r) => r.records.some((x) => x.client_request_id === ${JSON.stringify(requestId)} && x.state === 'synced'))`, 'sale sent and marked synced', 120000);
    out.synced = true;
    await L.sleep(3000);
    const after = (await serverCount());
    out.serverDelta = after - out.serverBefore;
    const final = await c.eval(`window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)})`);
    out.localAfterSync = final.records.map((r) => r.state);

    const ok = out.offlineReceipt && out.localCopy.count === 1 && out.localCopy.state === 'pending' && out.localCopy.total === 4 && out.serverStillEmpty &&
      out.afterKill.count === 1 && out.afterKill.same && out.synced && out.serverDelta === 1 && out.localAfterSync.length === 1 && out.localAfterSync[0] === 'synced';
    console.log(JSON.stringify(out));
    console.log(ok ? 'E2E OFFLINE PASS' : 'E2E OFFLINE FAIL');
    process.exitCode = ok ? 0 : 1;
  } catch (e) {
    console.error('E2E OFFLINE FAIL:', e.message.slice(0, 500), JSON.stringify(out));
    process.exitCode = 1;
  } finally {
    try { s && s.c.close(); } catch { /* ignore */ }
    try { s && s.child.kill(); } catch { /* ignore */ }
    await L.sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
