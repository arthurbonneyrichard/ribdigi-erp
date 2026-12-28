'use strict';
/**
 * Builds the CLIENT installer: a small app for the other computers in a shop. It connects to the main Ribdigi ERP Lifetime
 * computer over the shop network and holds no company data. Needs no licence and no staging of the web app or data service.
 *
 *   npm run release-client
 *
 * Output: release-client/Ribdigi-ERP-Client-Setup-<version>.exe. UNSIGNED unless CSC_LINK / CSC_KEY_PASSWORD are set.
 */
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { spawnSync } = require('child_process');

const root = path.resolve(__dirname, '..');
const signed = Boolean((process.env.CSC_LINK || '').trim());
const run = (cmd) => {
  console.log(`\n> ${cmd}`);
  const r = spawnSync(cmd, { cwd: root, shell: true, stdio: 'inherit', env: process.env });
  if (r.status !== 0) {
    console.error(`release-client: step failed (${r.status}): ${cmd}`);
    process.exit(r.status || 1);
  }
};
const editionFile = path.join(root, 'resources', 'edition.json');
const infoFile = path.join(root, 'resources', 'release-info.json');
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
console.log(`Ribdigi ERP Client ${pkg.version}   code signing: ${signed ? 'certificate supplied' : 'NONE (UNSIGNED)'}`);

if (process.env.SKIP_TESTS !== '1') run('npm test');
const savedEdition = fs.readFileSync(editionFile, 'utf8');
const savedInfo = fs.existsSync(infoFile) ? fs.readFileSync(infoFile, 'utf8') : null;
try {
  fs.writeFileSync(editionFile, JSON.stringify({ edition: 'client' }));
  fs.writeFileSync(infoFile, JSON.stringify({ version: pkg.version, placeholder: false, signed, apiUrl: '', activationUrl: '', updateUrl: null, builtAt: new Date().toISOString() }, null, 2));
  fs.rmSync(path.join(root, 'release-client'), { recursive: true, force: true });
  run('npm run build');
  const name = `Ribdigi-ERP-Client-Setup-${pkg.version}`;
  run(`npx electron-builder --config electron-builder.client.yml --win nsis --publish never -c.nsis.artifactName="${name}.\${ext}"`);
  const exe = path.join(root, 'release-client', `${name}.exe`);
  if (!fs.existsSync(exe)) throw new Error(`installer not found: ${exe}`);
  const un = path.join(root, 'release-client', 'win-unpacked', 'resources');
  for (const mustNot of ['backend', 'web']) {
    if (fs.existsSync(path.join(un, mustNot))) throw new Error(`the client build must not carry ${mustNot}`);
  }
  const leaked = fs.readdirSync(un, { recursive: true }).filter((f) => /private.*\.pem$/i.test(String(f)));
  if (leaked.length) throw new Error(`private key found in the build: ${leaked[0]}`);
  const sha = crypto.createHash('sha256').update(fs.readFileSync(exe)).digest('hex');
  fs.writeFileSync(`${exe}.sha256`, `${sha}  ${path.basename(exe)}\n`);
  console.log(`\nrelease-client: done\n  installer: ${exe}\n  sha256:    ${sha}\n  signed:    ${signed ? 'yes' : 'NO'}`);
} finally {
  fs.writeFileSync(editionFile, savedEdition);
  if (savedInfo !== null) fs.writeFileSync(infoFile, savedInfo);
}
