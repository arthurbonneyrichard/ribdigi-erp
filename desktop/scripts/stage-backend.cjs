'use strict';
// Stages the bundled backend for the lifetime (own-machine) edition in resources/backend:
//   python/  an embeddable Python (downloaded once from python.org, same version as the one used here)
//   site/    the backend's Python packages (installed from backend/requirements.txt, binary wheels only)
//   src/     backend/app and local_edition.py
//   node scripts/stage-backend.cjs
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const root = path.resolve(__dirname, '..');
const backend = path.resolve(root, '..', 'backend');
const out = path.join(root, 'resources', 'backend');
const cache = path.join(root, '.cache');

const py = spawnSync('python', ['-c', 'import sys;print("%d.%d.%d"%sys.version_info[:3])'], { encoding: 'utf8' });
if (py.status !== 0) throw new Error('python was not found on PATH');
const version = py.stdout.trim();
if (!version.startsWith('3.12.')) throw new Error(`Build with Python 3.12 (found ${version}); the packages must match the bundled interpreter.`);

(async () => {
  fs.mkdirSync(cache, { recursive: true });
  const zip = path.join(cache, `python-${version}-embed-amd64.zip`);
  if (!fs.existsSync(zip)) {
    const url = `https://www.python.org/ftp/python/${version}/python-${version}-embed-amd64.zip`;
    console.log('download', url);
    const res = await fetch(url);
    if (!res.ok) throw new Error(`download failed: ${res.status}`);
    fs.writeFileSync(zip, Buffer.from(await res.arrayBuffer()));
  }
  fs.rmSync(out, { recursive: true, force: true });
  fs.mkdirSync(path.join(out, 'python'), { recursive: true });
  let r = spawnSync('powershell', ['-NoProfile', '-Command', `Expand-Archive -LiteralPath '${zip}' -DestinationPath '${path.join(out, 'python')}' -Force`], { stdio: 'inherit' });
  if (r.status !== 0) throw new Error('could not unpack the embeddable Python');

  const site = path.join(out, 'site');
  r = spawnSync('python', ['-m', 'pip', 'install', '--no-warn-script-location', '--only-binary=:all:', '--target', site, '-r', path.join(backend, 'requirements.txt'), 'aiosqlite==0.21.0'], { stdio: 'inherit' });
  if (r.status !== 0) throw new Error('pip install failed');

  const src = path.join(out, 'src');
  fs.cpSync(path.join(backend, 'app'), path.join(src, 'app'), { recursive: true, filter: (p) => !p.includes('__pycache__') });
  fs.copyFileSync(path.join(backend, 'local_edition.py'), path.join(src, 'local_edition.py'));
  fs.copyFileSync(path.join(backend, 'local_tools.py'), path.join(src, 'local_tools.py'));

  // The embeddable Python ignores PYTHONPATH and the working folder; its ._pth file decides where it looks.
  const pth = fs.readdirSync(path.join(out, 'python')).find((f) => f.endsWith('._pth'));
  fs.writeFileSync(path.join(out, 'python', pth), ['python312.zip', '.', '../site', '../src', 'import site', ''].join('\r\n'));
  // Smaller: caches and tests are not needed at run time.
  for (const dir of [site, src]) {
    for (const e of fs.readdirSync(dir, { recursive: true })) {
      if (/(^|[\\/])__pycache__$/.test(e)) fs.rmSync(path.join(dir, e), { recursive: true, force: true });
    }
  }
  fs.writeFileSync(path.join(out, '.staged'), `${version} ${new Date().toISOString()}`);
  console.log('stage-backend: staged', out);
})().catch((e) => {
  console.error(e.message || e);
  process.exit(1);
});
