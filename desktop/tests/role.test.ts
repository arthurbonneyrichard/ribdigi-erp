import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { resolveEdition, roleFilePath, writeRole } from '../electron/services/role';

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'role-'));

test('builds that are not "shop" never ask', () => {
  for (const build of ['cloud', 'local', 'client'] as const) {
    assert.deepEqual(resolveEdition({ build, userDataOverride: null, appData: tmp() }), { edition: build, needsChoice: false, existingData: false });
  }
});

test('a new shop install asks; the answer is remembered', () => {
  const appData = tmp();
  assert.deepEqual(resolveEdition({ build: 'shop', userDataOverride: null, appData }), { edition: 'local', needsChoice: true, existingData: false });
  writeRole({ userDataOverride: null, appData }, 'client');
  assert.deepEqual(resolveEdition({ build: 'shop', userDataOverride: null, appData }), { edition: 'client', needsChoice: false, existingData: false });
  writeRole({ userDataOverride: null, appData }, 'server');
  assert.deepEqual(resolveEdition({ build: 'shop', userDataOverride: null, appData }), { edition: 'local', needsChoice: false, existingData: false });
  assert.equal(roleFilePath({ userDataOverride: null, appData }), path.join(appData, 'Ribdigi ERP', 'role.json'));
});

test('an existing Lifetime customer is asked too, and told their data is kept', () => {
  const appData = tmp();
  fs.mkdirSync(path.join(appData, 'Ribdigi ERP Lifetime'));
  fs.writeFileSync(path.join(appData, 'Ribdigi ERP Lifetime', 'licence.json'), '{}');
  assert.deepEqual(resolveEdition({ build: 'shop', userDataOverride: null, appData }), { edition: 'local', needsChoice: true, existingData: true });
  // an explicit choice wins and is not asked again
  writeRole({ userDataOverride: null, appData }, 'client');
  assert.equal(resolveEdition({ build: 'shop', userDataOverride: null, appData }).edition, 'client');
});

test('a profile given with --user-data-dir keeps its own answer and legacy check', () => {
  const dir = tmp();
  const appData = tmp();
  assert.equal(resolveEdition({ build: 'shop', userDataOverride: dir, appData }).needsChoice, true);
  fs.writeFileSync(path.join(dir, 'licence.json'), '{}');
  assert.deepEqual(resolveEdition({ build: 'shop', userDataOverride: dir, appData }), { edition: 'local', needsChoice: true, existingData: true });
  assert.equal(roleFilePath({ userDataOverride: dir, appData }), path.join(dir, 'role.json'));
});

test('a damaged or unknown role file means ask again, never guess', () => {
  const appData = tmp();
  const file = roleFilePath({ userDataOverride: null, appData });
  fs.mkdirSync(path.dirname(file), { recursive: true });
  for (const text of ['junk', '{"role":"admin"}', '{}']) {
    fs.writeFileSync(file, text);
    assert.equal(resolveEdition({ build: 'shop', userDataOverride: null, appData }).needsChoice, true, text);
  }
});

test('the online-server choice is remembered and uses the cloud edition', () => {
  const appData = tmp();
  writeRole({ userDataOverride: null, appData }, 'cloud');
  assert.deepEqual(resolveEdition({ build: 'shop', userDataOverride: null, appData }), { edition: 'cloud', needsChoice: false, existingData: false });
});
