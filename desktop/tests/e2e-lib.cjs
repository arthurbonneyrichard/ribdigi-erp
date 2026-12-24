'use strict';
// Shared helpers for the end-to-end scripts: launch the shell, talk to its page over the DevTools protocol.
const path = require('path');
const os = require('os');
const fs = require('fs');
const { spawn } = require('child_process');

const ORIGIN = `http://127.0.0.1:${process.env.RIBDIGI_LOCAL_PORT || 47831}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function credentials() {
  const { E2E_COMPANY, E2E_EMAIL, E2E_PASSWORD } = process.env;
  if (!E2E_COMPANY || !E2E_EMAIL || !E2E_PASSWORD) {
    console.error('Set E2E_COMPANY, E2E_EMAIL and E2E_PASSWORD (test company only).');
    process.exit(2);
  }
  return { company: E2E_COMPANY, email: E2E_EMAIL, password: E2E_PASSWORD };
}

function newProfile() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-e2e-'));
}

// A packaged app refuses --remote-debugging-port unless this marker sits in its resources folder (see security/debugging.ts).
let markerFile = null;
function allowDebugMarker(exe) {
  if (markerFile) return;
  markerFile = path.join(path.dirname(exe), 'resources', 'allow-e2e-debug');
  fs.writeFileSync(markerFile, 'tests only');
  process.on('exit', () => { try { fs.rmSync(markerFile, { force: true }); } catch { /* ignore */ } });
}

function launch(profile, extraArgs = [], port = 9333) {
  const exe = process.env.E2E_EXE || require('electron');
  const args = process.env.E2E_EXE ? [] : ['.'];
  if (process.env.E2E_EXE) allowDebugMarker(process.env.E2E_EXE);
  args.push(`--user-data-dir=${profile}`, `--remote-debugging-port=${port}`, ...extraArgs);
  return spawn(exe, args, { cwd: path.join(__dirname, '..'), stdio: 'inherit', env: { ...process.env, RIBDIGI_ERP_URL: '' } });
}

async function pageSocket(port = 9333, timeoutMs = 60000, urlStart = ORIGIN) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      const page = list.find((t) => t.type === 'page' && t.url.startsWith(urlStart));
      if (page) return page.webSocketDebuggerUrl;
    } catch {
      /* not up yet */
    }
    await sleep(500);
  }
  throw new Error('no page for ' + urlStart);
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
    async send(method, params = {}) {
      const myId = ++id;
      const p = new Promise((r) => waiting.set(myId, r));
      ws.send(JSON.stringify({ id: myId, method, params }));
      const res = await p;
      if (res.error) throw new Error(method + ': ' + res.error.message);
      return res.result;
    },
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

/** Waits for the login page to be usable, signs in as company admin, waits to leave the login page. */
async function signIn(c, cred) {
  await waitFor(c, `(() => { const b = document.querySelector('[aria-label="Sign in"]'); return !!b && !b.disabled; })()`, 'login form ready');
  for (const [l, v] of [['Login tenant', cred.company], ['Login email', cred.email], ['Login password', cred.password]]) {
    if (!(await c.eval(fill(l, v)))) throw new Error('missing field ' + l);
  }
  await c.eval(`document.querySelector('[aria-label="Sign in"]').click()`);
  await waitFor(c, `location.pathname !== '/'`, 'redirect after sign-in', 20000);
}

/** The previous run's local server may still be shutting down; the app refuses a port that is taken. */
async function waitPortFree(timeoutMs = 30000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    const busy = await fetch(ORIGIN + '/', { signal: AbortSignal.timeout(800) }).then(() => true).catch(() => false);
    if (!busy) return;
    await sleep(500);
  }
  throw new Error('port ' + ORIGIN.split(':').pop() + ' stayed busy');
}

module.exports = { waitPortFree, ORIGIN, sleep, credentials, newProfile, launch, pageSocket, cdp, waitFor, fill, signIn };
