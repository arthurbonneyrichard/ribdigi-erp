import { app, BrowserWindow, dialog, ipcMain, session, shell } from 'electron';
import path from 'node:path';
import { loadConfig, type DesktopConfig } from '../services/config';
import { startLocalServer, type LocalServer } from '../services/localServer';
import { isAllowedNavigation, isSafeExternalUrl } from '../security/navigation';
import { IPC_CHANNELS, isTrustedSender } from '../security/ipcGuard';
import { preloadPath, secureWebPreferences, versionArgument } from './window';

const APP_NAME = 'Ribdigi ERP Desktop';

/** Packaged: resources/web (extraResources). Development: RIBDIGI_WEB_ROOT or desktop/resources/web. */
function webRoot(): string {
  if (process.env.RIBDIGI_WEB_ROOT) return process.env.RIBDIGI_WEB_ROOT;
  return app.isPackaged
    ? path.join(process.resourcesPath, 'web')
    : path.join(__dirname, '..', '..', '..', 'resources', 'web');
}

function fatal(message: string): void {
  dialog.showErrorBox(APP_NAME, message);
  app.exit(1);
}

function start(): void {
  let config: DesktopConfig;
  try {
    config = loadConfig();
  } catch (err) {
    app.whenReady().then(() => fatal(`Cannot start: ${(err as Error).message}`));
    return;
  }

  if (!app.requestSingleInstanceLock()) {
    app.quit();
    return;
  }

  let win: BrowserWindow | null = null;
  let server: LocalServer | null = null;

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

  app.on('before-quit', () => server?.stop());

  app.whenReady().then(async () => {
    // The shell grants no browser permission. Later phases allow specific ones deliberately.
    session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
    session.defaultSession.setPermissionCheckHandler(() => false);
    // The API records the user agent per device, so desktop tills are recognisable.
    session.defaultSession.setUserAgent(`${session.defaultSession.getUserAgent()} RibdigiDesktop/${app.getVersion()}`);

    win = new BrowserWindow({
      width: 1366,
      height: 840,
      minWidth: 1024,
      minHeight: 640,
      show: false,
      title: APP_NAME,
      backgroundColor: '#0B0C0B',
      icon: path.join(__dirname, '..', '..', '..', 'resources', 'icon.png'),
      webPreferences: {
        ...secureWebPreferences(preloadPath(__dirname)),
        additionalArguments: [versionArgument(app.getVersion())],
      },
    });
    win.on('closed', () => {
      win = null;
    });
    win.once('ready-to-show', () => win?.show());
    await win.loadFile(path.join(__dirname, 'splash.html'));

    try {
      if (config.mode === 'local' && config.localPort !== null) {
        server = await startLocalServer(process.execPath, webRoot(), config.localPort);
        void server.exited.then((code) => {
          if (win) dialog.showErrorBox(APP_NAME, `The built-in web server stopped (code ${code}). Restart the app.`);
        });
      }
      await win?.loadURL(config.erpUrl);
    } catch (err) {
      server?.stop();
      fatal(`Cannot start: ${(err as Error).message}`);
    }
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });
}

start();
