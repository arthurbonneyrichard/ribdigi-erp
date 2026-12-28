'use strict';
// Launches the real Electron shell against a throwaway loopback page and checks what the
// renderer can see. Run with: node tests/smoke.cjs   (needs `npm run build` first).
const http = require('http');
const path = require('path');
const { spawn } = require('child_process');

const PAGE = `<!doctype html><meta charset=utf-8><title>smoke</title><script>
(async () => {
  const r = {
    hasRequire: typeof require !== 'undefined',
    hasProcess: typeof process !== 'undefined',
    hasBridge: typeof window.ribdigiDesktop === 'object',
    bridgeKeys: window.ribdigiDesktop ? Object.keys(window.ribdigiDesktop).sort() : [],
    frozen: window.ribdigiDesktop ? Object.isFrozen(window.ribdigiDesktop) : null,
  };
  try { r.info = await window.ribdigiDesktop.getAppInfo(); } catch (e) { r.infoError = String(e); }
  await fetch('/report', { method: 'POST', body: JSON.stringify(r) });
})();
</script>`;

const server = http.createServer((req, res) => {
  if (req.method === 'POST' && req.url === '/report') {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      res.end('ok');
      finish(JSON.parse(body));
    });
    return;
  }
  res.setHeader('content-type', 'text/html');
  res.end(PAGE);
});

let child;
const timer = setTimeout(() => {
  console.error('SMOKE FAIL: no report within 40s');
  cleanup(1);
}, 40000);

function cleanup(code) {
  clearTimeout(timer);
  if (child && !child.killed) child.kill();
  server.close();
  process.exitCode = code;
}

function finish(r) {
  console.log(JSON.stringify(r, null, 2));
  const ok =
    r.hasRequire === false &&
    r.hasProcess === false &&
    r.hasBridge === true &&
    r.frozen === true &&
    JSON.stringify(r.bridgeKeys) === JSON.stringify(['cacheClear', 'cacheGet', 'cachePut', 'drawerKick', 'getAppInfo', 'hardwareStatus', 'isDesktop', 'journalList', 'journalPut', 'printLocal', 'syncKick', 'syncSetAuth', 'syncStatus', 'version']) &&
    r.info && r.info.name === 'Ribdigi ERP Desktop';
  console.log(ok ? 'SMOKE PASS' : 'SMOKE FAIL');
  cleanup(ok ? 0 : 1);
}

server.listen(0, '127.0.0.1', () => {
  const port = server.address().port;
  const electron = process.env.SMOKE_EXE || require('electron');
  child = spawn(electron, process.env.SMOKE_EXE ? [] : ['.'], {
    cwd: path.join(__dirname, '..'),
    env: { ...process.env, RIBDIGI_ERP_URL: `http://127.0.0.1:${port}/` },
    stdio: 'inherit',
  });
  child.on('exit', (code) => {
    if (!process.exitCode && code) console.error('electron exited', code);
  });
});
