/**
 * "Let other devices on this network connect" (Lifetime edition). Off until the person turns it on, and every step is explained
 * first: what it allows, what it does not protect, and what the other device will show.
 */
import { clipboard, dialog } from 'electron';
import { execFile } from 'node:child_process';
import path from 'node:path';
import { ensureLanCert } from '../services/lanCert';
import { caFingerprint, lanAddresses, startLanProxy, INSTALL_PATH, type LanProxy } from '../services/lanProxy';
import { logLine } from '../services/log';
import { loadSettings, saveSettings } from '../services/settings';
import { makeLanCertificate } from './localEdition';

export const DEFAULT_MAX_DEVICES = 5;
const RULE = 'Ribdigi ERP Lifetime (shop network)';

/** One Windows firewall rule for this one port, only for devices on the same subnet, on any network type (home wifi is often labelled Public). Asks Windows for permission (UAC). */
export function addFirewallRule(port: number): Promise<boolean> {
  if (process.platform !== 'win32') return Promise.resolve(true);
  const rule = `advfirewall firewall add rule name="${RULE}" dir=in action=allow protocol=TCP localport=${port} remoteip=LocalSubnet profile=any`;
  const script = `netsh advfirewall firewall delete rule name="${RULE}" | Out-Null; $p = Start-Process netsh -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList '${rule.replace(/'/g, "''")}'; exit $p.ExitCode`;
  return new Promise((resolve) => {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { windowsHide: true, timeout: 120000 }, (err) => resolve(!err));
  });
}

export type LanSharingOptions = { userData: string; title: string; port: number; upstreamPort: number; secret: string; maxDevices?: number };

export class LanSharing {
  private proxy: LanProxy | null = null;
  private fingerprint = '';

  constructor(private readonly o: LanSharingOptions) {}

  get isOn(): boolean {
    return this.proxy !== null;
  }

  private get limit(): number {
    const fromEnv = Number(process.env.RIBDIGI_LAN_MAX_DEVICES);
    return Number.isInteger(fromEnv) && fromEnv >= 1 && fromEnv <= 50 ? fromEnv : (this.o.maxDevices ?? DEFAULT_MAX_DEVICES);
  }

  /** Addresses to type on the other device. */
  urls(): string[] {
    return lanAddresses().map((ip) => `https://${ip}:${this.o.port}`);
  }

  async start(): Promise<void> {
    if (this.proxy) return;
    const names = [...lanAddresses(), 'localhost'];
    const { key, cert, ca } = await ensureLanCert(path.join(this.o.userData, 'lan'), names, makeLanCertificate);
    this.fingerprint = caFingerprint(ca);
    this.proxy = await startLanProxy({ port: this.o.port, upstreamPort: this.o.upstreamPort, secret: this.o.secret, key, cert, ca, maxDevices: this.limit });
    logLine(path.join(this.o.userData, 'logs'), 'info', `other devices: door open on port ${this.o.port} for ${lanAddresses().join(', ') || 'no address found'}`);
  }

  async stop(): Promise<void> {
    const p = this.proxy;
    this.proxy = null;
    if (p) {
      await p.stop();
      logLine(path.join(this.o.userData, 'logs'), 'info', 'other devices: door closed');
    }
  }

  private remember(on: boolean): void {
    saveSettings(this.o.userData, { ...loadSettings(this.o.userData), lanEnabled: on });
  }

  /** At app start: bring the door back if it was left on. A failure is told once and never stops the app. */
  async restore(): Promise<void> {
    if (!loadSettings(this.o.userData).lanEnabled) return;
    try {
      await this.start();
    } catch (err) {
      logLine(path.join(this.o.userData, 'logs'), 'error', `other devices: could not restore the door: ${(err as Error).message}`);
      void dialog.showMessageBox({ type: 'warning', title: this.o.title, message: 'Other devices cannot connect right now', detail: `${(err as Error).message}\n\nThis computer's own ERP is not affected. Open Window, then "Other devices on this network..." to try again.`, noLink: true });
    }
  }

