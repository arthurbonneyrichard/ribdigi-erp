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

/**
 * True when the till window must be sent back to the till: a web page that is not a till page. The app's own splash screen
 * (a data: page) and browser error pages are not web pages to send anywhere, and sending the window to /pos while it is still
 * loading goes out before the local server's secret is attached, so the server answers Forbidden.
 */
export function shouldReturnToPos(rawUrl: string, allowedOrigins: readonly string[]): boolean {
  if (!/^https?:/i.test(rawUrl)) return false;
  return !isPosUrlAllowed(rawUrl, allowedOrigins);
}
