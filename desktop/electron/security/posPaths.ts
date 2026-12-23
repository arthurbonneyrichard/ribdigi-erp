/**
 * The dedicated POS window may show the sign-in page and the till pages only.
 * Server-side permissions still decide what a person can do; this stops the till window from
 * wandering into the rest of the ERP (the full ERP has its own window).
 */

const EXACT = new Set(['/', '/pos', '/sales']);
const PREFIXES = ['/pos/', '/sales/'];

export function isPosPathAllowed(pathname: string): boolean {
  if (EXACT.has(pathname)) return true;
  return PREFIXES.some((p) => pathname.startsWith(p));
}

/** Where the POS window goes when it ends up somewhere it should not be. */
export const POS_HOME = '/pos';

export function isPosUrlAllowed(rawUrl: string, allowedOrigins: readonly string[]): boolean {
  try {
    const url = new URL(rawUrl);
    return allowedOrigins.includes(url.origin) && isPosPathAllowed(url.pathname);
  } catch {
    return false;
  }
}