  /** The Window menu item. */
  async dialog(): Promise<void> {
    if (!this.proxy) return this.askToTurnOn();
    const urls = this.urls();
    const r = await dialog.showMessageBox({
      type: 'info',
      title: this.o.title,
      message: 'Other devices can connect',
      detail:
        `On the other device, open a browser and go to:\n\n${urls.join('\n') || '(no shop network address found)'}\n\n` +
        `Connected in the last 15 minutes: ${this.proxy.devices().length} of ${this.limit} devices.\n\n` +
        'To remove the "not secure" warning, do this once on each device: open\n' +
        `${lanAddresses().map((ip) => `http://${ip}:${this.o.port}${INSTALL_PATH}`).join('\n') || '(no address)'}\n` +
        'and follow the steps there (note: http:// for this one page). Its security number must match:\n' +
        `${this.fingerprint}\n\n` +
        'Until then you can still choose Advanced, then Continue; the connection is encrypted either way. Keep this computer on and the ERP open while the other devices work. ' +
        'If this computer\'s address changes, give it a fixed address in your router so it stays the same.',
      buttons: ['Copy address', 'Turn off', 'Close'],
      defaultId: 2,
      cancelId: 2,
      noLink: true,
    });
    if (r.response === 0 && urls[0]) clipboard.writeText(urls[0]);
    if (r.response === 1) {
      await this.stop();
      this.remember(false);
      void dialog.showMessageBox({ type: 'info', title: this.o.title, message: 'Other devices can no longer connect', noLink: true });
    }
  }

  private async askToTurnOn(): Promise<void> {
    const r = await dialog.showMessageBox({
      type: 'question',
      title: this.o.title,
      message: 'Let other devices on this network use this ERP?',
      detail:
        'Other computers, tablets and phones on this shop network will be able to open the ERP through this computer and sign in with their own accounts.\n\n' +
        'Please know:\n' +
        ' - This computer holds the only copy of the data. It must stay on and the ERP must stay open. Back up often.\n' +
        ' - Anyone on this network who knows the address can reach the sign-in page, so every person needs their own account and password. Use it on a network you trust, never on public wifi.\n' +
        ' - Only devices on a private (shop) network can connect, never the internet. Do not forward a port on the router to this computer.\n' +
        ` - At most ${this.limit} different devices at a time.\n` +
        ' - Printers and the cash drawer stay connected to this computer. Receipts printed from another device are not sent to them.\n' +
        ' - Next, Windows will ask permission (a shield prompt) to add one firewall rule for this port, for devices on your own network only. Please say Yes, or other devices cannot connect.',
      buttons: ['Turn on', 'Cancel'],
      defaultId: 1,
      cancelId: 1,
      noLink: true,
    });
    if (r.response !== 0) return;
    logLine(path.join(this.o.userData, 'logs'), 'info', 'other devices: turn on chosen');
    try {
      await this.start();
    } catch (err) {
      logLine(path.join(this.o.userData, 'logs'), 'error', `other devices: could not turn on: ${(err as Error).message}`);
      dialog.showErrorBox(this.o.title, `Could not turn this on. ${(err as Error).message}`);
      return;
    }
    this.remember(true);
    const ruleOk = await addFirewallRule(this.o.port);
    logLine(path.join(this.o.userData, 'logs'), ruleOk ? 'info' : 'warn', `other devices: firewall rule ${ruleOk ? 'added' : 'not added'}`);
    if (!ruleOk) {
      await dialog.showMessageBox({ type: 'warning', title: this.o.title, message: 'Windows did not allow the firewall rule', detail: 'Other devices will probably not be able to connect. Turn this on again and answer Yes to the Windows prompt, or ask your IT person to allow incoming TCP port ' + this.o.port + ' from your local network.', noLink: true });
    }
    await this.dialog();
  }
}
