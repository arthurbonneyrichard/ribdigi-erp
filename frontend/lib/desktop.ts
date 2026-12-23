/**
 * Ribdigi ERP Desktop (Electron shell) exposes a small frozen bridge as `window.ribdigiDesktop`.
 * In a normal browser it is absent, and every helper here falls back to the web behaviour.
 */

type RibdigiDesktopBridge = {
  isDesktop: true;
  version: string;
  getAppInfo: () => Promise<{ name: string; version: string; platform: string }>;
  /** Durable copy of a queued sale in the desktop's local database. */
  journalPut?: (record: unknown) => Promise<{ ok: boolean; code?: string; message?: string }>;
  journalList?: (tenantId: string, userId: string) => Promise<{ ok: boolean; records: unknown[] }>;
  /** Durable copy of the offline product, price and customer cache. */
  cachePut?: (scope: string, cachedAt: string, count: number, data: string) => Promise<{ ok: boolean; message?: string }>;
  cacheGet?: (scope: string) => Promise<{ ok: boolean; found: boolean; cached_at?: string; count?: number; data?: string }>;
  cacheClear?: () => Promise<{ ok: boolean }>;
  /** Background sync in the desktop app: hand it the current access token (memory only) or null on sign-out. */
  syncSetAuth?: (
    auth: { accessToken: string; tenantId: string; userId: string; operatorToken: string | null; tillLocked: boolean } | null
  ) => Promise<{ ok: boolean }>;
  syncStatus?: () => Promise<{ ok: boolean; status?: DesktopSyncStatus }>;
  syncKick?: () => Promise<{ ok: boolean }>;
  /** Receipt printer and cash drawer of the desktop app. The page can ask to print text or open the drawer, nothing more. */
  printLocal?: (ref: string, text: string, again: boolean) => Promise<{ ok: boolean; duplicate?: boolean; message?: string }>;
  drawerKick?: () => Promise<{ ok: boolean; message?: string }>;
  hardwareStatus?: () => Promise<{ ok: boolean; printerChosen: boolean; paired: boolean }>;
};

export type DesktopSyncStatus = {
  state: 'idle' | 'running' | 'signin_required' | 'till_locked' | 'offline' | 'error';
  pending: number;
  needs_attention: number;
  synced: number;
  last_sync_at: string | null;
  last_error: string | null;
  next_retry_at: string | null;
};

function bridge(): RibdigiDesktopBridge | null {
  if (typeof window === 'undefined') return null;
  const b = (window as unknown as { ribdigiDesktop?: RibdigiDesktopBridge }).ribdigiDesktop;
  return b && b.isDesktop === true ? b : null;
}

export function isDesktopApp(): boolean {
  return bridge() !== null;
}

/** What this device reports as its app version: `desktop-<version>` in the shell, else the given web label. */
export function appVersionLabel(webLabel: string): string {
  const b = bridge();
  const v = b && typeof b.version === 'string' ? b.version.replace(/[^0-9A-Za-z.+-]/g, '').slice(0, 30) : '';
  return v && v !== 'unknown' ? `desktop-${v}` : webLabel;
}

/** The desktop's local sales database, when this page runs inside Ribdigi ERP Desktop. */
export function desktopJournal(): Required<Pick<RibdigiDesktopBridge, 'journalPut' | 'journalList'>> | null {
  const b = bridge();
  return b && typeof b.journalPut === 'function' && typeof b.journalList === 'function'
    ? { journalPut: b.journalPut, journalList: b.journalList }
    : null;
}

/** The desktop's local copy of the offline catalogue, when this page runs inside Ribdigi ERP Desktop. */
export function desktopCatalogCache(): Required<Pick<RibdigiDesktopBridge, 'cachePut' | 'cacheGet' | 'cacheClear'>> | null {
  const b = bridge();
  return b && typeof b.cachePut === 'function' && typeof b.cacheGet === 'function' && typeof b.cacheClear === 'function'
    ? { cachePut: b.cachePut, cacheGet: b.cacheGet, cacheClear: b.cacheClear }
    : null;
}

/** The desktop's background sync, when this page runs inside Ribdigi ERP Desktop. */
export function desktopSync(): Required<Pick<RibdigiDesktopBridge, 'syncSetAuth' | 'syncStatus' | 'syncKick'>> | null {
  const b = bridge();
  return b && typeof b.syncSetAuth === 'function' && typeof b.syncStatus === 'function' && typeof b.syncKick === 'function'
    ? { syncSetAuth: b.syncSetAuth, syncStatus: b.syncStatus, syncKick: b.syncKick }
    : null;
}

/** The desktop's own receipt printer and cash drawer, when this page runs inside Ribdigi ERP Desktop. */
export function desktopHardware(): Required<Pick<RibdigiDesktopBridge, 'printLocal' | 'drawerKick' | 'hardwareStatus'>> | null {
  const b = bridge();
  return b && typeof b.printLocal === 'function' && typeof b.drawerKick === 'function' && typeof b.hardwareStatus === 'function'
    ? { printLocal: b.printLocal, drawerKick: b.drawerKick, hardwareStatus: b.hardwareStatus }
    : null;
}
