/**
 * Ribdigi ERP Desktop (Electron shell) exposes a small frozen bridge as `window.ribdigiDesktop`.
 * In a normal browser it is absent, and every helper here falls back to the web behaviour.
 */

type RibdigiDesktopBridge = {
  isDesktop: true;
  version: string;
  getAppInfo: () => Promise<{ name: string; version: string; platform: string }>;
};

function bridge(): RibdigiDesktopBridge | null {
  if (typeof window === 'undefined') return null;
  const b = (window as unknown as { ribdigiDesktop?: RibdigiDesktopBridge }).ribdigiDesktop;
  return b && b.isDesktop === true ? b : null;
}

export function isDesktopApp(): boolean {
  return bridge() !== null;
}

/** What this device reports as its app version: `desktop-<version>` in the shell, else the given web label. */
export function appVersionLabel(webLabel: string): string {
  const b = bridge();
  const v = b && typeof b.version === 'string' ? b.version.replace(/[^0-9A-Za-z.+-]/g, '').slice(0, 30) : '';
  return v && v !== 'unknown' ? `desktop-${v}` : webLabel;
}
