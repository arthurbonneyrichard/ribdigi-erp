/* Runs the lib/*.test.ts files that scripts/test-offline.js does not compile (they use import.meta or extensionless
 * imports). Node runs the TypeScript directly. Together with test:offline this covers every lib test file. */
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');

const root = path.resolve(__dirname, '..');
const offline = fs.readFileSync(path.join(__dirname, 'test-offline.js'), 'utf8');
const all = fs.readdirSync(path.join(root, 'lib')).filter((f) => /\.test\.tsx?$/.test(f));
const mine = all.filter((f) => !offline.includes(`'lib/${f}'`)).map((f) => path.join(root, 'lib', f));
if (!mine.length) {
  console.log('no extra lib tests');
  process.exit(0);
}
execFileSync(process.execPath, ['--import', pathToFileURL(path.join(__dirname, 'resolve-hook.mjs')).href, '--test', '--test-concurrency=1', ...mine], {
  stdio: 'inherit',
  cwd: root,
});
