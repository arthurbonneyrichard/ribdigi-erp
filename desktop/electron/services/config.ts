/**
 * Where the desktop shell loads the ERP from.
 *
 * Default ("local" mode): the packaged web app is served by a local Next.js server bound to
 * 127.0.0.1 on a FIXED port. The port must not change between launches: the web app keeps its
 * encrypted sign-in and offline queue in IndexedDB, which the browser ties to the origin.
 * Sign-in and API calls go through that server's /api/v1 rewrite to the cloud API, so the web
 * code is unchanged and needs no CORS.
 *
 * Override ("remote" mode): set RIBDIGI_ERP_URL to load another address directly (development).
 * HTTPS only; plain http is accepted for loopback only.
 */

export const DEFAULT_LOCAL_PORT = 47831;

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]']);

export type DesktopConfig = {
  mode: 'local' | 'remote';
  erpUrl: string;
  erpOrigin: string;
  /** Port of the bundled web server (local mode only). */
  localPort: number | null;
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

export function parsePort(raw: string | undefined): number {
  if (raw === undefined || raw.trim() === '') return DEFAULT_LOCAL_PORT;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < 1024 || n > 65535) {
    throw new Error('RIBDIGI_LOCAL_PORT must be a whole number from 1024 to 65535');
  }
  return n;
}

/** The hosted Ribdigi service, for a computer that uses the online server instead of its own data. */
export const CLOUD_ERP_URL = 'https://erp.ribdigihouse.com/';

export function cloudConfig(): DesktopConfig {
  const url = assertSecureUrl(CLOUD_ERP_URL);
  return { mode: 'remote', erpUrl: url.toString(), erpOrigin: url.origin, localPort: null, allowedOrigins: [url.origin] };
}

export function loadConfig(env: Record<string, string | undefined> = process.env): DesktopConfig {
  const override = (env.RIBDIGI_ERP_URL || '').trim();
  if (override) {
    const url = assertSecureUrl(override);
    return {
      mode: 'remote',
      erpUrl: url.toString(),
      erpOrigin: url.origin,
      localPort: null,
      allowedOrigins: [url.origin],
    };
  }
  const port = parsePort(env.RIBDIGI_LOCAL_PORT);
  const origin = `http://127.0.0.1:${port}`;
  return { mode: 'local', erpUrl: `${origin}/`, erpOrigin: origin, localPort: port, allowedOrigins: [origin] };
}
