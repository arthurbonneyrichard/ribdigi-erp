import { messageBox, errorBox } from './modernDialog';
import { app, BrowserWindow, dialog, ipcMain, Menu, net, safeStorage, session, shell, utilityProcess } from 'electron';
import { HardwareError, HardwareService } from '../hardware/service';
import { PrintError } from '../hardware/transport';
import { SyncEngine } from '../sync/engine';
import { parseSyncAuth } from '../sync/auth';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { cloudConfig, loadConfig, type DesktopConfig } from '../services/config';
import { startLocalServer, type ChildHandle, type Launcher, type LocalServer } from '../services/localServer';
import { OfflineStore } from '../storage/database';
import { loadOrCreateKey } from '../storage/keystore';
import { logLine } from '../services/log';
import { loadSettings, resolveStartMode, saveSettings, type AppMode } from '../services/settings';
import { isAllowedNavigation, isSafeExternalUrl } from '../security/navigation';
import { POS_HOME, isPosUrlAllowed, shouldReturnToPos } from '../security/posPaths';
import { IPC_CHANNELS, isTrustedSender } from '../security/ipcGuard';
import { isRequestAllowed } from '../security/egress';
import { UpdateService, readReleaseInfo, type UpdaterLike } from '../services/updates';
import { DEBUG_MARKER_FILE, debuggingRequested, mayStartWithDebugging } from '../security/debugging';
import { preloadPath, secureWebPreferences, versionArgument } from './window';
import { LanSharing } from './lanSharing';
import { resolveEdition, writeRole, type Role } from '../services/role';
import { clientConfig, downloadCa, fingerprintOf, loadPairing, parseAddress, savePairing, unpairedConfig, verifyServerCertificate, type Pairing } from '../services/clientPairing';
import { showPrompt } from './promptWindow';
import { limitsFor } from '../licence/plans';
import { buildStamp, takeCacheReset } from '../services/buildStamp';
import { backupDue, backupWithDialogs, createBackup, exportForServer, exportForServerWithDialogs, prepareLocalEdition, readEdition, resetAdminPasswordWithDialogs, type LocalEdition } from './localEdition';

const BUILD = readEdition(path.join(app.getAppPath(), 'resources', 'edition.json')).edition;
const USER_DATA_OVERRIDE = (process.argv.find((a) => a.startsWith('--user-data-dir=')) ?? '').slice('--user-data-dir='.length) || null;
const RESOLVED = resolveEdition({ build: BUILD, userDataOverride: USER_DATA_OVERRIDE, appData: app.getPath('appData') });
const EDITION = RESOLVED.edition;
const APP_NAME = EDITION === 'client' ? 'Ribdigi ERP Client' : 'Ribdigi ERP';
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

/** One installer, two roles: asks what this computer is, remembers it, and restarts. Nothing on disk is deleted by a change. */
async function chooseRole(changing: boolean): Promise<void> {
  const current: Role = EDITION === 'local' ? 'server' : EDITION === 'client' ? 'client' : 'cloud';
  const badge = (r: Role) => (changing && r === current ? 'Current' : undefined);
  const r = await showPrompt({
    title: 'Ribdigi ERP',
    heading: changing ? 'What is this computer?' : 'How will this computer be used?',
    note:
      RESOLVED.existingData && !changing
        ? 'This computer already has Ribdigi Lifetime data. Choose "main computer" to keep using it. Nothing is deleted.'
        : changing
          ? 'The app will restart. Data already on this computer is kept, not deleted.'
          : 'Choose once. You can change it later from the Window menu.',
    fields: [],
    cards: [
      { id: 'server', icon: 'main', badge: badge('server'), title: 'Main computer', text: "Holds the shop's data and runs the ERP. A shop has only one. Keep it on while others work." },
      { id: 'client', icon: 'shop', badge: badge('client'), title: 'Another computer in the shop', text: 'Connects to the main computer and holds no data. Set up the main computer first.' },
      { id: 'cloud', icon: 'cloud', badge: badge('cloud'), title: 'Online Ribdigi server', text: 'Your data is kept on the Ribdigi online service. Needs internet. Nothing is stored here.' },
    ],
    buttons: [{ id: 'cancel', label: changing ? 'Cancel' : 'Not now' }],
  });
  if (!r || r.button === 'cancel') {
    if (!changing) app.quit();
    return;
  }
  if (r.button !== 'server' && r.button !== 'client' && r.button !== 'cloud') return;
  const role: Role = r.button;
  if (changing && role === current) return;
  writeRole({ userDataOverride: USER_DATA_OVERRIDE, appData: app.getPath('appData') }, role);
  app.relaunch();
  app.exit(0);
}

