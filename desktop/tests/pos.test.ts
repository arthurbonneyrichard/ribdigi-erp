import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { isPosPathAllowed, isPosUrlAllowed } from '../electron/security/posPaths';
import { loadSettings, parseMode, resolveStartMode, saveSettings } from '../electron/services/settings';

const O = ['http://127.0.0.1:47831'];

test('POS window allows sign-in and till pages only', () => {
  for (const p of ['/', '/pos', '/pos/', '/sales', '/sales/invoices']) assert.equal(isPosPathAllowed(p), true, p);
  for (const p of ['/dashboard', '/inventory', '/platform', '/posx', '/pos-admin', '/users', '/settings']) assert.equal(isPosPathAllowed(p), false, p);
});

test('POS url check also requires the ERP origin', () => {
  assert.equal(isPosUrlAllowed('http://127.0.0.1:47831/pos', O), true);
  assert.equal(isPosUrlAllowed('http://127.0.0.1:47831/inventory', O), false);
  assert.equal(isPosUrlAllowed('https://evil.example.com/pos', O), false);
  assert.equal(isPosUrlAllowed('nonsense', O), false);
});

test('settings round-trip, ignore junk and survive a missing file', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cfg-'));
  assert.equal(loadSettings(dir).lastMode, 'erp');
  assert.equal(loadSettings(dir).syncEnabled, true, 'background sync is on unless switched off');
  saveSettings(dir, { lastMode: 'erp', syncEnabled: false, lanEnabled: false });
  assert.equal(loadSettings(dir).syncEnabled, false);
  fs.writeFileSync(path.join(dir, 'settings.json'), '{"syncEnabled":"no"}');
  assert.equal(loadSettings(dir).syncEnabled, true, 'only an explicit false switches it off');
  saveSettings(dir, { lastMode: 'pos', syncEnabled: true, lanEnabled: false });
  assert.equal(loadSettings(dir).lastMode, 'pos');
  fs.writeFileSync(path.join(dir, 'settings.json'), '{"lastMode":"admin"}');
  assert.equal(loadSettings(dir).lastMode, 'erp');
  fs.writeFileSync(path.join(dir, 'settings.json'), 'not json');
  assert.equal(loadSettings(dir).lastMode, 'erp');
  assert.equal(parseMode('pos'), 'pos');
  assert.equal(parseMode('POS'), null);
});

test('start mode: flag beats env beats saved setting', () => {
  const saved = { lastMode: 'erp' as const, syncEnabled: true, lanEnabled: false };
  assert.equal(resolveStartMode([], {}, saved), 'erp');
  assert.equal(resolveStartMode([], {}, { lastMode: 'pos', syncEnabled: true, lanEnabled: false }), 'pos');
  assert.equal(resolveStartMode([], { RIBDIGI_MODE: 'pos' }, saved), 'pos');
  assert.equal(resolveStartMode(['--erp'], { RIBDIGI_MODE: 'pos' }, saved), 'erp');
  assert.equal(resolveStartMode(['--pos'], {}, saved), 'pos');
  assert.equal(resolveStartMode([], { RIBDIGI_MODE: 'junk' }, { lastMode: 'pos', syncEnabled: true, lanEnabled: false }), 'pos');
});
