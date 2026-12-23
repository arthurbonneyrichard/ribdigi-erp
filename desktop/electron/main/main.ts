import { app, BrowserWindow, dialog, ipcMain, session, shell } from 'electron';
import path from 'node:path';
import { loadConfig, type DesktopConfig } from '../services/config';
import { isAllowedNavigation, isSafeExternalUrl } from '../security/navigation';
import { IPC_CHANNELS, isTrustedSender } from '../security/ipcGuard';
import { preloadPath, secureWebPreferences } from './window';

const APP_NAME = 'Ribdigi ERP Desktop';

function start(): void {
  let config: DesktopConfig;
  try {
    config = loadConfig();
  } catch (err) {
    app.whenReady().then(() => {
      dialog.showErrorBox(APP_NAME, `Cannot start: ${(err as Error).message}`);
      app.exit(1);
    });
    return;
  }

  if (!app.requestSingleInstanceLock()) {
    app.quit();
    return;
  }

  let win: BrowserWindow | null = null;

  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  ipcMain.handle(IPC_CHANNELS.appInfo, (event) => {
    const frame = event.senderFrame;
    if (!isTrustedSender(frame?.url, frame?.parent === null, config.allowedOrigins)) {
      throw new Error('Untrusted sender');
    }
    return { name: APP_NAME, version: app.getVersion(), platform: process.platform };
  });

  app.on('web-contents-created', (_event, contents) => {
    contents.on('will-navigate', (event, url) => {
      if (!isAllowedNavigation(url, config.allowedOrigins)) {
        event.preventDefault();
        if (isSafeExternalUrl(url)) void shell.openExternal(url);
      }
    });
    contents.setWindowOpenHandler(({ url }) => {
      if (isSafeExternalUrl(url)) void shell.openExternal(url);
      return { action: 'deny' };
    });
    contents.on('will-attach-webview', (event) => event.preventDefault());
  });

  app.whenReady().then(() => {
    // The shell grants no browser permission. Later phases allow specific ones deliberately.
    session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
    session.defaultSession.setPermissionCheckHandler(() => false);

    win = new BrowserWindow({
      width: 1366,
      height: 840,
      minWidth: 1024,
      minHeight: 640,
      show: false,
      title: APP_NAME,
      backgroundColor: '#0B0C0B',
      icon: path.join(__dirname, '..', '..', '..', 'resources', 'icon.png'),
      webPreferences: secureWebPreferences(preloadPath(__dirname)),
    });

    win.once('ready-to-show', () => win?.show());
    void win.loadFile(path.join(__dirname, 'splash.html')).then(() => {
      void win?.loadURL(config.erpUrl);
    });
    win.on('closed', () => {
      win = null;
    });
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });
}

start();
