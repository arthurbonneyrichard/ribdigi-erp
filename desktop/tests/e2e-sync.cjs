'use strict';
// End-to-end for the background sync: a sale made offline in the till is sent by the desktop's own sync engine after a
// restart, while the till page is never opened (the app starts in ERP mode on the dashboard).
//   E2E_COMPANY=<code> E2E_EMAIL=<email> E2E_PASSWORD=<password> [E2E_API=...] node tests/e2e-sync.cjs
const fs = require('fs');
const L = require('./e2e-lib.cjs');

const API = process.env.E2E_API || 'http://127.0.0.1:8001/api/v1';
const click = (t) => `(() => { const b = [...document.querySelectorAll('button')].find((b) => b.offsetParent && (b.getAttribute('aria-label') || b.textContent).trim().startsWith(${JSON.stringify(t)})); if (!b) throw new Error('no button ' + ${JSON.stringify(t)}); b.click(); return true; })()`;
const text = 'document.body.innerText';
async function api(method, p, body, token) {
  const r = await fetch(API + p, { method, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return { status: r.status, body: JSON.parse(t) }; } catch { return { status: r.status, body: t }; }
}

(async () => {
  const cred = L.credentials();
  await L.waitPortFree();
  const login = await api('POST', '/auth/login', { tenant_id: cred.company, email: cred.email, password: cred.password, portal: 'admin' });
  const token = (login.body.data || login.body).access_token;
  const me = ((await api('GET', '/me', null, token)).body.data);
  const tenant = me.tenant_id;
  const user = me.id;
  const J = (c) => c.eval(`window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)})`);
  const serverCount = async () => ((await api('GET', '/pos/receipts', null, token)).body.data || []).length;
  const profile = L.newProfile();
  const out = {};
  let child, c;
  try {
    out.serverBefore = await serverCount();
    child = L.launch(profile, ['--pos']);
    c = L.cdp(await L.pageSocket());
    await c.ready;
    await L.signIn(c, cred);
    await L.waitFor(c, `location.pathname === '/pos'`, 'till page', 30000);
    await L.sleep(4000);
    await c.eval(click('Refresh offline selling'));
    await L.waitFor(c, `${text}.includes('Offline selling is ready')`, 'offline ready', 60000);
    await L.waitFor(c, `window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)}).then((r) => r.ok)`, 'local database open', 90000);

    await c.send('Network.enable');
    await c.send('Network.emulateNetworkConditions', { offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
    await L.waitFor(c, 'navigator.onLine === false', 'offline');
    await c.eval(click('Add E2E Plantain Chips'));
    await L.sleep(600);
    await c.eval(click('Cash'));
    await L.sleep(600);
    await c.eval(click('Charge'));
    await L.waitFor(c, `${text}.includes('PENDING SYNC')`, 'offline receipt', 30000);
    await L.waitFor(c, `window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)}).then((r) => r.records.length === 1)`, 'sale in the local database', 20000);
    const first = await J(c);
    out.savedState = first.records[0].state;
    const requestId = first.records[0].client_request_id;

    c.close();
    child.kill();
    await L.sleep(3500);
    await L.waitPortFree();

    // Back online, started as the full ERP: the till page is never opened.
    child = L.launch(profile, ['--erp']);
    c = L.cdp(await L.pageSocket());
    await c.ready;
    await L.waitFor(c, `location.origin === '${L.ORIGIN}' && !!window.ribdigiDesktop`, 'bridge', 60000);
    await L.sleep(3000);
    if (await c.eval(`location.pathname === '/'`)) await L.signIn(c, cred);
    await L.waitFor(c, `location.pathname !== '/' && !!document.querySelector('main, .main')`, 'signed-in page', 45000);
    out.page = await c.eval('location.pathname');
    await L.waitFor(c, `window.ribdigiDesktop.journalList(${JSON.stringify(tenant)}, ${JSON.stringify(user)}).then((r) => r.records.some((x) => x.client_request_id === ${JSON.stringify(requestId)} && x.state === 'synced'))`, 'engine sent the sale', 120000);
    out.synced = true;
    out.neverOpenedTill = !(await c.eval(`location.pathname === '/pos'`));
    const rec = (await J(c)).records[0];
    out.serverRef = !!rec.server_reference;
    await L.sleep(2500);
    out.serverDelta = (await serverCount()) - out.serverBefore;
    const st = await c.eval(`window.ribdigiDesktop.syncStatus()`);
    out.status = { state: st.status.state, pending: st.status.pending, synced: st.status.synced, hasLastSync: !!st.status.last_sync_at };

    // The page can withdraw the credentials, and junk credentials are refused.
    out.badAuth = await c.eval(`window.ribdigiDesktop.syncSetAuth({ accessToken: 'x', tenantId: 't', userId: 'u', operatorToken: null, tillLocked: false })`);
    await c.eval(`window.ribdigiDesktop.syncSetAuth(null)`);
    out.afterSignOut = (await c.eval(`window.ribdigiDesktop.syncStatus()`)).status.state;

    const ok = out.savedState === 'pending' && out.synced && out.neverOpenedTill && out.serverRef && out.serverDelta === 1 &&
      out.status.pending === 0 && out.status.synced === 1 && out.status.hasLastSync && out.badAuth.ok === false && out.afterSignOut === 'signin_required';
    console.log(JSON.stringify(out));
    console.log(ok ? 'E2E SYNC PASS' : 'E2E SYNC FAIL');
    process.exitCode = ok ? 0 : 1;
  } catch (e) {
    console.error('E2E SYNC FAIL:', e.message.slice(0, 500), JSON.stringify(out));
    process.exitCode = 1;
  } finally {
    try { c && c.close(); } catch { /* ignore */ }
    try { child && child.kill(); } catch { /* ignore */ }
    await L.sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
