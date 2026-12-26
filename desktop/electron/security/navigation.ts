/** Navigation and window-open rules. The window may only show the configured ERP origin. */

export function isAllowedNavigation(rawUrl: string, allowedOrigins: readonly string[]): boolean {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    return false;
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return false;
  return allowedOrigins.includes(url.origin);
}

/** Links that may be handed to the system browser: https only, never file:, javascript: or custom schemes. */
export function isSafeExternalUrl(rawUrl: string): boolean {
  try {
    const url = new URL(rawUrl);
    return url.protocol === 'https:' && !url.username && !url.password;
  } catch {
    return false;
  }
}
