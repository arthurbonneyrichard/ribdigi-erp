'use strict';
// End-to-end: launch the desktop shell (ERP window), sign in through the real login page with ONE click,
// confirm the local server refuses outside requests, quit, relaunch with the same profile and confirm
// the session is still there.
//   E2E_COMPANY=<code> E2E_EMAIL=<email> E2E_PASSWORD=<password> node tests/e2e-login.cjs
// Needs `npm run build`, a staged web app and a TEST company. Never point this at a production company.
const fs = require('fs');
const L = require('./e2e-lib.cjs');

(async () => {
  const cred = L.credentials();
  await L.waitPortFree();
  const profile = L.newProfile();
  let child = L.launch(profile, ['--erp']);
  let c;
  try {
    c = L.cdp(await L.pageSocket());
    await c.ready;
    await L.waitFor(c, `!!document.querySelector('[aria-label="Login email"]')`, 'login page');
    const info = await c.eval(`({ desktop: !!(window.ribdigiDesktop && window.ribdigiDesktop.isDesktop), ua: navigator.userAgent.includes('RibdigiDesktop/') })`);
    console.log('shell', JSON.stringify(info));

    // Outside programs get no page from the local server.
    const outside = await fetch(L.ORIGIN + '/').then((r) => r.status).catch(() => 'refused');
    const wrong = await fetch(L.ORIGIN + '/', { headers: { 'x-ribdigi-desktop': 'f'.repeat(64) } }).then((r) => r.status).catch(() => 'refused');
    console.log('outside request status:', outside, '/ wrong secret:', wrong);

    await L.signIn(c, cred); // one click, no retry
    const after = await c.eval(`location.pathname`);
    console.log('signed in, now at', after);
    await L.sleep(2500);
    c.close();
    child.kill();
    await L.sleep(2500);

    child = L.launch(profile, ['--erp']);
    c = L.cdp(await L.pageSocket());
    await c.ready;
    await L.sleep(4000);
    await c.eval(`location.assign('/dashboard')`);
    await L.sleep(4000);
    const path2 = await c.eval(`location.pathname`);
    console.log('after restart at', path2);
    const ok = after !== '/' && path2 !== '/' && info.desktop && info.ua && outside === 403 && wrong === 403;
    console.log(ok ? 'E2E PASS' : 'E2E FAIL');
    process.exitCode = ok ? 0 : 1;
  } catch (e) {
    console.error('E2E FAIL:', e.message);
    try {
      console.error('page text:', String(await c.eval('document.body.innerText')).slice(0, 400));
    } catch {
      /* page not reachable */
    }
    process.exitCode = 1;
  } finally {
    try { c && c.close(); } catch { /* ignore */ }
    child.kill();
    await L.sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
