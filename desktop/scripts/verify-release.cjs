'use strict';
// Checks a packed Windows build before it is called a release. Exits 1 on any failure.
//   node scripts/verify-release.cjs <path to win-unpacked> [expected API url]
const fs = require('fs');
const path = require('path');

async function main() {
  const dir = path.resolve(process.argv[2] || path.join(__dirname, '..', 'release', 'win-unpacked'));
  const expectedApi = (process.argv[3] || '').replace(/\/$/, '');
  const failures = [];
  const ok = [];
  const check = (cond, pass, fail) => (cond ? ok.push(pass) : failures.push(fail));

  const exe = path.join(dir, 'Ribdigi ERP Desktop.exe');
  check(fs.existsSync(exe), 'exe present', `missing ${exe}`);
  const res = path.join(dir, 'resources');

  // 1. The test-only debugging switch must not ship.
  check(!fs.existsSync(path.join(res, 'allow-e2e-debug')), 'no allow-e2e-debug marker', 'resources/allow-e2e-debug is present: a test run left it behind');

  // 2. Fuses.
  try {
    const { getCurrentFuseWire, FuseV1Options } = require('@electron/fuses');
    const FuseState = { ENABLE: 0x31, DISABLE: 0x30 }; // the byte values stored in the exe
    const wire = await getCurrentFuseWire(exe);
    const want = [
      [FuseV1Options.RunAsNode, false],
      [FuseV1Options.EnableNodeOptionsEnvironmentVariable, false],
      [FuseV1Options.EnableNodeCliInspectArguments, false],
      [FuseV1Options.GrantFileProtocolExtraPrivileges, false],
      [FuseV1Options.EnableCookieEncryption, true],
      [FuseV1Options.EnableEmbeddedAsarIntegrityValidation, true],
      [FuseV1Options.OnlyLoadAppFromAsar, true],
    ];
    for (const [opt, on] of want) {
      const name = FuseV1Options[opt];
      const state = wire[opt];
      check(state === (on ? FuseState.ENABLE : FuseState.DISABLE), `fuse ${name} ${on ? 'on' : 'off'}`, `fuse ${name} should be ${on ? 'on' : 'off'}`);
    }
  } catch (e) {
    failures.push(`could not read fuses: ${e.message}`);
  }

  // 3. Release information inside the app archive.
  let info = null;
  try {
    const asar = require('@electron/asar');
    const raw = asar.extractFile(path.join(res, 'app.asar'), 'resources/release-info.json').toString('utf8');
    info = JSON.parse(raw);
    ok.push('release-info.json inside app.asar');
    const names = asar.listPackage(path.join(res, 'app.asar'), {}).map((p) => p.replace(/\\/g, '/'));
    // Our own files only: third-party packages ship their own .map files, which is harmless.
    const own = names.filter((n) => !n.includes('/node_modules/'));
    const bad = own.filter((n) => /\/tests\//.test(n) || /\.env($|\.)/.test(n) || /\.map$/.test(n));
    check(bad.length === 0, 'no tests, env files or source maps among our own files in app.asar',`app.asar contains: ${bad.slice(0, 8).join(', ')}`);
    check(!names.some((n) => n.includes('/resources/web/')), 'web app not duplicated inside app.asar', 'web app is inside app.asar');
  } catch (e) {
    failures.push(`could not read app.asar: ${e.message}`);
  }
  if (info && expectedApi) check(info.apiUrl === expectedApi, 'release-info API address matches', `release-info API ${info.apiUrl} != ${expectedApi}`);

  // 4. The web app is present and points at the intended API.
  const web = path.join(res, 'web');
  check(fs.existsSync(path.join(web, 'server.js')) && fs.existsSync(path.join(web, 'desktop-entry.cjs')), 'bundled web app present', 'bundled web app is missing');
  const routes = path.join(web, '.next', 'routes-manifest.json');
  if (fs.existsSync(routes) && expectedApi) {
    check(fs.readFileSync(routes, 'utf8').includes(expectedApi), 'web rewrites point at the expected API', `web rewrites do not mention ${expectedApi}`);
  }

  // 5. No test credentials or the throwaway API in a build meant for customers.
  if (info && info.placeholder === false) {
    const blob = fs.existsSync(routes) ? fs.readFileSync(routes, 'utf8') : '';
    check(!/127\.0\.0\.1:8001|localhost:8001/.test(blob), 'no throwaway test API address', 'the throwaway test API address is baked in');
  }

  for (const m of ok) console.log('  ok   ', m);
  for (const m of failures) console.error('  FAIL ', m);
  if (failures.length) {
    console.error(`verify-release: ${failures.length} problem(s)`);
    process.exit(1);
  }
  console.log('verify-release: all checks passed');
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
