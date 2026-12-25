'use strict';
// End-to-end for the dedicated Point of Sale window: starts in POS mode, signs in, lands on the till,
// cannot be sent to other ERP pages, and a scanner-style burst of keys becomes a barcode search.
//   E2E_COMPANY=<code> E2E_EMAIL=<email> E2E_PASSWORD=<password> node tests/e2e-pos.cjs
const fs = require('fs');
const L = require('./e2e-lib.cjs');

(async () => {
  const cred = L.credentials();
  await L.waitPortFree();
  const profile = L.newProfile();
  const child = L.launch(profile, ['--pos']);
  let c;
  const results = {};
  try {
    c = L.cdp(await L.pageSocket());
    await c.ready;
    await L.signIn(c, cred);
    // After sign-in the web app heads for /dashboard; the POS window must end up on the till.
    await L.waitFor(c, `location.pathname === '/pos'`, 'till page', 30000);
    results.landedOnPos = true;

    await L.sleep(3000);
    await c.eval(`history.pushState({}, '', '/inventory'); window.dispatchEvent(new PopStateEvent('popstate'))`);
    await L.waitFor(c, `location.pathname === '/pos'`, 'return to till after in-page navigation', 15000);
    results.inPageBlocked = true;

    await c.eval(`location.assign('/users')`);
    await L.sleep(1500);
    await L.waitFor(c, `location.pathname === '/pos'`, 'return to till after full navigation', 15000);
    results.fullNavBlocked = true;

    // Scanner burst: eight characters inside the wedge gap, then Enter.
    await L.waitFor(c, `document.readyState === 'complete'`, 'till loaded');
    await L.sleep(3000);
    await c.eval(`window.__reqs = []; const f = window.fetch; window.fetch = function () { window.__reqs.push(String(arguments[0])); return f.apply(this, arguments); }; true`);
    await c.eval(`(() => { document.body.focus(); for (const k of '40063970') document.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true })); document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); return true; })()`);
    await L.waitFor(c, `window.__reqs.some((u) => u.includes('products/search') && u.includes('40063970'))`, 'barcode search request', 10000);
    results.scanSearched = true;

    const ok = results.landedOnPos && results.inPageBlocked && results.fullNavBlocked && results.scanSearched;
    console.log(JSON.stringify(results));
    console.log(ok ? 'E2E POS PASS' : 'E2E POS FAIL');
    process.exitCode = ok ? 0 : 1;
  } catch (e) {
    console.error('E2E POS FAIL:', e.message, JSON.stringify(results));
    try {
      console.error('path:', await c.eval('location.pathname'), 'reqs:', JSON.stringify(await c.eval('window.__reqs')));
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
