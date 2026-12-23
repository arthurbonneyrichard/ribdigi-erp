/** Preload for the native Hardware settings window only. Not available to the ERP web pages. */
import { contextBridge, ipcRenderer } from 'electron';

type Result = { ok: boolean; message?: string };

contextBridge.exposeInMainWorld(
  'ribdigiHardware',
  Object.freeze({
    get: (): Promise<{ receiptTarget: string; drawerTarget: string; label: string; agent: { paired: boolean; last_error: string | null; printed: number; failed: number } }> =>
      ipcRenderer.invoke('ribdigi:hw:get'),
    listPrinters: (): Promise<string[]> => ipcRenderer.invoke('ribdigi:hw:list-printers'),
    save: (v: { receiptTarget: string; drawerTarget: string; label: string }): Promise<Result> => ipcRenderer.invoke('ribdigi:hw:save', v),
    pair: (code: string, label: string): Promise<Result> => ipcRenderer.invoke('ribdigi:hw:pair', code, label),
    unpair: (): Promise<Result> => ipcRenderer.invoke('ribdigi:hw:unpair'),
    testPrint: (): Promise<Result> => ipcRenderer.invoke('ribdigi:hw:test-print'),
    testDrawer: (): Promise<Result> => ipcRenderer.invoke('ribdigi:hw:test-drawer'),
  }),
);
