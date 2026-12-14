/**
 * Should the app hold back from loading screens nobody has asked for yet? True when the browser
 * says data saver is on or the link is 2G or 3G. Browsers that report nothing count as fast.
 */
export type LinkInfo = { saveData?: boolean; effectiveType?: string };

export function isLeanLink(info: LinkInfo | null | undefined): boolean {
  if (!info) return false;
  return info.saveData === true || ['slow-2g', '2g', '3g'].includes(String(info.effectiveType || ''));
}

export function onLeanLink(): boolean {
  if (typeof navigator === 'undefined') return false;
  return isLeanLink((navigator as Navigator & { connection?: LinkInfo }).connection);
}
