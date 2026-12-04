/** Where a sent order went, from the `stations` the send call returns. Drinks go to the bar. */
export function sentWhere(stations?: string[]): string {
  const bar = !!stations?.includes('bar');
  if (bar && stations?.includes('kitchen')) return 'the kitchen and the bar';
  return bar ? 'the bar (see the Bar screen)' : 'the kitchen';
}
