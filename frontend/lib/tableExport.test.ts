import { describe, expect, it } from 'vitest';
import { toCsv } from './tableExport';

describe('toCsv', () => {
  it('quotes commas, quotes and newlines', () => {
    const csv = toCsv([{ a: 'x,y', b: 'say "hi"', c: 'l1\nl2' }], [
      { header: 'A', value: (r) => r.a },
      { header: 'B', value: (r) => r.b },
      { header: 'C', value: (r) => r.c },
    ]);
    expect(csv).toBe('A,B,C\r\n"x,y","say ""hi""","l1\nl2"');
  });
  it('defuses spreadsheet formulas but keeps negative numbers', () => {
    const csv = toCsv([{ a: '=SUM(A1)', b: -5 }], [
      { header: 'A', value: (r) => r.a },
      { header: 'B', value: (r) => r.b },
    ]);
    expect(csv).toBe("A,B\r\n'=SUM(A1),-5");
  });
});
