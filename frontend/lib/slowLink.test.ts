import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isLeanLink } from './slowLink';

test('data saver and 2G or 3G hold back advance loading', () => {
  assert.equal(isLeanLink({ saveData: true, effectiveType: '4g' }), true);
  for (const effectiveType of ['slow-2g', '2g', '3g']) assert.equal(isLeanLink({ effectiveType }), true);
});

test('fast or unreported links keep advance loading', () => {
  assert.equal(isLeanLink({ saveData: false, effectiveType: '4g' }), false);
  assert.equal(isLeanLink({}), false);
  assert.equal(isLeanLink(undefined), false);
});
