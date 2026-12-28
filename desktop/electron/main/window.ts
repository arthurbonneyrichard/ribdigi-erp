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

const VERSION_ARG = '--ribdigi-app-version=';

/** Passed to the sandboxed preload through process.argv; the web app reports it with the till heartbeat. */
export function versionArgument(version: string): string {
  return `${VERSION_ARG}${version.replace(/[^0-9A-Za-z.+-]/g, '')}`;
}
