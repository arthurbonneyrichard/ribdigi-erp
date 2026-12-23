/**
 * Sandboxed preload. It exposes one frozen object and no Node.js capability.
 * The channel name is repeated here on purpose: a sandboxed preload cannot require local modules.
 */
import { contextBridge, ipcRenderer } from 'electron';

const APP_INFO_CHANNEL = 'ribdigi:app-info';
const JOURNAL_PUT_CHANNEL = 'ribdigi:journal-put';
const JOURNAL_LIST_CHANNEL = 'ribdigi:journal-list';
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
});

contextBridge.exposeInMainWorld('ribdigiDesktop', api);
