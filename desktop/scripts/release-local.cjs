'use strict';
/**
 * Builds the LIFETIME (own-machine) installer: the ERP, its data service and its database all run on the customer's computer.
 *
 *   node tools/licence.cjs keygen <folder outside the repo>   once, to make your licence key pair
 *   npm run release-local
 *
 * Output: release-local/Ribdigi-ERP-Lifetime-Setup-<version>.exe. It has no update feed and no cloud address.
 * Each customer also needs a licence file made with tools/licence.cjs. Nothing is uploaded by this script.
 * CSC_LINK / CSC_KEY_PASSWORD sign the installer; without them it is UNSIGNED.
 */
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { spawnSync } = require('child_process');

const root = path.resolve(__dirname, '..');
const API = 'http://127.0.0.1:47840/api/v1';
// Where a customer's app asks for its licence, once. Empty means file activation only.
const ACTIVATION = (process.env.DESKTOP_ACTIVATION_URL || '').trim().replace(/\/$/, '');
if (ACTIVATION && !/^https:\/\/[^/]+\/.+/.test(ACTIVATION)) {
  console.error('release-local: DESKTOP_ACTIVATION_URL must be an https API base, e.g. https://erp.example.com/api/v1');
  process.exit(1);
}
const signed = Boolean((process.env.CSC_LINK || '').trim());
const run = (cmd, env = {}) => {
  console.log(`\n> ${cmd}`);
  const r = spawnSync(cmd, { cwd: root, shell: true, stdio: 'inherit', env: { ...process.env, ...env } });
  if (r.status !== 0) {
    console.error(`release-local: step failed (${r.status}): ${cmd}`);
    process.exit(r.status || 1);
  }
};
const editionFile = path.join(root, 'resources', 'edition.json');
const infoFile = path.join(root, 'resources', 'release-info.json');
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));

if (!fs.existsSync(path.join(root, 'resources', 'licence-public.pem'))) {
  console.error('release-local: no licence key yet. Run: node tools/licence.cjs keygen <folder outside the repo>');
  process.exit(1);
}
if (fs.existsSync(path.join(root, 'resources', 'licence-private.pem'))) {
  console.error('release-local: a private key is inside resources/. Remove it. It must never be packaged.');
  process.exit(1);
}
console.log(`Activation: ${ACTIVATION || 'licence file only (set DESKTOP_ACTIVATION_URL for online activation)'}`);
console.log(`Ribdigi ERP Lifetime ${pkg.version}   code signing: ${signed ? 'certificate supplied' : 'NONE (UNSIGNED)'}`);

if (process.env.SKIP_TESTS !== '1') run('npm test');
run('node scripts/stage-backend.cjs');

const stamp = path.join(root, 'resources', 'web', '.staged-api');
const staged = fs.existsSync(stamp) ? fs.readFileSync(stamp, 'utf8').trim() : null;
if (staged === API && process.env.SKIP_STAGE === '1') console.log('\n(web app already staged for the local data service)');
else run('node scripts/stage-web.cjs', { DESKTOP_API_URL: API });

const savedEdition = fs.readFileSync(editionFile, 'utf8');
const savedInfo = fs.existsSync(infoFile) ? fs.readFileSync(infoFile, 'utf8') : null;
try {
  fs.writeFileSync(editionFile, JSON.stringify({ edition: 'local' }));
  fs.writeFileSync(infoFile, JSON.stringify({ version: pkg.version, placeholder: false, signed, apiUrl: API, activationUrl: ACTIVATION, updateUrl: null, builtAt: new Date().toISOString() }, null, 2));
  fs.rmSync(path.join(root, 'release-local'), { recursive: true, force: true });
  run('npm run build');
  const name = `Ribdigi-ERP-Lifetime-Setup-${pkg.version}`;
  run(`npx electron-builder --config electron-builder.local.yml --win nsis --publish never -c.nsis.artifactName="${name}.\${ext}"`);
  const exe = path.join(root, 'release-local', `${name}.exe`);
  if (!fs.existsSync(exe)) throw new Error(`installer not found: ${exe}`);
  const un = path.join(root, 'release-local', 'win-unpacked', 'resources');
  for (const must of ['backend/python/python.exe', 'backend/src/local_edition.py', 'backend/site/fastapi', 'web/server.js']) {
    if (!fs.existsSync(path.join(un, must))) throw new Error(`missing from the build: ${must}`);
  }
  const leaked = fs.readdirSync(un, { recursive: true }).filter((f) => /private.*\.pem$/i.test(String(f)));
  if (leaked.length) throw new Error(`private key found in the build: ${leaked[0]}`);
  const sha = crypto.createHash('sha256').update(fs.readFileSync(exe)).digest('hex');
  fs.writeFileSync(`${exe}.sha256`, `${sha}  ${path.basename(exe)}\n`);
  fs.writeFileSync(path.join(root, 'release-local', 'RELEASE-MANIFEST.json'), JSON.stringify({ product: 'Ribdigi ERP Lifetime', version: pkg.version, installer: path.basename(exe), sizeBytes: fs.statSync(exe).size, sha256: sha, signed, cloudAddress: null, updates: 'none', notes: [signed ? 'Signed.' : 'UNSIGNED. SmartScreen will warn. Do not call it signed.', 'Each customer needs a licence file.'] }, null, 2));
  console.log(`\nrelease-local: done\n  installer: ${exe}\n  sha256:    ${sha}\n  signed:    ${signed ? 'yes' : 'NO'}`);
} finally {
  fs.writeFileSync(editionFile, savedEdition);
  if (savedInfo !== null) fs.writeFileSync(infoFile, savedInfo);
}
