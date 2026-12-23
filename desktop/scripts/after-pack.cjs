'use strict';
// electron-builder drops node_modules folders from extraResources, and the bundled Next.js server needs its own.
// Copy the staged web app into the packaged resources by hand, after packing.
const fs = require('fs');
const path = require('path');

exports.default = async function afterPack(context) {
  const src = path.join(__dirname, '..', 'resources', 'web');
  if (!fs.existsSync(path.join(src, 'server.js')) || !fs.existsSync(path.join(src, 'desktop-entry.cjs'))) {
    throw new Error('afterPack: resources/web is not staged. Run "npm run stage-web" first.');
  }
  const dest = path.join(context.appOutDir, 'resources', 'web');
  fs.rmSync(dest, { recursive: true, force: true });
  fs.cpSync(src, dest, { recursive: true });
  if (!fs.existsSync(path.join(dest, 'node_modules', 'next', 'package.json'))) {
    throw new Error('afterPack: next is missing from the copied web app');
  }
};
