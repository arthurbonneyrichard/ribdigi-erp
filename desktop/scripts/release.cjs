'use strict';
/**
 * Builds the Windows installer.
 *
 *   npm run release
 *
 * Settings (environment):
 *   DESKTOP_API_URL     cloud API base, e.g. https://erp.yourcompany.com/api/v1     (placeholder when unset)
 *   DESKTOP_UPDATE_URL  https folder that will hold latest.yml and the installer   (placeholder when unset)
 *   CSC_LINK, CSC_KEY_PASSWORD   code-signing certificate (file path or base64) and its password. Without CSC_LINK the build is UNSIGNED.
 *   SKIP_STAGE=1        reuse resources/web when it was staged for the same API address
 *   SKIP_TESTS=1        skip the unit tests (not for a real release)
 *
* A build that uses a placeholder API address is named "...-PLACEHOLDER-NOT-FOR-CUSTOMERS" and is never described as ready.
 * Nothing is uploaded or deployed by this script.
 */
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { spawnSync } = require('child_process');

const root = path.resolve(__dirname, '..');
const PLACEHOLDER_API = 'https://erp.example.com/api/v1';
const PLACEHOLDER_UPDATES = 'https://updates.example.com/ribdigi-desktop/';
const PLACEHOLDER_HOST = /(^|\.)(example\.(com|org|net)|invalid|test|localhost|local|internal|lan|home)$/i;

const apiUrl = (process.env.DESKTOP_API_URL || PLACEHOLDER_API).trim().replace(/\/$/, '');
let updateUrl = (process.env.DESKTOP_UPDATE_URL || PLACEHOLDER_UPDATES).trim();
if (!updateUrl.endsWith('/')) updateUrl += '/';
const signed = Boolean((process.env.CSC_LINK || '').trim());

const isPlaceholderUrl = (u) => {
  try {
    return PLACEHOLDER_HOST.test(new URL(u).hostname);
  } catch {
    return true;
  }
};
const placeholderApi = isPlaceholderUrl(apiUrl);
const placeholderUpdates = isPlaceholderUrl(updateUrl);
// Only the API address decides whether a build is a placeholder. A placeholder update address just leaves updates off.
const placeholder = placeholderApi;

function run(cmd, env = {}) {
  console.log(`\n> ${cmd}`);
  const r = spawnSync(cmd, { cwd: root, shell: true, stdio: 'inherit', env: { ...process.env, ...env } });
  if (r.status !== 0) {
    console.error(`release: step failed (${r.status}): ${cmd}`);
    process.exit(r.status || 1);
  }
}

const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
console.log(`Ribdigi ERP Desktop ${pkg.version}`);
console.log(`  API address:    ${apiUrl}${placeholderApi ? '   <-- PLACEHOLDER' : ''}`);
console.log(`  Update address: ${updateUrl}${placeholderUpdates ? '   <-- PLACEHOLDER' : ''}`);
console.log(`  Code signing:   ${signed ? 'certificate supplied (CSC_LINK)' : 'NONE. The installer will be UNSIGNED.'}`);
if (placeholder) console.log('  This is a PLACEHOLDER build. It is for checking the installer only, not for customers.');
if (placeholderUpdates) console.log('  Updates will be OFF in this build (no real update address).');

if (!/^https:\/\/[^/]+\/.+/.test(apiUrl)) {
  console.error('release: DESKTOP_API_URL must be an https address with a path, e.g. https://erp.yourcompany.com/api/v1');
  process.exit(1);
}

// 1. Tests.
if (process.env.SKIP_TESTS === '1') console.log('\n(unit tests skipped: SKIP_TESTS=1)');
else run('npm test');

// 2. Web app for this API address.
const stamp = path.join(root, 'resources', 'web', '.staged-api');
const staged = fs.existsSync(stamp) ? fs.readFileSync(stamp, 'utf8').trim() : null;
if (process.env.SKIP_STAGE === '1' && staged === apiUrl) console.log(`\n(web app already staged for ${apiUrl})`);
else {
  if (process.env.SKIP_STAGE === '1') console.log(`\nresources/web was staged for ${staged || 'an unknown address'}, rebuilding for ${apiUrl}`);
  run('node scripts/stage-web.cjs', { DESKTOP_API_URL: apiUrl });
}

// 3. Release information that travels inside the app.
const info = {
  version: pkg.version,
  placeholder,
  signed,
  apiUrl,
  updateUrl: placeholderUpdates ? null : updateUrl,
  builtAt: new Date().toISOString(),
};
fs.writeFileSync(path.join(root, 'resources', 'release-info.json'), JSON.stringify(info, null, 2));

// 4. Make sure no test-only marker is lying in an old output folder, then package.
fs.rmSync(path.join(root, 'release'), { recursive: true, force: true });
const suffix = placeholder ? '-PLACEHOLDER-NOT-FOR-CUSTOMERS' : '';
const artifact = `Ribdigi-ERP-Desktop-Setup-${pkg.version}${suffix}.\${ext}`;
run('npm run build');
run(`npx electron-builder --win nsis --publish never -c.nsis.artifactName="${artifact}" -c.publish.url="${updateUrl}"`);

// 5. Check what was built.
const unpacked = path.join(root, 'release', 'win-unpacked');
run(`node scripts/verify-release.cjs "${unpacked}" "${apiUrl}"`);

const exeName = `Ribdigi-ERP-Desktop-Setup-${pkg.version}${suffix}.exe`;
const installer = path.join(root, 'release', exeName);
if (!fs.existsSync(installer)) {
  console.error(`release: installer not found: ${installer}`);
  process.exit(1);
}
const sha256 = crypto.createHash('sha256').update(fs.readFileSync(installer)).digest('hex');
const manifest = {
  product: pkg.productName,
  version: pkg.version,
  installer: exeName,
  sizeBytes: fs.statSync(installer).size,
  sha256,
  builtAt: info.builtAt,
  apiUrl,
  updateUrl: info.updateUrl,
  signed,
  placeholder,
  readyForCustomers: !placeholder && signed,
  notes: [
    signed ? 'Signed with the supplied certificate.' : 'UNSIGNED. Windows SmartScreen will warn on first run. Do not describe this installer as signed.',
    placeholder ? 'Placeholder API address. Not for customers.' : 'Real API address.',
    placeholderUpdates ? 'No update address: automatic updates are OFF.' : 'Update address set.',
    'Not uploaded anywhere by this script.',
  ],
};
fs.writeFileSync(path.join(root, 'release', 'RELEASE-MANIFEST.json'), JSON.stringify(manifest, null, 2));
fs.writeFileSync(path.join(root, 'release', `${exeName}.sha256`), `${sha256}  ${exeName}\n`);

console.log('\nrelease: done');
console.log(`  installer: ${installer}`);
console.log(`  sha256:    ${sha256}`);
console.log(`  signed:    ${signed ? 'yes' : 'NO'}`);
console.log(`  ready for customers: ${manifest.readyForCustomers ? 'yes' : 'NO'}`);
