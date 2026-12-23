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
});

contextBridge.exposeInMainWorld('ribdigiDesktop', api);
