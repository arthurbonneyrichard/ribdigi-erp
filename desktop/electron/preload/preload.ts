/**
 * Sandboxed preload. It exposes one frozen object and no Node.js capability.
 * The channel name is repeated here on purpose: a sandboxed preload cannot require local modules.
 */
import { contextBridge, ipcRenderer } from 'electron';

const APP_INFO_CHANNEL = 'ribdigi:app-info';
const VERSION_ARG = '--ribdigi-app-version=';

const versionArg = process.argv.find((a) => a.startsWith(VERSION_ARG));
const version = versionArg ? versionArg.slice(VERSION_ARG.length) : 'unknown';

const api = Object.freeze({
  isDesktop: true as const,
  version,
  getAppInfo: (): Promise<{ name: string; version: string; platform: string }> =>
    ipcRenderer.invoke(APP_INFO_CHANNEL),
});

contextBridge.exposeInMainWorld('ribdigiDesktop', api);
