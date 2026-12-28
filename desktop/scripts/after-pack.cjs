'use strict';
// electron-builder drops node_modules folders from extraResources, and the bundled Next.js server needs its own.
// Copy the staged web app into the packaged resources by hand, after packing.
const fs = require('fs');
const path = require('path');

exports.default = async function afterPack(context) {
  const editionName = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'resources', 'edition.json'), 'utf8')).edition;
  // The Client edition shows the main computer's web app; it carries neither a web app nor a data service of its own.
  if (editionName === 'client') return;
  const src = path.join(__dirname, '..', 'resources', 'web');
  if (!fs.existsSync(path.join(src, 'server.js')) || !fs.existsSync(path.join(src, 'desktop-entry.cjs'))) {
    throw new Error('afterPack: resources/web is not staged. Run "npm run stage-web" first.');
  }
  const dest = path.join(context.appOutDir, 'resources', 'web');
  fs.rmSync(dest, { recursive: true, force: true });
  fs.cpSync(src, dest, { recursive: true });
  // Lifetime edition: also carry the bundled backend (embedded Python, packages, backend code).
  const edition = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'resources', 'edition.json'), 'utf8')).edition;
  if (edition === 'local' || edition === 'shop') {
    const b = path.join(__dirname, '..', 'resources', 'backend');
    if (!fs.existsSync(path.join(b, 'python', 'python.exe')) || !fs.existsSync(path.join(b, 'src', 'local_edition.py'))) {
      throw new Error('afterPack: resources/backend is not staged. Run "node scripts/stage-backend.cjs" first.');
    }
    if (!fs.existsSync(path.join(__dirname, '..', 'resources', 'licence-public.pem'))) {
      throw new Error('afterPack: resources/licence-public.pem is missing. Run "node tools/licence.cjs keygen <folder>" first.');
    }
    const bd = path.join(context.appOutDir, 'resources', 'backend');
    fs.rmSync(bd, { recursive: true, force: true });
    fs.cpSync(b, bd, { recursive: true });
  }
  if (!fs.existsSync(path.join(dest, 'node_modules', 'next', 'package.json'))) {
    throw new Error('afterPack: next is missing from the copied web app');
  }
};
