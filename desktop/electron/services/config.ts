/**
 * Where the desktop shell loads the ERP from.
 *
 * HTTPS only. A plain-http address is accepted only for loopback (development, or the local
 * server the POS will use in a later phase). Nothing here reads secrets.
 */

export const DEFAULT_ERP_URL = 'https://erp.ribdigihouse.com';

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]']);

export type DesktopConfig = {
  erpUrl: string;
  erpOrigin: string;
  /** Origins the window may navigate to. Everything else goes to the system browser (https) or is refused. */
  allowedOrigins: string[];
};

export function isLoopbackHost(hostname: string): boolean {
  return LOOPBACK_HOSTS.has(hostname.toLowerCase());
}

/** Throws when the URL is not https, or http to loopback. Returns the parsed URL. */
export function assertSecureUrl(raw: string): URL {
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    throw new Error('ERP address is not a valid URL');
  }
  if (url.username || url.password) {
    throw new Error('ERP address must not contain credentials');
  }
  if (url.protocol === 'https:') return url;
  if (url.protocol === 'http:' && isLoopbackHost(url.hostname)) return url;
  throw new Error('ERP address must use HTTPS (http is allowed only for localhost)');
}

export function loadConfig(env: Record<string, string | undefined> = process.env): DesktopConfig {
  const raw = (env.RIBDIGI_ERP_URL || DEFAULT_ERP_URL).trim();
  const url = assertSecureUrl(raw);
  return { erpUrl: url.toString(), erpOrigin: url.origin, allowedOrigins: [url.origin] };
}
