import assert from 'node:assert/strict';
import test from 'node:test';
import { MAX_SAVED_FILTERS, parseSaved, storageKey, withSaved, without } from './savedFilters';

test('saves, replaces by name ignoring case, and drops blank values', () => {
  let list = withSaved([], 'Overdue', { status: 'overdue', search: '  ' });
  assert.deepEqual(list, [{ name: 'Overdue', values: { status: 'overdue' } }]);
  list = withSaved(list, 'overdue', { status: 'paid' });
  assert.equal(list.length, 1);
  assert.equal(list[0].values.status, 'paid');
});

test('refuses empty names, symbol-only names, and filters that filter nothing', () => {
  assert.throws(() => withSaved([], ' ', { a: 'x' }), /name/);
  assert.throws(() => withSaved([], '!!!', { a: 'x' }), /letter or number/);
  assert.throws(() => withSaved([], 'All', { a: '' }), /nothing/i);
});

test('caps the list', () => {
  let list: ReturnType<typeof withSaved> = [];
  for (let i = 0; i < MAX_SAVED_FILTERS; i++) list = withSaved(list, `f${i}`, { a: 'x' });
  assert.throws(() => withSaved(list, 'extra', { a: 'x' }), /up to/);
});

test('survives corrupt storage and removes by name', () => {
  assert.deepEqual(parseSaved('not json'), []);
  assert.deepEqual(parseSaved('{"a":1}'), []);
  assert.equal(parseSaved(JSON.stringify([{ name: 'A', values: { s: 'x' } }, { name: '', values: {} }, 5])).length, 1);
  assert.deepEqual(without([{ name: 'A', values: {} }, { name: 'B', values: {} }], 'A'), [{ name: 'B', values: {} }]);
  assert.equal(storageKey('t1', 'sales.invoices'), 'ribdigi.savedFilters:t1:sales.invoices');
});
