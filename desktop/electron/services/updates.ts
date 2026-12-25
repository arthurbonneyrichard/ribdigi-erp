/**
 * Update service (PHASE 10).
 *
 * Rules:
 *  - Off unless the build carries a REAL update address (https, public host). A placeholder or missing address means "no updates".
 *  - Never downloads or installs without the person saying yes.
 *  - Never installs silently on quit. Installing is always an explicit choice.
 *  - Waiting sales are stored in the local database, which survives the restart; the message says how many are waiting.
 *  - An unsigned build gets a plain warning: the update is checked only by its hash from the update host, so the host must be trusted.
 *
 * The updater itself is injected, so the logic is tested without Electron.
 */
import fs from 'node:fs';

export type ReleaseInfo = {
  version: string;
  /** True when the API address or update address is still a placeholder. Such a build is not for customers. */
  placeholder: boolean;
  signed: boolean;
  apiUrl: string;
  updateUrl: string | null;
  builtAt: string;
};

const PLACEHOLDER_HOST = /(^|\.)(example\.(com|org|net)|invalid|test|localhost|local|internal|lan|home)$/i;

/** Reads resources/release-info.json written by the release script. Returns null when missing or unreadable. */
export function readReleaseInfo(file: string): ReleaseInfo | null {
  try {
    const raw = JSON.parse(fs.readFileSync(file, 'utf8')) as Partial<ReleaseInfo>;
    if (typeof raw.version !== 'string') return null;
    return {
      version: raw.version,
      placeholder: raw.placeholder !== false,
      signed: raw.signed === true,
      apiUrl: typeof raw.apiUrl === 'string' ? raw.apiUrl : '',
      updateUrl: typeof raw.updateUrl === 'string' && raw.updateUrl ? raw.updateUrl : null,
      builtAt: typeof raw.builtAt === 'string' ? raw.builtAt : '',
    };
  } catch {
    return null;
  }
}

/** A real feed is https, has a public-looking host, and is not an example/placeholder address. */
export function isRealFeed(url: string | null | undefined): boolean {
  if (!url) return false;
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return false;
  }
  if (u.protocol !== 'https:' || u.username || u.password) return false;
  if (!u.hostname.includes('.')) return false;
  if (/^\d+\.\d+\.\d+\.\d+$/.test(u.hostname)) return false; // raw IPs are not accepted as a feed
  return !PLACEHOLDER_HOST.test(u.hostname);
}

export type UpdateInfoLike = { version: string };

/** The small part of electron-updater this service uses. */
export interface UpdaterLike {
  autoDownload: boolean;
  autoInstallOnAppQuit: boolean;
  allowDowngrade: boolean;
  setFeedURL(options: { provider: 'generic'; url: string }): void;
  on(event: 'update-available' | 'update-not-available' | 'update-downloaded' | 'error', listener: (arg: never) => void): unknown;
  checkForUpdates(): Promise<unknown>;
  downloadUpdate(): Promise<unknown>;
  quitAndInstall(isSilent?: boolean, isForceRunAfter?: boolean): void;
}

export type UpdateDeps = {
  updater: UpdaterLike;
  release: ReleaseInfo | null;
  /** Shows a message with buttons; resolves with the index of the button pressed (0 = first). */
  ask: (message: string, detail: string, buttons: string[]) => Promise<number>;
  /** How many sales/records are stored on this PC and not yet sent. */
  pendingCount: () => number;
  log: (level: 'info' | 'warn' | 'error', message: string) => void;
};

export type UpdateState = 'disabled' | 'idle' | 'checking' | 'available' | 'downloading' | 'downloaded' | 'error';

export class UpdateService {
  state: UpdateState = 'disabled';
  /** Why updates are off, or null when they are on. */
  disabledReason: string | null = null;
  private prompted = false;

  constructor(private readonly deps: UpdateDeps) {}

  /** Wires the updater. Returns true when updates are active. */
  start(): boolean {
    const { release, updater } = this.deps;
    if (!release) return this.off('no release information in this build');
    if (release.placeholder) return this.off('placeholder build');
    if (!isRealFeed(release.updateUrl)) return this.off('no real update address in this build');

    updater.autoDownload = false; // the person decides
    updater.autoInstallOnAppQuit = false; // nothing installs unless the person chooses it
    updater.allowDowngrade = false;
    updater.setFeedURL({ provider: 'generic', url: release.updateUrl as string });

    updater.on('update-available', ((info: UpdateInfoLike) => void this.onAvailable(info)) as never);
    updater.on('update-not-available', (() => {
      this.state = 'idle';
    }) as never);
    updater.on('update-downloaded', ((info: UpdateInfoLike) => void this.onDownloaded(info)) as never);
    updater.on('error', ((err: Error) => {
      this.state = 'error';
      this.deps.log('warn', `update check failed: ${err?.message ?? err}`);
    }) as never);
    this.state = 'idle';
    return true;
  }

  private off(reason: string): false {
    this.state = 'disabled';
    this.disabledReason = reason;
    this.deps.log('info', `updates off: ${reason}`);
    return false;
  }

  async checkNow(): Promise<void> {
    if (this.state === 'disabled' || this.state === 'checking' || this.state === 'downloading') return;
    this.state = 'checking';
    try {
      await this.deps.updater.checkForUpdates();
    } catch (err) {
      this.state = 'error';
      this.deps.log('warn', `update check failed: ${(err as Error).message}`);
    }
  }

  private unsignedNote(): string {
    return this.deps.release?.signed
      ? ''
      : '\n\nThis app is not code-signed, so Windows cannot confirm who published the update. Only continue if your administrator told you to expect it.';
  }

  private async onAvailable(info: UpdateInfoLike): Promise<void> {
    this.state = 'available';
    if (this.prompted) return; // one question per run; "Not now" waits for the next launch
    this.prompted = true;
    const choice = await this.deps.ask(
      `Version ${info.version} is available`,
      `You are using ${this.deps.release?.version}. Download the update now? Your work stays as it is.${this.unsignedNote()}`,
      ['Download', 'Not now'],
    );
    if (choice !== 0) {
      this.state = 'idle';
      return;
    }
    this.state = 'downloading';
    try {
      await this.deps.updater.downloadUpdate();
    } catch (err) {
      this.state = 'error';
      this.deps.log('warn', `update download failed: ${(err as Error).message}`);
    }
  }

  private async onDownloaded(info: UpdateInfoLike): Promise<void> {
    this.state = 'downloaded';
    const waiting = this.deps.pendingCount();
    const waitingNote =
      waiting > 0
        ? `\n\n${waiting} sale${waiting === 1 ? ' is' : 's are'} stored on this PC waiting to be sent. They are kept safely and will be sent after the restart. Connect to the internet soon after.`
        : '';
    const choice = await this.deps.ask(
      `Version ${info.version} is ready to install`,
      `The app will close and open again.${waitingNote}`,
      ['Restart and install', 'Later'],
    );
    if (choice === 0) {
      this.deps.log('info', `installing update ${info.version}`);
      this.deps.updater.quitAndInstall(false, true);
    }
    // "Later": nothing is installed. The person is asked again at the next check.
  }
}
