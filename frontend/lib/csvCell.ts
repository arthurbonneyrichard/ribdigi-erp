/** One CSV cell. Text that a spreadsheet would run as a formula gets a leading apostrophe. */
export function plainCell(value: unknown): string {
  const text = String(value ?? '');
  if (typeof value !== 'string' || !/^[=+\-@\t\r]/.test(text)) return text;
  return Number.isFinite(Number(text.replace(/,/g, ''))) ? text : `'${text}`;
}
