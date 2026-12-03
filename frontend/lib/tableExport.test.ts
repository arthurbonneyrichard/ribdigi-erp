import assert from 'node:assert/strict';
import test from 'node:test';
import { toCsv } from './tableExport';

test('toCsv quotes commas, quotes and newlines', () => {
  const csv = toCsv([{ a: 'x,y', b: 'say "hi"', c: 'l1\nl2' }], [
    { header: 'A', value: (r) => r.a },
    { header: 'B', value: (r) => r.b },
    { header: 'C', value: (r) => r.c },
  ]);
  assert.equal(csv, 'A,B,C\r\n"x,y","say ""hi""","l1\nl2"');
});

test('toCsv defuses spreadsheet formulas but keeps negative numbers', () => {
  const csv = toCsv([{ a: '=SUM(A1)', b: -5 }], [
    { header: 'A', value: (r) => r.a },
    { header: 'B', value: (r) => r.b },
  ]);
  assert.equal(csv, "A,B\r\n'=SUM(A1),-5");
});
