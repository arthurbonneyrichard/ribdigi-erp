import { app, BrowserWindow, dialog, ipcMain, Menu, net, safeStorage, session, shell, utilityProcess } from 'electron';
import { SyncEngine } from '../sync/engine';
import { parseSyncAuth } from '../sync/auth';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { loadConfig, type DesktopConfig } from '../services/config';
import { startLocalServer, type ChildHandle, type Launcher, type LocalServer } from '../services/localServer';
import { OfflineStore } from '../storage/database';
import { loadOrCreateKey } from '../storage/keystore';
import { logLine } from '../services/log';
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

/** Chromium saves safeStorage's master key into "Local State" a few seconds after first use. */
async function masterKeySaved(userData: string, timeoutMs = 60000): Promise<boolean> {
  const file = path.join(userData, 'Local State');
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      if (fs.readFileSync(file, 'utf8').includes('encrypted_key')) return true;
    } catch {
      /* not written yet */
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  return false;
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
  let store: OfflineStore | null = null;
  const syncEngine = new SyncEngine({
    store: () => store,
    baseUrl: `${config.erpOrigin}/api/v1`,
    // The local server only answers this app, so the engine carries the same launch secret the windows do.
    extraHeaders: config.mode === 'local' ? { [SECRET_HEADER]: launchSecret } : {},
    isOnline: () => net.isOnline(),
    log: (level, message) => logLine(path.join(app.getPath('userData'), 'logs'), level, `sync: ${message}`),
  });

  const rememberMode = (mode: AppMode) => {
    try {
      saveSettings(app.getPath('userData'), { ...loadSettings(app.getPath('userData')), lastMode: mode });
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

  /** Opens the offline sales database. A failure is reported and the till keeps its browser queue. */
  async function openLocalDatabase(): Promise<void> {
    const dir = path.join(app.getPath('userData'), 'offline-store');
    try {
      const key = await loadOrCreateKey(dir, {
        isAvailable: () => safeStorage.isEncryptionAvailable(),
        seal: (plain) => safeStorage.encryptString(plain.toString('base64')),
        unseal: (sealed) => Buffer.from(safeStorage.decryptString(sealed), 'base64'),
        whenDurable: () => masterKeySaved(app.getPath('userData')),
      });
      const opened = OfflineStore.open(dir, key);
      store = opened.store;
      logLine(path.join(app.getPath('userData'), 'logs'), 'info', `local database opened${opened.quarantined ? ` (damaged file moved to ${opened.quarantined}, restored from ${opened.restoredFrom})` : ''}`);
      store.purgeSynced();
      store.backup();
      if (loadSettings(app.getPath('userData')).syncEnabled) {
        syncEngine.start();
        syncEngine.kick(2000);
      } else {
        logLine(path.join(app.getPath('userData'), 'logs'), 'info', 'background sync is switched off in settings');
      }
      const timer = setInterval(() => {
        try {
          store?.backup();
        } catch {
          /* next round tries again */
        }
      }, 6 * 60 * 60 * 1000);
      timer.unref();
      if (opened.quarantined) {
        void dialog.showMessageBox({
          type: 'warning',
          title: APP_NAME,
          message: 'The local sales database was damaged.',
          detail: opened.restoredFrom
            ? `It was restored from the backup ${opened.restoredFrom}. The damaged file was kept as ${opened.quarantined}. Sales saved after that backup may need to be checked.`
            : `A new database was started. The damaged file was kept as ${opened.quarantined}. Contact support before deleting it.`,
        });
      }
    } catch (err) {
      store = null;
      logLine(path.join(app.getPath('userData'), 'logs'), 'error', `local database not opened: ${(err as Error).message}`);
      void dialog.showMessageBox({
        type: 'warning',
        title: APP_NAME,
        message: 'The local sales database could not be opened.',
        detail: `Offline sales are still saved in the browser part of the app, but not in the protected local database. ${(err as Error).message}`,
      });
    }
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

  const trusted = (event: Electron.IpcMainInvokeEvent) => {
    const frame = event.senderFrame;
    return isTrustedSender(frame?.url, frame?.parent === null, config.allowedOrigins);
  };

  ipcMain.handle(IPC_CHANNELS.journalPut, (event, record: unknown) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (!store) return { ok: false, code: 'STORE_UNAVAILABLE', message: 'The local database is not available' };
    const result = store.putSale(record);
    if (!result.ok) {
      // Reason only. The sale itself (items, customer, totals) is never written to the log.
      logLine(path.join(app.getPath('userData'), 'logs'), 'warn', `local database refused a sale: ${result.code} ${result.message}`);
    }
    return result;
  });

  ipcMain.handle(IPC_CHANNELS.journalList, (event, tenantId: unknown, userId: unknown) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (!store || typeof tenantId !== 'string' || typeof userId !== 'string' || !tenantId || !userId) {
      return { ok: false, records: [] };
    }
    return { ok: true, records: store.listSales(tenantId, userId) };
  });

  ipcMain.handle(IPC_CHANNELS.cachePut, (event, scope: unknown, cachedAt: unknown, count: unknown, data: unknown) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (!store) return { ok: false, message: 'The local database is not available' };
    if (typeof scope !== 'string' || typeof cachedAt !== 'string' || typeof data !== 'string') return { ok: false, message: 'Invalid catalogue' };
    return store.putCatalog(scope, cachedAt, Number(count), data);
  });

  ipcMain.handle(IPC_CHANNELS.cacheGet, (event, scope: unknown) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (!store || typeof scope !== 'string' || !scope) return { ok: false, found: false };
    const hit = store.getCatalog(scope);
    return hit ? { ok: true, found: true, ...hit } : { ok: true, found: false };
  });

  ipcMain.handle(IPC_CHANNELS.syncSetAuth, (event, auth: unknown) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (auth === null) {
      syncEngine.setAuth(null);
      return { ok: true };
    }
    const parsed = parseSyncAuth(auth);
    if (!parsed || !loadSettings(app.getPath('userData')).syncEnabled) return { ok: false };
    syncEngine.setAuth(parsed);
    return { ok: true };
  });

  ipcMain.handle(IPC_CHANNELS.syncStatus, (event) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    return { ok: true, status: syncEngine.status() };
  });

  ipcMain.handle(IPC_CHANNELS.syncKick, (event) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    syncEngine.kick();
    return { ok: true };
  });

  ipcMain.handle(IPC_CHANNELS.cacheClear, (event) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (store) store.clearCatalogs();
    return { ok: Boolean(store) };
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

  app.on('before-quit', () => {
    syncEngine.setAuth(null);
    syncEngine.stop();
    server?.stop();
    try {
      store?.backup();
      store?.close();
    } catch {
      /* closing must never block quitting */
    }
    store = null;
  });

  app.whenReady().then(async () => {
    // The shell grants no browser permission. Later phases allow specific ones deliberately.
    session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
    session.defaultSession.setPermissionCheckHandler(() => false);
    // The API records the user agent per device, so desktop tills are recognisable.
    session.defaultSession.setUserAgent(`${session.defaultSession.getUserAgent()} RibdigiDesktop/${app.getVersion()}`);

    void openLocalDatabase(); // the windows do not wait for it; the store is simply unavailable until it is open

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
