'use strict';
// End-to-end for the LIFETIME (own-machine) installer. No server of ours is involved: the app starts its own data service.
//   E2E_EXE=<path to the lifetime win-unpacked exe> E2E_LICENCE_KEY=<private key pem> node tests/e2e-lifetime.cjs
// Writes a licence into a throw-away profile, starts the app, signs in as the company the licence names with a chosen
// password (test builds only), checks the data is on this computer, restarts and signs in again (the database persisted),
// then checks that a wrong password is refused.
const fs = require('fs');
const path = require('path');
const L = require('./e2e-lib.cjs');
const { signLicence } = require('../dist/electron/licence/licence.js');

const PASSWORD = 'Lifetime-Test-123!';
(async () => {
  if (!process.env.E2E_EXE || !process.env.E2E_LICENCE_KEY) {
    console.error('Set E2E_EXE and E2E_LICENCE_KEY.');
    process.exit(2);
  }
  await L.waitPortFree();
  const profile = L.newProfile();
  const body = { v: 1, edition: 'lifetime-local', company: 'Lifetime Test Shop', slug: 'lifetime-test', adminEmail: 'owner@lifetimetest.com', industry: 'retail', machine: null, issuedAt: new Date().toISOString(), id: 'e2e-' + Date.now() };
  fs.writeFileSync(path.join(profile, 'licence.json'), signLicence(body, fs.readFileSync(process.env.E2E_LICENCE_KEY, 'utf8')));
  process.env.RIBDIGI_E2E_ADMIN_PASSWORD = PASSWORD;
  const cred = { company: body.slug, email: body.adminEmail, password: PASSWORD };
  let child = L.launch(profile, ['--erp']);
  let c;
  const checks = [];
  const check = (name, ok) => { checks.push([name, ok]); console.log(ok ? 'ok  ' : 'FAIL', name); };
  try {
    c = L.cdp(await L.pageSocket(9333, 180000));
    await c.ready;
    await L.signIn(c, cred);
    check('signed in to the local company', (await c.eval('location.pathname')) !== '/');
    await L.sleep(4000);
    check('company is the licensed one', String(await c.eval('document.body.innerText')).includes('Lifetime Test Shop'));
    const health = await fetch('http://127.0.0.1:47840/api/v1/health').then((r) => r.status).catch(() => 0);
    check('data service runs on this computer', health === 200);
    check('database file lives in the app data folder', fs.existsSync(path.join(profile, 'local-data', 'ribdigi-local.db')));
    await L.sleep(1500);
    c.close();
    child.kill();
    await L.sleep(4000);
    await L.waitPortFree();

    child = L.launch(profile, ['--erp']);
    c = L.cdp(await L.pageSocket(9333, 180000));
    await c.ready;
    await L.signIn(c, cred);
    check('restart: same password still works (database persisted)', (await c.eval('location.pathname')) !== '/');
    await c.eval(`fetch('/api/v1/auth/logout',{method:'POST'}).catch(()=>0)`);
    const bad = await c.eval(`fetch('/api/v1/auth/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({tenant_id:'${body.slug}',email:'${body.adminEmail}',password:'Wrong-Password-1!',portal:'admin'})}).then(r => r.status)`);
    check('wrong password is refused', bad === 401);
    // Backup, then restore on a "new computer" (a fresh profile that has only the licence).
    c.close();
    child.kill();
    await L.sleep(4000);
    await L.waitPortFree();
    const bakFile = path.join(profile, 'e2e.ribdigi-backup');
    const expFile = path.join(profile, 'e2e.ribdigi-export');
    process.env.RIBDIGI_E2E_BACKUP_OUT = bakFile;
    process.env.RIBDIGI_E2E_EXPORT_OUT = expFile;
    process.env.RIBDIGI_E2E_BACKUP_PASSWORD = 'backup-password-1';
    child = L.launch(profile, ['--erp']);
    for (let i = 0; i < 120 && !fs.existsSync(bakFile); i += 1) await L.sleep(1000);
    check('backup file was written', fs.existsSync(bakFile) && fs.statSync(bakFile).size > 10000);
    const raw = fs.existsSync(bakFile) ? fs.readFileSync(bakFile) : Buffer.alloc(0);
    for (let i = 0; i < 60 && !fs.existsSync(expFile); i += 1) await L.sleep(1000);
    check('export-for-server file was written and is sealed', fs.existsSync(expFile) && fs.statSync(expFile).size > 2000 && !fs.readFileSync(expFile).includes('Lifetime Test Shop'));
    check('backup is encrypted (no readable keys or SQLite header)', !raw.includes('JWT_SECRET_KEY') && !raw.includes('SQLite format 3'));
    child.kill();
    await L.sleep(4000);
    await L.waitPortFree();
    delete process.env.RIBDIGI_E2E_BACKUP_OUT;
    delete process.env.RIBDIGI_E2E_EXPORT_OUT;
    delete process.env.RIBDIGI_E2E_ADMIN_PASSWORD;
    const profileB = L.newProfile();
    fs.copyFileSync(path.join(profile, 'licence.json'), path.join(profileB, 'licence.json'));
    process.env.RIBDIGI_E2E_RESTORE_FILE = bakFile;
    child = L.launch(profileB, ['--erp']);
    c = L.cdp(await L.pageSocket(9333, 180000));
    await c.ready;
    await L.signIn(c, cred);
    check('restored on a fresh profile: same sign-in works', (await c.eval('location.pathname')) !== '/');
    await L.sleep(3000);
    check('restored company name shows', String(await c.eval('document.body.innerText')).includes('Lifetime Test Shop'));
    child.kill();
    await L.sleep(3000);
    try { fs.rmSync(profileB, { recursive: true, force: true, maxRetries: 5, retryDelay: 800 }); } catch { /* temp folder only */ }
    const bundle = JSON.stringify(await c.eval(`document.documentElement.outerHTML.length`));
    check('page loaded', Number(bundle) > 1000);
    const all = checks.every(([, ok]) => ok);
    console.log(all ? 'E2E PASS' : 'E2E FAIL');
    process.exitCode = all ? 0 : 1;
  } catch (e) {
    console.error('E2E FAIL:', e.message);
    process.exitCode = 1;
  } finally {
    try { c && c.close(); } catch { /* ignore */ }
    child.kill();
    await L.sleep(1500);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