function start(): void {
  if (RESOLVED.needsChoice) {
    // A new install of the shop build: ask before anything starts, then restart as that role.
    void app.whenReady().then(() => chooseRole(false));
    return;
  }
  // The Lifetime edition keeps its data in its own folder and uses its own port, so it can sit next to the cloud app.
  // (The app name comes from package.json, which is shared, so without this both editions would use one data folder and one instance lock.)
  if (EDITION === 'local' && !process.argv.some((a) => a.startsWith('--user-data-dir'))) {
    app.setPath('userData', path.join(app.getPath('appData'), 'Ribdigi ERP Lifetime'));
  }
  // The Client edition connects to a main Lifetime computer; it has its own data folder and no local server or database.
  if (EDITION === 'client' && !process.argv.some((a) => a.startsWith('--user-data-dir'))) {
    app.setPath('userData', path.join(app.getPath('appData'), 'Ribdigi ERP Client'));
  }
  // The shop build used as the online-server role keeps its own folder, apart from the main-computer data.
  if (EDITION === 'cloud' && BUILD === 'shop' && !process.argv.some((a) => a.startsWith('--user-data-dir'))) {
    app.setPath('userData', path.join(app.getPath('appData'), 'Ribdigi ERP Online'));
  }
  if (!process.env.RIBDIGI_LOCAL_PORT && EDITION === 'local') process.env.RIBDIGI_LOCAL_PORT = '47832';
  let config: DesktopConfig;
  try {
    config = EDITION === 'client' ? (() => { const p = loadPairing(app.getPath('userData')); return p ? clientConfig(p) : unpairedConfig(); })() : BUILD === 'shop' && EDITION === 'cloud' ? cloudConfig() : loadConfig();
  } catch (err) {
    app.whenReady().then(() => fatal(`Cannot start: ${(err as Error).message}`));
    return;
  }

  if (
    debuggingRequested(process.argv) &&
    !mayStartWithDebugging({ packaged: app.isPackaged, markerExists: fs.existsSync(path.join(process.resourcesPath, DEBUG_MARKER_FILE)) })
  ) {
    // Never start a released app with a remote control port open.
    app.exit(3);
    return;
  }

  if (!app.requestSingleInstanceLock()) {
    app.quit();
    return;
  }

  const windows: Partial<Record<AppMode, BrowserWindow>> = {};
  let server: LocalServer | null = null;
  let lanSharing: LanSharing | null = null;
  let pairing: Pairing | null = EDITION === 'client' ? loadPairing(app.getPath('userData')) : null;
  let localEdition: LocalEdition | null = null;
  const launchSecret = crypto.randomBytes(32).toString('hex');
  let store: OfflineStore | null = null;
  let updates: UpdateService | null = null;
  let hardware: HardwareService | null = null;
  let hardwareWindow: BrowserWindow | null = null;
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

  // The window opens (with its splash) as soon as the licence is checked; the page loads once the data service and web server are ready.
  let readyGate: Promise<void> = Promise.resolve();
  let openGate: () => void = () => undefined;

  /** Client edition: ask for the main computer's address, show its security number, save only after the person confirms it matches. */
  async function pairWithPrompts(): Promise<Pairing | null> {
    let error: string | undefined;
    for (;;) {
      const answer = await showPrompt({
        title: APP_NAME,
        heading: 'Connect to the main computer',
        note: 'On the main computer open Ribdigi ERP, choose Window, then "Other devices on this network...", and turn it on. Type the address it shows (numbers such as 192.168.1.20).',
        error,
        fields: [{ name: 'address', label: 'Main computer address', type: 'text', placeholder: '192.168.1.20' }],
        buttons: [{ id: 'connect', label: 'Connect', primary: true }, { id: 'cancel', label: 'Cancel' }],
      });
      if (!answer || answer.button === 'cancel') return null;
      try {
        const { host, port } = parseAddress(answer.values.address ?? '');
        const ca = await downloadCa(host, port);
        const fingerprint = fingerprintOf(ca);
        const sure = await messageBox({
          type: 'question', title: APP_NAME, message: 'Does this security number match the one on the main computer?',
          detail: `${fingerprint}\n\nOn the main computer it is shown in Window, then "Other devices on this network...". Continue only if every part matches. If it does not, another device may be answering: choose No and tell your administrator.`,
          buttons: ['Yes, it matches', 'No'], defaultId: 1, cancelId: 1, noLink: true,
        });
        if (sure.response !== 0) { error = 'Not connected: the security number was not confirmed.'; continue; }
        const found: Pairing = { host, port, ca, fingerprint };
        savePairing(app.getPath('userData'), found);
        return found;
      } catch (err) {
        error = (err as Error).message;
      }
    }
  }

  let unreachableShown = false;
  /** Client edition: the main computer is off or not reachable. One calm question, never a stack of boxes. */
  async function mainComputerUnreachable(win: BrowserWindow, retry: () => void): Promise<void> {
    if (unreachableShown || win.isDestroyed()) return;
    unreachableShown = true;
    const r = await messageBox(win, {
      type: 'warning', title: APP_NAME, message: 'The main computer cannot be reached',
      detail: 'Check that the main computer is on, that Ribdigi ERP is open there with "Other devices on this network" turned on, and that this computer is on the same network.',
      buttons: ['Try again', 'Connect to a different main computer...', 'Exit'], defaultId: 0, cancelId: 2, noLink: true,
    });
    unreachableShown = false;
    if (r.response === 0) retry();
    else if (r.response === 1) void changeMainComputer();
    else app.quit();
  }

  async function changeMainComputer(): Promise<void> {
    const next = await pairWithPrompts();
    if (!next) return;
    app.relaunch();
    app.exit(0);
  }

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
        if (shouldReturnToPos(url, config.allowedOrigins)) void win.loadURL(new URL(POS_HOME, config.erpUrl).toString());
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
    if (EDITION !== 'client') {
      // A window can open before the local web server answers (or a browser error page can replace it). Try again a few times.
      let retries = 0;
      win.webContents.on('did-fail-load', (_e, code, _desc, url, isMain) => {
        if (!isMain || code === -3 || !url.startsWith(config.erpOrigin) || retries >= 8 || win.isDestroyed()) return;
        retries += 1;
        setTimeout(() => { if (!win.isDestroyed()) void win.loadURL(target).catch(() => undefined); }, 1500);
      });
    }
    if (EDITION === 'client') {
      win.webContents.on('did-fail-load', (_e, code, _desc, url, isMain) => {
        if (isMain && code !== -3 && url.startsWith(config.erpOrigin)) void mainComputerUnreachable(win, () => void win.loadURL(target).catch(() => undefined));
      });
    }
    void win
      .loadURL(splashUrl())
      .then(() => readyGate)
      .then(() => win.loadURL(target))
      .catch((err: Error & { errno?: number }) => {
        // ERR_ABORTED means another navigation took over (a redirect, or the till guard returning to /pos): not a failure.
        if (err.errno === -3 || /ERR_ABORTED/.test(err.message)) return;
        if (EDITION === 'client') return; // did-fail-load above asks the person what to do
        // Not blocking: a modal box would freeze the whole app, including background sync and printing.
        if (!win.isDestroyed()) void messageBox(win, { type: 'error', title: APP_NAME, message: `Cannot open the page: ${err.message}` });
      });
  }

  /** Opens the offline sales database. A failure is reported and the till keeps its browser queue. */
  async function openLocalDatabase(): Promise<void> {
    const dir = path.join(app.getPath('userData'), 'offline-store');
    try {
      const key = await loadOrCreateKey(dir, {
        isAvailable: () => safeStorage.isAsyncEncryptionAvailable(),
        seal: (plain) => safeStorage.encryptStringAsync(plain.toString('base64')),
        unseal: async (sealed) => Buffer.from((await safeStorage.decryptStringAsync(sealed)).result, 'base64'),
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
        void messageBox({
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
      void messageBox({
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

  // ---- Receipt printer and cash drawer, as far as the web page may use them (it can not choose devices or bytes)
  const hwMessage = (err: unknown): { ok: false; message: string } => ({
    ok: false,
    message: err instanceof HardwareError || err instanceof PrintError ? err.message : 'The printer could not be used',
  });

  ipcMain.handle(IPC_CHANNELS.printLocal, async (event, ref: unknown, text: unknown, again: unknown) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (!hardware) return { ok: false, message: 'Printing is not available yet' };
    try {
      const r = await hardware.printLocal(ref, text, again);
      return { ok: true, duplicate: r.duplicate };
    } catch (err) {
      return hwMessage(err);
    }
  });

  ipcMain.handle(IPC_CHANNELS.drawerKick, async (event) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    if (!hardware) return { ok: false, message: 'The cash drawer is not available yet' };
    try {
      await hardware.kickDrawer();
      return { ok: true };
    } catch (err) {
      return hwMessage(err);
    }
  });

  ipcMain.handle(IPC_CHANNELS.hardwareStatus, async (event) => {
    if (!trusted(event)) throw new Error('Untrusted sender');
    await hardware?.ready;
    const s = hardware?.getSettings();
    return { ok: Boolean(s), printerChosen: Boolean(s?.receiptTarget), paired: Boolean(s?.paired) };
  });

  // ---- The native Hardware settings window: only this window can choose devices or pair the till
  const fromHardwareWindow = (event: Electron.IpcMainInvokeEvent) =>
    Boolean(hardwareWindow && !hardwareWindow.isDestroyed() && event.sender === hardwareWindow.webContents && event.senderFrame?.parent === null);

  const hw = (name: string, fn: (event: Electron.IpcMainInvokeEvent, ...args: unknown[]) => unknown) =>
    ipcMain.handle(`ribdigi:hw:${name}`, (event, ...args: unknown[]) => {
      if (!fromHardwareWindow(event)) throw new Error('Untrusted sender');
      return fn(event, ...args);
    });

  hw('get', async () => (await hardware?.ready, { ...(hardware?.getSettings() ?? { receiptTarget: '', drawerTarget: '', label: 'Till', paired: false }), agent: hardware?.status().agent }));
  hw('list-printers', async () => {
    const list = await hardwareWindow?.webContents.getPrintersAsync();
    return (list ?? []).map((p) => p.name).filter((n) => n && n.length <= 120);
  });
  hw('save', (_e, v: unknown) => {
    const o = (v && typeof v === 'object' ? v : {}) as Record<string, unknown>;
    if (typeof o.receiptTarget !== 'string' || typeof o.drawerTarget !== 'string') return { ok: false, message: 'Those settings are not valid' };
    try {
      hardware?.setPrinters({ receiptTarget: o.receiptTarget, drawerTarget: o.drawerTarget, label: typeof o.label === 'string' ? o.label : undefined });
      return { ok: true, message: 'Saved' };
    } catch (err) {
      return hwMessage(err);
    }
  });
  hw('pair', async (_e, code: unknown, label: unknown) => {
    if (typeof code !== 'string' || typeof label !== 'string') return { ok: false, message: 'Enter the pairing code' };
    try {
      await masterKeySaved(app.getPath('userData')); // the sealed token is only useful once Windows has saved its own key
      await hardware?.pair(code, label);
      return { ok: true, message: 'Paired. Receipts from the ERP now print on this till.' };
    } catch (err) {
      return hwMessage(err);
    }
  });
  hw('unpair', () => {
    hardware?.unpair();
    return { ok: true, message: 'This till is no longer paired' };
  });
  hw('test-print', async () => {
    try {
      await hardware?.testPrint();
      return { ok: true, message: 'The printer accepted the test slip. Check that paper came out.' };
    } catch (err) {
      return hwMessage(err);
    }
  });
  hw('test-drawer', async () => {
    try {
      await hardware?.kickDrawer();
      return { ok: true, message: 'The drawer command was sent. Check that the drawer opened.' };
    } catch (err) {
      return hwMessage(err);
    }
  });

  function openHardwareWindow(): void {
    if (hardwareWindow && !hardwareWindow.isDestroyed()) {
      hardwareWindow.focus();
      return;
    }
    const html = fs.readFileSync(path.join(__dirname, 'hardware.html'), 'utf8');
    hardwareWindow = new BrowserWindow({
      width: 700,
      height: 780,
      title: 'Hardware settings',
      autoHideMenuBar: true,
      icon: path.join(__dirname, '..', '..', '..', 'resources', 'icon.png'),
      webPreferences: secureWebPreferences(path.join(__dirname, '..', 'preload', 'hardwarePreload.js')),
    });
    void hardwareWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
    hardwareWindow.on('closed', () => {
      hardwareWindow = null;
    });
  }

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
    // A redirect is a navigation too: an allowed page must not be able to bounce the window to another site.
    contents.on('will-redirect', (event, url) => {
      if (!isAllowedNavigation(url, config.allowedOrigins)) event.preventDefault();
    });
    // No developer tools in a released app.
    if (app.isPackaged) contents.on('devtools-opened', () => contents.closeDevTools());
  });

  // A bad or unknown certificate is never accepted, whatever the page asks.
  app.on('certificate-error', (event, _wc, _url, _error, _cert, callback) => {
    event.preventDefault();
    callback(false);
  });

  app.on('before-quit', () => {
    void lanSharing?.stop();
    hardware?.stop();
    syncEngine.setAuth(null);
    syncEngine.stop();
    server?.stop();
    localEdition?.backend.stop();
    try {
      store?.backup();
      store?.close();
    } catch {
      /* closing must never block quitting */
    }
    store = null;
  });

  // The activation and first-run prompts are windows of their own. Closing one to open the file picker (or the next
  // prompt) leaves no window for a moment, and that must not quit the app. Every path that should exit calls app.quit().
  let starting = true;
  app.whenReady().then(async () => {
    if (EDITION === 'client') {
      if (!pairing) {
        pairing = await pairWithPrompts();
        if (!pairing) {
          app.quit();
          return;
        }
        config = clientConfig(pairing);
      }
      // The main computer's certificate is its own: accept exactly the one signed by the authority the person confirmed.
      const paired = pairing;
      session.defaultSession.setCertificateVerifyProc((request, callback) => {
        if (request.hostname === paired.host) callback(verifyServerCertificate(paired, request.hostname, request.certificate.data) ? 0 : -2);
        else callback(-3);
      });
    }
    hardware = new HardwareService({
      dir: path.join(app.getPath('userData'), 'hardware'),
      seal: async (plain) => (await safeStorage.encryptStringAsync(plain)).toString('base64'),
      unseal: async (sealed) => (await safeStorage.decryptStringAsync(Buffer.from(sealed, 'base64'))).result,
      baseUrl: `${config.erpOrigin}/api/v1`,
      extraHeaders: config.mode === 'local' ? { [SECRET_HEADER]: launchSecret } : {},
      fetchFn: EDITION === 'client' ? (((url: string, init?: object) => net.fetch(url, init as RequestInit)) as unknown as typeof fetch) : undefined,
      log: (level, message) => logLine(path.join(app.getPath('userData'), 'logs'), level, `hardware: ${message}`),
    });
    hardware.start();
    // The shell grants no browser permission. Later phases allow specific ones deliberately.
    session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
    session.defaultSession.setPermissionCheckHandler(() => false);
    // Windows only reach the ERP, secure public sites, and nothing on this computer or the shop network (see egress.ts).
    let blockedLogged = 0;
    session.defaultSession.webRequest.onBeforeRequest({ urls: ['<all_urls>'] }, (details, callback) => {
      const allowed = isRequestAllowed(details.url, config.allowedOrigins);
      if (!allowed && blockedLogged < 20) {
        blockedLogged += 1;
        let host = '?';
        try { host = new URL(details.url).host; } catch { /* keep ? */ }
        logLine(path.join(app.getPath('userData'), 'logs'), 'warn', `blocked request to ${host}`);
      }
      callback({ cancel: !allowed });
    });
    // The API records the user agent per device, so desktop tills are recognisable.
    session.defaultSession.setUserAgent(`${session.defaultSession.getUserAgent()} RibdigiDesktop/${app.getVersion()}`);
    // A newly installed build must not keep showing the old build's pages from the web cache or the service worker.
    try {
      if (takeCacheReset(app.getPath('userData'), buildStamp(app.getVersion(), fs.statSync(app.getAppPath()).mtimeMs))) {
        await session.defaultSession.clearCache();
        await session.defaultSession.clearStorageData({ storages: ['serviceworkers', 'cachestorage'] });
        logLine(path.join(app.getPath('userData'), 'logs'), 'info', 'new build installed: web cache cleared');
      }
    } catch (err) {
      logLine(path.join(app.getPath('userData'), 'logs'), 'warn', `web cache not cleared: ${(err as Error).message}`);
    }

    if (EDITION !== 'client') void openLocalDatabase(); // the windows do not wait for it; the store is simply unavailable until it is open

    // Updates: on only when this build carries a real https update address (see services/updates.ts). Never silent.
    const release = readReleaseInfo(path.join(app.getAppPath(), 'resources', 'release-info.json'));
    updates = new UpdateService({
      updater: (require('electron-updater') as { autoUpdater: UpdaterLike }).autoUpdater,
      release,
      ask: async (message, detail, buttons) =>
        (await messageBox({ type: 'question', title: APP_NAME, message, detail, buttons, defaultId: 0, cancelId: buttons.length - 1, noLink: true })).response,
      pendingCount: () => {
        try {
          return Object.entries(store?.counts() ?? {}).reduce((n, [state, c]) => (state === 'synced' ? n : n + c), 0);
        } catch {
          return 0;
        }
      },
      log: (level, message) => logLine(path.join(app.getPath('userData'), 'logs'), level, `updates: ${message}`),
    });
    if (app.isPackaged && updates.start()) {
      setTimeout(() => void updates?.checkNow(), 30_000);
      setInterval(() => void updates?.checkNow(), 6 * 60 * 60 * 1000).unref();
    }

    const isLocalEdition = EDITION === 'local';
    Menu.setApplicationMenu(
      Menu.buildFromTemplate([
        {
          label: 'Window',
          submenu: [
            { label: 'Open ERP window', accelerator: 'CmdOrCtrl+Shift+E', click: () => openWindow('erp') },
            { label: 'Open Point of Sale window', accelerator: 'CmdOrCtrl+Shift+P', click: () => openWindow('pos') },
            ...(isLocalEdition
              ? [{ label: 'Move my data to the Ribdigi server...', click: () => { if (localEdition) void exportForServerWithDialogs(localEdition.userData, localEdition.licence); } }, { label: 'Reset the administrator password...', click: () => { if (localEdition) void resetAdminPasswordWithDialogs(localEdition.userData); } }, { label: 'Back up my data...', accelerator: 'CmdOrCtrl+Shift+B', click: () => { if (localEdition) void backupWithDialogs(localEdition.userData, localEdition.licence); } }, { label: 'Other devices on this network...', click: () => { if (lanSharing) void lanSharing.dialog(); else void messageBox({ type: 'info', title: APP_NAME, message: 'Please wait a moment', detail: 'The ERP is still starting.', noLink: true }); } }]
              : []),
            ...(BUILD === 'shop' ? [{ label: 'Change what this computer is...', click: () => void chooseRole(true) }] : []),
            ...(EDITION === 'client' ? [{ label: 'Connect to a different main computer...', click: () => void changeMainComputer() }] : []),
            { label: 'Hardware settings...', accelerator: 'CmdOrCtrl+Shift+H', click: () => openHardwareWindow() },
            {
              label: 'Check for updates',
              click: () => {
                if (updates && updates.state !== 'disabled') void updates.checkNow();
                else void messageBox({ type: 'info', title: APP_NAME, message: 'Updates are not set up in this build', detail: 'Ask your administrator for the latest installer.' });
              },
            },
            { type: 'separator' },
            { role: 'togglefullscreen' },
            { type: 'separator' },
            { role: 'quit' },
          ],
        },
      ]),
    );

    try {
      // Lifetime edition: check the licence and start the bundled data service before the web server.
      let earlyServer: Promise<LocalServer> | null = null;
      if (EDITION === 'local') {
        localEdition = await prepareLocalEdition({ userData: app.getPath('userData'), resourcesDir: path.join(app.getAppPath(), 'resources'), webOrigin: config.erpOrigin,
          onBackendStarting: () => {
            readyGate = new Promise<void>((resolve) => { openGate = resolve; });
            if (config.mode === 'local' && config.localPort !== null) {
              earlyServer = startLocalServer(utilityLauncher, webRoot(), config.localPort, launchSecret);
              earlyServer.catch(() => undefined);
            }
            openWindow(resolveStartMode(process.argv, process.env, loadSettings(app.getPath('userData'))));
          },
          // Only a test build (it has the debug marker file) may skip the screens.
          test: fs.existsSync(path.join(process.resourcesPath, DEBUG_MARKER_FILE))
            ? { adminPassword: process.env.RIBDIGI_E2E_ADMIN_PASSWORD, restoreFile: process.env.RIBDIGI_E2E_RESTORE_FILE, restorePassword: process.env.RIBDIGI_E2E_BACKUP_PASSWORD }
            : undefined });
        if (!localEdition) {
          app.quit();
          return;
        }
        void localEdition.backend.exited.then((code) => {
          if (BrowserWindow.getAllWindows().length) void errorBox(APP_NAME, `The data service stopped (code ${code}). Restart the app.`);
        });
      }
      // A test build can ask for a backup file at start (no screens); a real one reminds the person once a week.
      if (localEdition && process.env.RIBDIGI_E2E_BACKUP_OUT && fs.existsSync(path.join(process.resourcesPath, DEBUG_MARKER_FILE))) {
        fs.writeFileSync(process.env.RIBDIGI_E2E_BACKUP_OUT, await createBackup(localEdition.userData, localEdition.licence, process.env.RIBDIGI_E2E_BACKUP_PASSWORD || ''));
        if (process.env.RIBDIGI_E2E_EXPORT_OUT) fs.writeFileSync(process.env.RIBDIGI_E2E_EXPORT_OUT, await exportForServer(localEdition.userData, localEdition.licence, process.env.RIBDIGI_E2E_BACKUP_PASSWORD || ''));
      } else if (localEdition && !fs.existsSync(path.join(process.resourcesPath, DEBUG_MARKER_FILE)) && backupDue(localEdition.userData)) {
        setTimeout(() => {
          const le = localEdition;
          if (!le) return;
          void messageBox({ type: 'question', title: APP_NAME, message: 'Back up your data', detail: 'You have not made a backup in the last 7 days. A backup on a USB stick or cloud storage protects your books if this computer is lost or breaks.', buttons: ['Back up now', 'Later'], defaultId: 0, cancelId: 1, noLink: true }).then((r) => { if (r.response === 0) void backupWithDialogs(le.userData, le.licence); });
        }, 20_000);
      }
      if (config.mode === 'local' && config.localPort !== null) {
        server = await (earlyServer ?? startLocalServer(utilityLauncher, webRoot(), config.localPort, launchSecret));
        void server.exited.then((code) => {
          if (BrowserWindow.getAllWindows().length) {
            void errorBox(APP_NAME, `The built-in web server stopped (code ${code}). Restart the app.`);
          }
        });
        // Only this app's own session carries the secret, so only this app can use the local server.
        session.defaultSession.webRequest.onBeforeSendHeaders({ urls: [`${config.erpOrigin}/*`] }, (details, callback) => {
          callback({ requestHeaders: { ...details.requestHeaders, [SECRET_HEADER]: launchSecret } });
        });
      }
      const saved = loadSettings(app.getPath('userData'));
      if (localEdition && config.mode === 'local' && config.localPort !== null) {
        // Other devices on the shop network reach the ERP only through this HTTPS door (off until the person turns it on).
        lanSharing = new LanSharing({ userData: localEdition.userData, title: APP_NAME, port: config.localPort + 1, upstreamPort: config.localPort, secret: launchSecret, maxDevices: limitsFor(localEdition.licence).otherDevices ?? undefined });
        void lanSharing.restore();
      }
      openGate();
      openWindow(resolveStartMode(process.argv, process.env, saved));
      starting = false;
      if (process.argv.includes('--hardware')) openHardwareWindow();
    } catch (err) {
      server?.stop();
      localEdition?.backend.stop();
      fatal(`Cannot start: ${(err as Error).message}`);
    }
  });

  app.on('window-all-closed', () => {
    if (starting) return;
    if (process.platform !== 'darwin') app.quit();
  });
}

start();
