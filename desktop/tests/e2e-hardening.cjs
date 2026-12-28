'use strict';
// Packaged app only: it must refuse to start with a remote-debugging port when the test marker is absent.
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const exe = process.env.E2E_EXE;
if (!exe) {
  console.log('E2E HARDENING SKIP (needs the packaged app: set E2E_EXE)');
  process.exit(0);
}
const marker = path.join(path.dirname(exe), 'resources', 'allow-e2e-debug');
fs.rmSync(marker, { force: true });
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-hard-'));
const child = spawn(exe, [`--user-data-dir=${profile}`, '--remote-debugging-port=9555'], { stdio: 'ignore', env: { ...process.env, RIBDIGI_ERP_URL: '' } });
const timer = setTimeout(() => { child.kill(); console.log('E2E HARDENING FAIL: the app kept running with a debugging port'); process.exit(1); }, 20000);
child.on('exit', async (code) => {
  clearTimeout(timer);
  let portOpen = false;
  try { await fetch('http://127.0.0.1:9555/json', { signal: AbortSignal.timeout(1500) }); portOpen = true; } catch { /* closed */ }
  const ok = code === 3 && !portOpen;
  console.log(ok ? 'E2E HARDENING PASS' : `E2E HARDENING FAIL: exit ${code}, port open ${portOpen}`);
  fs.rmSync(profile, { recursive: true, force: true });
  process.exit(ok ? 0 : 1);
});
