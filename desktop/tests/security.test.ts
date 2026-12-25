import test from 'node:test';
import assert from 'node:assert/strict';
import { assertSecureUrl, loadConfig, parsePort, DEFAULT_LOCAL_PORT } from '../electron/services/config';
import { isAllowedNavigation, isSafeExternalUrl } from '../electron/security/navigation';
import { IPC_CHANNELS, isAllowedChannel, isTrustedSender } from '../electron/security/ipcGuard';
import { secureWebPreferences, versionArgument } from '../electron/main/window';

const ORIGINS = ['https://erp.example.com'];

test('web preferences are locked down', () => {
  const p = secureWebPreferences('/x/preload.js');
  assert.equal(p.contextIsolation, true);
  assert.equal(p.nodeIntegration, false);
  assert.equal(p.sandbox, true);
  assert.equal(p.webSecurity, true);
  assert.equal(p.allowRunningInsecureContent, false);
  assert.equal(p.webviewTag, false);
  assert.equal(p.nodeIntegrationInSubFrames, false);
});

test('config requires https except loopback', () => {
  assert.throws(() => assertSecureUrl('http://erp.example.com'));
  assert.throws(() => assertSecureUrl('ftp://erp.example.com'));
  assert.throws(() => assertSecureUrl('https://user:pw@erp.example.com'));
  assert.throws(() => assertSecureUrl('not a url'));
  assert.equal(assertSecureUrl('http://127.0.0.1:3000').port, '3000');
  assert.equal(assertSecureUrl('https://erp.example.com').protocol, 'https:');
});

test('config defaults to the bundled local server on a fixed loopback port', () => {
  const c = loadConfig({});
  assert.equal(c.mode, 'local');
  assert.equal(c.localPort, DEFAULT_LOCAL_PORT);
  assert.equal(c.erpOrigin, `http://127.0.0.1:${DEFAULT_LOCAL_PORT}`);
  assert.deepEqual(c.allowedOrigins, [c.erpOrigin]);
});

test('config override is remote mode and still https-only', () => {
  const c = loadConfig({ RIBDIGI_ERP_URL: 'https://erp.example.com' });
  assert.equal(c.mode, 'remote');
  assert.equal(c.localPort, null);
  assert.equal(loadConfig({ RIBDIGI_ERP_URL: 'http://localhost:3000' }).erpOrigin, 'http://localhost:3000');
  assert.throws(() => loadConfig({ RIBDIGI_ERP_URL: 'http://evil.example.com' }));
});

test('local port must be a valid unprivileged port', () => {
  assert.equal(parsePort(undefined), DEFAULT_LOCAL_PORT);
  assert.equal(parsePort('50000'), 50000);
  assert.throws(() => parsePort('80'));
  assert.throws(() => parsePort('99999'));
  assert.throws(() => parsePort('abc'));
  assert.throws(() => parsePort('1234.5'));
});

test('version argument is sanitised', () => {
  assert.equal(versionArgument('1.2.3'), '--ribdigi-app-version=1.2.3');
  assert.equal(versionArgument('1.2.3 --evil=1;'), '--ribdigi-app-version=1.2.3--evil1');
});

test('navigation only allows the ERP origin', () => {
  assert.equal(isAllowedNavigation('https://erp.example.com/pos', ORIGINS), true);
  assert.equal(isAllowedNavigation('https://evil.example.com/', ORIGINS), false);
  assert.equal(isAllowedNavigation('https://erp.example.com.evil.com/', ORIGINS), false);
  assert.equal(isAllowedNavigation('file:///C:/secret', ORIGINS), false);
  assert.equal(isAllowedNavigation('javascript:alert(1)', ORIGINS), false);
  assert.equal(isAllowedNavigation('nonsense', ORIGINS), false);
});

test('only https links go to the system browser', () => {
  assert.equal(isSafeExternalUrl('https://ribdigihouse.com'), true);
  assert.equal(isSafeExternalUrl('http://ribdigihouse.com'), false);
  assert.equal(isSafeExternalUrl('file:///C:/Windows/System32/calc.exe'), false);
  assert.equal(isSafeExternalUrl('ms-msdt:/id'), false);
  assert.equal(isSafeExternalUrl('https://a:b@x.com'), false);
});

