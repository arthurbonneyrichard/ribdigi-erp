'use strict';
// End-to-end: launch the desktop shell in local mode, sign in through the real login page,
// quit, relaunch with the same profile and confirm the session is still there.
//
// Needs: `npm run build`, a staged web app (`npm run stage-web` with DESKTOP_API_URL pointing at a
// reachable API) and a test company. Never point this at a production company.
//   E2E_COMPANY=<company code> E2E_EMAIL=<email> E2E_PASSWORD=<password> node tests/e2e-login.cjs
const path = require('path');
const os = require('os');
const fs = require('fs');
const { spawn } = require('child_process');

const { E2E_COMPANY, E2E_EMAIL, E2E_PASSWORD } = process.env;
if (!E2E_COMPANY || !E2E_EMAIL || !E2E_PASSWORD) {
  console.error('Set E2E_COMPANY, E2E_EMAIL and E2E_PASSWORD (test company only).');
  process.exit(2);
}
const ORIGIN = 'http://127.0.0.1:47831';
const DEBUG_PORT = 9333;
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-e2e-'));
const exe = process.env.E2E_EXE || require('electron');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function launch() {
  const args = process.env.E2E_EXE ? [] : ['.'];
  args.push(`--user-data-dir=${profile}`, `--remote-debugging-port=${DEBUG_PORT}`);
  return spawn(exe, args, { cwd: path.join(__dirname, '..'), stdio: 'inherit', env: { ...process.env, RIBDIGI_ERP_URL: '' } });
}

async function pageSocket(timeoutMs = 60000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${DEBUG_PORT}/json`)).json();
      const page = list.find((t) => t.type === 'page' && t.url.startsWith(ORIGIN));
      if (page) return page.webSocketDebuggerUrl;
    } catch {
      /* not up yet */
    }
    await sleep(500);
  }
  throw new Error('no page for ' + ORIGIN);
}

function cdp(url) {
  const ws = new WebSocket(url);
  let id = 0;
  const waiting = new Map();
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id && waiting.has(d.id)) {
      waiting.get(d.id)(d);
      waiting.delete(d.id);
    }
  };
  const ready = new Promise((r) => (ws.onopen = r));
  return {
    ready,
    close: () => ws.close(),
    async eval(expression) {
      const myId = ++id;
      const p = new Promise((r) => waiting.set(myId, r));
      ws.send(JSON.stringify({ id: myId, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true } }));
      const res = await p;
      if (res.result && res.result.exceptionDetails) throw new Error(JSON.stringify(res.result.exceptionDetails));
      return res.result && res.result.result ? res.result.result.value : undefined;
    },
  };
}

async function waitFor(c, expr, label, timeoutMs = 45000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      if (await c.eval(expr)) return;
    } catch {
      /* page navigating */
    }
    await sleep(400);
  }
  throw new Error('timeout waiting for ' + label);
}

const fill = (label, value) => `(() => {
  const el = document.querySelector('[aria-label="${label}"]');
  if (!el) return false;
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  set.call(el, ${JSON.stringify(value)});
  el.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
})()`;

(async () => {
  let child = launch();
  let c;
  try {
    c = cdp(await pageSocket());
    await c.ready;
    await waitFor(c, `!!document.querySelector('[aria-label="Login email"]')`, 'admin login form');
    const info = await c.eval(`(async () => ({ desktop: window.ribdigiDesktop && window.ribdigiDesktop.isDesktop, ua: navigator.userAgent.includes('RibdigiDesktop/') }))()`);
    console.log('shell', JSON.stringify(info));
    // The first click can land before the page has finished loading; retry the whole form once.
    for (let attempt = 1; attempt <= 3; attempt += 1) {
      for (const [l, v] of [['Login tenant', E2E_COMPANY], ['Login email', E2E_EMAIL], ['Login password', E2E_PASSWORD]]) {
        if (!(await c.eval(fill(l, v)))) throw new Error('missing field ' + l);
      }
      await c.eval(`document.querySelector('[aria-label="Sign in"]').click()`);
      try {
        await waitFor(c, `location.pathname !== '/'`, 'redirect after sign-in', 12000);
        break;
      } catch (e) {
        if (attempt === 3) throw e;
        console.log('sign-in attempt', attempt, 'did not leave the login page; retrying');
      }
    }
    const after = await c.eval(`location.pathname`);
    console.log('signed in, now at', after);
    await sleep(2500); // let the encrypted session reach IndexedDB
    c.close();
    child.kill();
    await sleep(2500);

    child = launch();
    c = cdp(await pageSocket());
    await c.ready;
    await sleep(4000);
    await c.eval(`location.assign('/dashboard')`);
    await sleep(4000);
    const path2 = await c.eval(`location.pathname`);
    console.log('after restart at', path2);
    const ok = after !== '/' && path2 !== '/' && info.desktop === true && info.ua === true;
    console.log(ok ? 'E2E PASS' : 'E2E FAIL');
    process.exitCode = ok ? 0 : 1;
  } catch (e) {
    console.error('E2E FAIL:', e.message);
    try {
      console.error('page text:', String(await c.eval('document.body.innerText')).slice(0, 600));
    } catch {
      /* page not reachable */
    }
    process.exitCode = 1;
  } finally {
    try {
      c && c.close();
    } catch {
      /* ignore */
    }
    child.kill();
    await sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
