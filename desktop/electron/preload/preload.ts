/**
 * Sandboxed preload. It exposes one frozen object and no Node.js capability.
 * The channel name is repeated here on purpose: a sandboxed preload cannot require local modules.
 */
import { contextBridge, ipcRenderer } from 'electron';

const APP_INFO_CHANNEL = 'ribdigi:app-info';
const JOURNAL_PUT_CHANNEL = 'ribdigi:journal-put';
const JOURNAL_LIST_CHANNEL = 'ribdigi:journal-list';
const CACHE_PUT_CHANNEL = 'ribdigi:cache-put';
const CACHE_GET_CHANNEL = 'ribdigi:cache-get';
const CACHE_CLEAR_CHANNEL = 'ribdigi:cache-clear';
const SYNC_SET_AUTH_CHANNEL = 'ribdigi:sync-set-auth';
const SYNC_STATUS_CHANNEL = 'ribdigi:sync-status';
const SYNC_KICK_CHANNEL = 'ribdigi:sync-kick';
const PRINT_LOCAL_CHANNEL = 'ribdigi:print-local';
const DRAWER_KICK_CHANNEL = 'ribdigi:drawer-kick';
const HARDWARE_STATUS_CHANNEL = 'ribdigi:hardware-status';
const VERSION_ARG = '--ribdigi-app-version=';

const versionArg = process.argv.find((a) => a.startsWith(VERSION_ARG));
const version = versionArg ? versionArg.slice(VERSION_ARG.length) : 'unknown';

const api = Object.freeze({
  isDesktop: true as const,
  version,
  getAppInfo: (): Promise<{ name: string; version: string; platform: string }> =>
    ipcRenderer.invoke(APP_INFO_CHANNEL),
  /** Durable copy of a queued sale in the desktop's local database. The shell validates it again. */
  journalPut: (record: unknown): Promise<{ ok: boolean; code?: string; message?: string }> =>
    ipcRenderer.invoke(JOURNAL_PUT_CHANNEL, record),
  journalList: (tenantId: string, userId: string): Promise<{ ok: boolean; records: unknown[] }> =>
    ipcRenderer.invoke(JOURNAL_LIST_CHANNEL, tenantId, userId),
  /** Durable copy of the offline product, price and customer cache. */
  cachePut: (scope: string, cachedAt: string, count: number, data: string): Promise<{ ok: boolean; message?: string }> =>
    ipcRenderer.invoke(CACHE_PUT_CHANNEL, scope, cachedAt, count, data),
  cacheGet: (scope: string): Promise<{ ok: boolean; found: boolean; cached_at?: string; count?: number; data?: string }> =>
    ipcRenderer.invoke(CACHE_GET_CHANNEL, scope),
  cacheClear: (): Promise<{ ok: boolean }> => ipcRenderer.invoke(CACHE_CLEAR_CHANNEL),
  /** Hands the background sync the signed-in person's current access token (kept in memory only), or null on sign-out. */
  syncSetAuth: (auth: { accessToken: string; tenantId: string; userId: string; operatorToken: string | null; tillLocked: boolean } | null): Promise<{ ok: boolean }> =>
    ipcRenderer.invoke(SYNC_SET_AUTH_CHANNEL, auth),
  syncStatus: (): Promise<{ ok: boolean; status?: Record<string, unknown> }> => ipcRenderer.invoke(SYNC_STATUS_CHANNEL),
  syncKick: (): Promise<{ ok: boolean }> => ipcRenderer.invoke(SYNC_KICK_CHANNEL),
  /** Prints receipt text (plain text only) on this till's receipt printer, with no print dialog. */
  printLocal: (ref: string, text: string, again: boolean): Promise<{ ok: boolean; duplicate?: boolean; message?: string }> =>
    ipcRenderer.invoke(PRINT_LOCAL_CHANNEL, ref, text, again),
  /** Asks for the cash drawer to open. The page can not choose the device or the bytes. */
  drawerKick: (): Promise<{ ok: boolean; message?: string }> => ipcRenderer.invoke(DRAWER_KICK_CHANNEL),
  hardwareStatus: (): Promise<{ ok: boolean; printerChosen: boolean; paired: boolean }> => ipcRenderer.invoke(HARDWARE_STATUS_CHANNEL),
});

contextBridge.exposeInMainWorld('ribdigiDesktop', api);