test('ipc allow-list and sender check', () => {
  assert.equal(isAllowedChannel(IPC_CHANNELS.appInfo), true);
  assert.equal(isAllowedChannel('fs:read'), false);
  assert.equal(isAllowedChannel(undefined), false);
  assert.equal(isTrustedSender('https://erp.example.com/pos', true, ORIGINS), true);
  assert.equal(isTrustedSender('https://erp.example.com/pos', false, ORIGINS), false);
  assert.equal(isTrustedSender('https://evil.example.com/', true, ORIGINS), false);
  assert.equal(isTrustedSender(undefined, true, ORIGINS), false);
});

import { debuggingRequested, mayStartWithDebugging } from '../electron/security/debugging';

test('a packaged app refuses remote debugging and inspector switches unless the test marker exists', () => {
  for (const a of ['--remote-debugging-port=9222', '--remote-debugging-pipe', '--remote-allow-origins=*', '--inspect', '--inspect-brk=9229', '--js-flags=--expose-gc'])
    assert.equal(debuggingRequested(['app.exe', a]), true, a);
  for (const a of ['--user-data-dir=C:\\x', '--pos', '--hardware', 'remote-debugging-port']) assert.equal(debuggingRequested(['app.exe', a]), false, a);
  assert.equal(mayStartWithDebugging({ packaged: true, markerExists: false }), false);
  assert.equal(mayStartWithDebugging({ packaged: true, markerExists: true }), true);
  assert.equal(mayStartWithDebugging({ packaged: false, markerExists: false }), true);
});

import { redact } from '../electron/services/log';

test('log lines never carry credentials', () => {
  const jwt = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJl';
  assert.equal(redact(`sent with Bearer ${jwt}`).includes('eyJ'), false);
  assert.equal(redact(`token=${jwt}`).includes('eyJ'), false);
  assert.equal(redact('print agent rdp_SECRET_TOKEN_123 paired').includes('SECRET'), false);
  assert.equal(redact('login failed password: hunter2xyz').includes('hunter2xyz'), false);
  assert.equal(redact('X-Print-Agent-Token: abcdef123456').includes('abcdef123456'), false);
  assert.equal(redact('print job 5543248c printed'), 'print job 5543248c printed');
});

import { isRequestAllowed } from '../electron/security/egress';

test('egress: only secure public sites and the ERP origin; nothing on this computer or the shop network', () => {
  const erp = ['http://127.0.0.1:47831'];
  for (const ok of ['http://127.0.0.1:47831/pos', 'ws://127.0.0.1:47831/x', 'https://api.paystack.co/x', 'https://fonts.gstatic.com/a.woff2', 'wss://events.example.com/s', 'data:text/html,hi', 'blob:http://127.0.0.1:47831/abc', 'about:blank'])
    assert.equal(isRequestAllowed(ok, erp), true, ok);
  for (const bad of [
    'http://example.com/', 'ftp://example.com/', 'file:///C:/x', 'ws://example.com/',
    'http://127.0.0.1:8765/v1/print', 'http://127.0.0.1:9100/', 'https://127.0.0.1:47831/', 'https://192.168.1.130/', 'https://10.0.0.5/', 'https://172.20.1.1/',
    'https://localhost/', 'https://printer/', 'https://router.local/', 'https://[::1]/', 'https://169.254.169.254/latest/meta-data', 'https://user:pw@example.com/', 'not a url',
  ])
    assert.equal(isRequestAllowed(bad, erp), false, bad);
  assert.equal(isRequestAllowed('https://erp.example.com/api', ['https://erp.example.com']), true);
  assert.equal(isRequestAllowed('https://192.168.1.50/app', ['https://192.168.1.50']), true, 'an on-premises ERP address is the ERP origin');
});

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { logLine } from '../electron/services/log';

test('log file: lines are written, single-lined, redacted, and the file rotates when it grows too large', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-log-'));
  logLine(dir, 'warn', 'first\nsecond Bearer abcdefgh12345678');
  const text = fs.readFileSync(path.join(dir, 'desktop.log'), 'utf8');
  assert.match(text, /WARN first second Bearer \[token\]\n$/);
  fs.writeFileSync(path.join(dir, 'desktop.log'), 'x'.repeat(600 * 1024));
  logLine(dir, 'info', 'after rotation');
  assert.equal(fs.existsSync(path.join(dir, 'desktop.old.log')), true);
  assert.match(fs.readFileSync(path.join(dir, 'desktop.log'), 'utf8'), /after rotation/);
  logLine(path.join(dir, 'desktop.log', 'not-a-folder'), 'info', 'must not throw'); // logging never stops the app
});
