import { app, BrowserWindow, dialog, ipcMain, Menu, session, shell, utilityProcess } from 'electron';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { loadConfig, type DesktopConfig } from '../services/config';
import { startLocalServer, type ChildHandle, type Launcher, type LocalServer } from '../services/localServer';
import { loadSettings, resolveStartMode, saveSettings, type AppMode } from '../services/settings';
import { isAllowedNavigation, isSafeExternalUrl } from '../security/navigation';
import { POS_HOME, isPosUrlAllowed } from '../security/posPaths';
import { IPC_CHANNELS, isTrustedSender } from '../security/ipcGuard';
import { preloadPath, secureWebPreferences, versionArgument } from './window';

const APP_NAME = 'Ribdigi ERP Desktop';
const SECRET_HEADER = 'X-Ribdigi-Desktop';

/** Packaged: resources/web (copied by scripts/after-pack.cjs). Development: RIBDIGI_WEB_ROOT or desktop/resources/web. */
function webRoot(): string {
  if (process.env.RIBDIGI_WEB_ROOT) return process.env.RIBDIGI_WEB_ROOT;
  return app.isPackaged
    ? path.join(process.resourcesPath, 'web')
    : path.join(__dirname, '..', '..', '..', 'resources', 'web');
}

/** Electron's own utility process: no RunAsNode fuse needed. */
const utilityLauncher: Launcher = (entry, cwd, env) => {
  const child = utilityProcess.fork(entry, [], { cwd, env, stdio: 'pipe', serviceName: 'Ribdigi web server' });
  let code: number | null = null;
  let exited = false;
  child.on('exit', (c) => {
    exited = true;
    code = c;
  });
  const handle: ChildHandle = {
    kill: () => void child.kill(),
    onExit: (cb) => void child.on('exit', (c) => cb(c)),
    onOutput: (cb) => {
      child.stdout?.on('data', (b: Buffer) => cb(b.toString()));
      child.stderr?.on('data', (b: Buffer) => cb(b.toString()));
    },
    exitCode: () => (exited ? code : null),
  };
  return handle;
};

/** The splash is shown as inline content, so the file:// protocol is never needed (its fuse stays off). */
function splashUrl(): string {
  const html = fs.readFileSync(path.join(__dirname, 'splash.html'), 'utf8');
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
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

  const windows: Partial<Record<AppMode, BrowserWindow>> = {};
  let server: LocalServer | null = null;
  const launchSecret = crypto.randomBytes(32).toString('hex');

  const rememberMode = (mode: AppMode) => {
    try {
      saveSettings(app.getPath('userData'), { lastMode: mode });
    } catch {
      /* a settings file that cannot be written must not stop the till */
    }
  };

  function openWindow(mode: AppMode): void {
    const existing = windows[mode];
    if (existing && !existing.isDestroyed()) {
      if (existing.isMinimized()) existing.restore();
      existing.focus();
      rememberMode(mode);
      return;
    }
    const pos = mode === 'pos';
    const win = new BrowserWindow({
      width: 1366,
      height: 840,
      minWidth: pos ? 900 : 1024,
      minHeight: 600,
      show: false,
      title: pos ? `${APP_NAME} - Point of Sale` : APP_NAME,
      backgroundColor: '#0B0C0B',
      autoHideMenuBar: pos,
      icon: path.join(__dirname, '..', '..', '..', 'resources', 'icon.png'),
      webPreferences: {
        ...secureWebPreferences(preloadPath(__dirname)),
        additionalArguments: [versionArgument(app.getVersion())],
      },
    });
    windows[mode] = win;
    rememberMode(mode);
    win.on('closed', () => {
      delete windows[mode];
    });
    win.once('ready-to-show', () => win.show());

    if (pos) {
      const back = (url: string) => {
        if (!isPosUrlAllowed(url, config.allowedOrigins)) void win.loadURL(new URL(POS_HOME, config.erpUrl).toString());
      };
      // Full page loads (redirects included) and in-page route changes (the web app's own router).
      win.webContents.on('will-navigate', (event, url) => {
        if (isAllowedNavigation(url, config.allowedOrigins) && !isPosUrlAllowed(url, config.allowedOrigins)) {
          event.preventDefault();
          back(url);
        }
      });
      win.webContents.on('did-navigate', (_e, url) => back(url));
      win.webContents.on('did-navigate-in-page', (_e, url, isMainFrame) => {
        if (isMainFrame) back(url);
      });
    }

    const target = new URL(pos ? POS_HOME : '/', config.erpUrl).toString();
    void win
      .loadURL(splashUrl())
      .then(() => win.loadURL(target))
      .catch((err: Error) => {
        if (!win.isDestroyed()) dialog.showErrorBox(APP_NAME, `Cannot open the page: ${err.message}`);
      });
  }

  app.on('second-instance', (_event, argv) => {
    const wanted: AppMode | null = argv.includes('--pos') ? 'pos' : argv.includes('--erp') ? 'erp' : null;
    if (wanted) {
      openWindow(wanted);
      return;
    }
    const any = windows.pos ?? windows.erp;
    if (any && !any.isDestroyed()) {
      if (any.isMinimized()) any.restore();
      any.focus();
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

    Menu.setApplicationMenu(
      Menu.buildFromTemplate([
        {
          label: 'Window',
          submenu: [
            { label: 'Open ERP window', accelerator: 'CmdOrCtrl+Shift+E', click: () => openWindow('erp') },
            { label: 'Open Point of Sale window', accelerator: 'CmdOrCtrl+Shift+P', click: () => openWindow('pos') },
            { type: 'separator' },
            { role: 'togglefullscreen' },
            { type: 'separator' },
            { role: 'quit' },
          ],
        },
      ]),
    );

    try {
      if (config.mode === 'local' && config.localPort !== null) {
        server = await startLocalServer(utilityLauncher, webRoot(), config.localPort, launchSecret);
        void server.exited.then((code) => {
          if (BrowserWindow.getAllWindows().length) {
            dialog.showErrorBox(APP_NAME, `The built-in web server stopped (code ${code}). Restart the app.`);
          }
        });
        // Only this app's own session carries the secret, so only this app can use the local server.
        session.defaultSession.webRequest.onBeforeSendHeaders({ urls: [`${config.erpOrigin}/*`] }, (details, callback) => {
          callback({ requestHeaders: { ...details.requestHeaders, [SECRET_HEADER]: launchSecret } });
        });
      }
      const saved = loadSettings(app.getPath('userData'));
      openWindow(resolveStartMode(process.argv, process.env, saved));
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
