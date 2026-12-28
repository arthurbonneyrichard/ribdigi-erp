import test from 'node:test';
import assert from 'node:assert/strict';
import { shouldReturnToPos } from '../electron/security/posPaths';

const O = ['http://127.0.0.1:47832'];

test('the till window is sent back only from web pages that are not till pages', () => {
  assert.equal(shouldReturnToPos('http://127.0.0.1:47832/inventory', O), true);
  assert.equal(shouldReturnToPos('https://example.com/', O), true);
  assert.equal(shouldReturnToPos('http://127.0.0.1:47832/pos', O), false);
});

test('the splash screen and browser error pages are left alone (sending the window to /pos then made it load before the secret was attached)', () => {
  assert.equal(shouldReturnToPos('data:text/html;charset=utf-8,%3Chtml%3E', O), false);
  assert.equal(shouldReturnToPos('chrome-error://chromewebdata/', O), false);
  assert.equal(shouldReturnToPos('about:blank', O), false);
});
