/** Preload for the small native prompt windows (activation code, backup password). Not available to the ERP web pages. */
import { contextBridge, ipcRenderer } from 'electron';

contextBridge.exposeInMainWorld(
  'ribdigiPrompt',
  Object.freeze({
    submit: (button: string, values: Record<string, string>): Promise<void> => ipcRenderer.invoke('ribdigi:prompt:submit', button, values),
  }),
);
