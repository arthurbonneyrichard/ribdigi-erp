'use strict';
// Copies non-TypeScript runtime files next to the compiled output.
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');
const target = path.join(root, 'dist', 'electron', 'main');
fs.mkdirSync(target, { recursive: true });
fs.copyFileSync(path.join(root, 'resources', 'splash.html'), path.join(target, 'splash.html'));
fs.copyFileSync(path.join(root, 'resources', 'hardware.html'), path.join(target, 'hardware.html'));
