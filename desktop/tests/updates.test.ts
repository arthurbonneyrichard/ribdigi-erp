import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { UpdateService, isRealFeed, readReleaseInfo, type ReleaseInfo, type UpdaterLike } from '../electron/services/updates';

function fakeUpdater() {
  const handlers: Record<string, (arg: unknown) => void> = {};
  const calls: string[] = [];
  const u = {
    autoDownload: true,
    autoInstallOnAppQuit: true,
    allowDowngrade: true,
    feed: '' as string,
    setFeedURL(o: { provider: 'generic'; url: string }) {
      u.feed = o.url;
    },
    on(event: string, l: (arg: never) => void) {
      handlers[event] = l as (arg: unknown) => void;
    },
    async checkForUpdates() {
      calls.push('check');
    },
    async downloadUpdate() {
      calls.push('download');
    },
    quitAndInstall(silent?: boolean, run?: boolean) {
      calls.push(`install:${silent}:${run}`);
    },
  };
  return { u: u as unknown as UpdaterLike & { feed: string }, handlers, calls };
}

const real: ReleaseInfo = { version: '1.0.0', placeholder: false, signed: false, apiUrl: 'https://erp.acme-pos.com/api/v1', updateUrl: 'https://updates.acme-pos.com/desktop/', builtAt: '2026-12-24T00:00:00Z' };

function make(release: ReleaseInfo | null, answers: number[], pending = 0) {
  const f = fakeUpdater();
  const asked: { message: string; detail: string; buttons: string[] }[] = [];
  const logs: string[] = [];
  const svc = new UpdateService({
    updater: f.u,
    release,
    ask: async (message, detail, buttons) => {
      asked.push({ message, detail, buttons });
      return answers.shift() ?? buttons.length - 1;
    },
    pendingCount: () => pending,
    log: (_l, m) => logs.push(m),
  });
  return { svc, f, asked, logs };
}

const tick = () => new Promise((r) => setImmediate(r));

test('isRealFeed accepts only public https addresses', () => {
  assert.equal(isRealFeed('https://updates.acme-pos.com/desktop/'), true);
  for (const bad of [
    null,
    '',
    'http://updates.acme-pos.com/',
    'https://updates.example.com/x',
    'https://updates.example.invalid/x',
    'https://localhost/x',
    'https://intranet/x',
    'https://192.168.1.5/x',
    'https://user:pw@updates.acme-pos.com/',
    'https://nas.local/x',
    'not a url',
  ]) {
    assert.equal(isRealFeed(bad as string | null), false, String(bad));
  }
});

test('updates stay off for a placeholder build, a missing release file or a fake address', () => {
  for (const rel of [null, { ...real, placeholder: true }, { ...real, updateUrl: null }, { ...real, updateUrl: 'https://updates.example.com/x/' }]) {
    const { svc, f } = make(rel, []);
    assert.equal(svc.start(), false);
    assert.equal(svc.state, 'disabled');
    assert.ok(svc.disabledReason);
    assert.equal(f.u.feed, '');
  }
});

test('on a real build the updater is locked down: no silent download or install, no downgrade', () => {
  const { svc, f } = make(real, []);
  assert.equal(svc.start(), true);
  assert.equal(f.u.autoDownload, false);
  assert.equal(f.u.autoInstallOnAppQuit, false);
  assert.equal(f.u.allowDowngrade, false);
  assert.equal(f.u.feed, real.updateUrl);
});

test('the person is asked before anything downloads, and "Not now" downloads nothing', async () => {
  const { svc, f, asked } = make(real, [1]);
  svc.start();
  f.handlers['update-available']({ version: '1.1.0' });
  await tick();
  assert.equal(asked.length, 1);
  assert.match(asked[0].message, /1\.1\.0/);
  assert.deepEqual(asked[0].buttons, ['Download', 'Not now']);
  assert.deepEqual(f.calls, []);
  assert.equal(svc.state, 'idle');
  // asked once per run
  f.handlers['update-available']({ version: '1.1.0' });
  await tick();
  assert.equal(asked.length, 1);
});

