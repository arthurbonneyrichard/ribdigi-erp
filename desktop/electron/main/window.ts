import path from 'node:path';

/** Pure builder so the security settings can be tested without starting Electron. */
export function secureWebPreferences(preloadFile: string) {
  return {
    preload: preloadFile,
    contextIsolation: true,
    nodeIntegration: false,
    nodeIntegrationInWorker: false,
    nodeIntegrationInSubFrames: false,
    sandbox: true,
    webSecurity: true,
    allowRunningInsecureContent: false,
    experimentalFeatures: false,
    webviewTag: false,
    spellcheck: false,
  } as const;
}

export function preloadPath(distMainDir: string): string {
  return path.join(distMainDir, '..', 'preload', 'preload.js');
}
