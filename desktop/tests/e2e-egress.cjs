'use strict';
// A page inside the app must not be able to reach this computer's other listeners or the shop network, while the ERP itself works.
const fs = require('fs');
const http = require('http');
const L = require('./e2e-lib.cjs');

(async () => {
  await L.waitPortFree();
  let hits = 0;
  const probe = http.createServer((_q, r) => { hits += 1; r.setHeader('Access-Control-Allow-Origin', '*'); r.end('x'); });
  await new Promise((r) => probe.listen(0, '127.0.0.1', r));
  const probePort = probe.address().port;
  const profile = L.newProfile();
  const child = L.launch(profile, ['--pos']);
  let c;
  const results = {};
  try {
    c = L.cdp(await L.pageSocket());
    await c.ready;
    await L.waitFor(c, `location.origin === '${L.ORIGIN}' && document.readyState === 'complete'`, 'the ERP page');
    const attempt = (url) => c.eval(`fetch(${JSON.stringify(url)}, { mode: 'no-cors' }).then(() => 'reached', () => 'blocked')`);
    results.erpOrigin = await c.eval(`fetch(location.origin + '/', { cache: 'no-store' }).then((r) => r.status < 500 ? 'reached' : 'status ' + r.status, () => 'blocked')`);
    results.localListener = await attempt(`http://127.0.0.1:${probePort}/`);
    results.localhostName = await attempt(`http://localhost:${probePort}/`);
    results.tillAgentPort = await attempt('http://127.0.0.1:8765/v1/print');
    results.lanDevice = await attempt('http://192.168.1.130:9100/');
    results.lanHttps = await attempt('https://192.168.1.130/');
    results.listenerHits = hits;
    const ok =
      results.erpOrigin === 'reached' &&
      ['localListener', 'localhostName', 'tillAgentPort', 'lanDevice', 'lanHttps'].every((k) => results[k] === 'blocked') &&
      hits === 0;
    console.log(JSON.stringify(results));
    console.log(ok ? 'E2E EGRESS PASS' : 'E2E EGRESS FAIL');
    if (!ok) process.exitCode = 1;
  } catch (err) {
    console.error('E2E EGRESS FAIL:', err.message, JSON.stringify(results));
    process.exitCode = 1;
  } finally {
    try { c && c.close(); } catch { /* ignore */ }
    child.kill();
    probe.close();
    await L.sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