test('an unsigned build says so in the question', async () => {
  const { svc, f, asked } = make(real, [1]);
  svc.start();
  f.handlers['update-available']({ version: '1.1.0' });
  await tick();
  assert.match(asked[0].detail, /not code-signed/);
  const signed = make({ ...real, signed: true }, [1]);
  signed.svc.start();
  signed.f.handlers['update-available']({ version: '1.1.0' });
  await tick();
  assert.doesNotMatch(signed.asked[0].detail, /not code-signed/);
});

test('yes downloads; installing needs a second yes; "Later" installs nothing', async () => {
  const a = make(real, [0, 1]);
  a.svc.start();
  a.f.handlers['update-available']({ version: '1.1.0' });
  await tick();
  assert.deepEqual(a.f.calls, ['download']);
  a.f.handlers['update-downloaded']({ version: '1.1.0' });
  await tick();
  assert.deepEqual(a.f.calls, ['download']); // "Later"
  assert.equal(a.svc.state, 'downloaded');

  const b = make(real, [0, 0]);
  b.svc.start();
  b.f.handlers['update-available']({ version: '1.1.0' });
  await tick();
  b.f.handlers['update-downloaded']({ version: '1.1.0' });
  await tick();
  assert.deepEqual(b.f.calls, ['download', 'install:false:true']);
});

test('the restart question tells how many sales are waiting, and that they are kept', async () => {
  const { svc, f, asked } = make(real, [1], 3);
  svc.start();
  f.handlers['update-downloaded']({ version: '1.1.0' });
  await tick();
  assert.match(asked[0].detail, /3 sales are stored on this PC/);
  const one = make(real, [1], 1);
  one.svc.start();
  one.f.handlers['update-downloaded']({ version: '1.1.0' });
  await tick();
  assert.match(one.asked[0].detail, /1 sale is stored/);
  const none = make(real, [1], 0);
  none.svc.start();
  none.f.handlers['update-downloaded']({ version: '1.1.0' });
  await tick();
  assert.doesNotMatch(none.asked[0].detail, /stored on this PC/);
});

test('an update error is logged and never thrown; a failed check leaves the app usable', async () => {
  const { svc, f, logs } = make(real, []);
  svc.start();
  f.handlers['error'](new Error('offline'));
  assert.equal(svc.state, 'error');
  assert.ok(logs.some((l) => l.includes('offline')));
  f.u.checkForUpdates = async () => {
    throw new Error('boom');
  };
  await svc.checkNow();
  assert.equal(svc.state, 'error');
});

test('checkNow does nothing while disabled, checking or downloading', async () => {
  const off = make({ ...real, placeholder: true }, []);
  off.svc.start();
  await off.svc.checkNow();
  assert.deepEqual(off.f.calls, []);
  const on = make(real, []);
  on.svc.start();
  await on.svc.checkNow();
  assert.deepEqual(on.f.calls, ['check']);
});

test('readReleaseInfo reads the release file and treats anything unclear as a placeholder', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rel-'));
  const file = path.join(dir, 'release-info.json');
  assert.equal(readReleaseInfo(file), null);
  fs.writeFileSync(file, '{not json');
  assert.equal(readReleaseInfo(file), null);
  fs.writeFileSync(file, JSON.stringify({ version: '1.0.0' }));
  const r = readReleaseInfo(file)!;
  assert.equal(r.placeholder, true);
  assert.equal(r.signed, false);
  assert.equal(r.updateUrl, null);
  fs.writeFileSync(file, JSON.stringify({ version: '1.0.0', placeholder: false, signed: true, apiUrl: 'https://a.b/api/v1', updateUrl: 'https://u.b/x/', builtAt: 'x' }));
  const ok = readReleaseInfo(file)!;
  assert.equal(ok.placeholder, false);
  assert.equal(ok.signed, true);
  fs.rmSync(dir, { recursive: true, force: true });
});
