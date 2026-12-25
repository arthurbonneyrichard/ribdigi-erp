'use strict';
// Builds the web app for the desktop and stages it in resources/web.
//   DESKTOP_API_URL=https://<your-erp-host>/api/v1 node scripts/stage-web.cjs
// The API address is baked into the build (Next.js rewrites), so it must be set. No default is guessed.
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const api = (process.env.DESKTOP_API_URL || '').trim().replace(/\/$/, '');
if (!/^https:\/\/[^/]+\/.+/.test(api) && !/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?\/.+/.test(api)) {
  console.error('stage-web: set DESKTOP_API_URL to the cloud API base, e.g. https://erp.example.com/api/v1 (https only; http only for localhost)');
  process.exit(1);
}
const frontend = path.resolve(__dirname, '..', '..', 'frontend');
const out = path.resolve(__dirname, '..', 'resources', 'web');

const r = spawnSync('npm run build', {
  cwd: frontend,
  shell: true,
  stdio: 'inherit',
  env: { ...process.env, NEXT_PUBLIC_API_URL: api, API_INTERNAL_URL: api, NEXT_TELEMETRY_DISABLED: '1' },
});
if (r.status !== 0) process.exit(r.status || 1);

fs.rmSync(out, { recursive: true, force: true });
fs.cpSync(path.join(frontend, '.next', 'standalone'), out, { recursive: true });
fs.copyFileSync(path.join(frontend, 'serve.cjs'), path.join(out, 'serve.cjs'));
fs.copyFileSync(path.join(__dirname, '..', 'resources', 'desktop-entry.cjs'), path.join(out, 'desktop-entry.cjs'));
fs.writeFileSync(path.join(out, '.staged-api'), api);
console.log('stage-web: staged', out);
