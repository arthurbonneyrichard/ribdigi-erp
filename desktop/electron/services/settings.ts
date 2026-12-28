/** Small local settings file in the app's own data folder. No secrets are stored here. */
import fs from 'node:fs';
import path from 'node:path';

export type AppMode = 'erp' | 'pos';

/** `syncEnabled: false` stops the background sync (support and testing); sales then go out from the till page as in a browser. */
/** `lanEnabled`: Lifetime edition only. Lets other devices on the shop network use this PC's ERP. Off until the person turns it on. */
export type DesktopSettings = { lastMode: AppMode; syncEnabled: boolean; lanEnabled: boolean };

export const DEFAULT_SETTINGS: DesktopSettings = { lastMode: 'erp', syncEnabled: true, lanEnabled: false };

export function parseMode(value: unknown): AppMode | null {
  return value === 'erp' || value === 'pos' ? value : null;
}

export function loadSettings(dir: string): DesktopSettings {
  try {
    const raw = JSON.parse(fs.readFileSync(path.join(dir, 'settings.json'), 'utf8')) as Record<string, unknown>;
    return { lastMode: parseMode(raw.lastMode) ?? DEFAULT_SETTINGS.lastMode, syncEnabled: raw.syncEnabled !== false, lanEnabled: raw.lanEnabled === true };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

/** Writes through a temporary file so a crash never leaves half a file. */
export function saveSettings(dir: string, settings: DesktopSettings): void {
  fs.mkdirSync(dir, { recursive: true });
  const target = path.join(dir, 'settings.json');
  const tmp = `${target}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify({ lastMode: settings.lastMode, syncEnabled: settings.syncEnabled, lanEnabled: settings.lanEnabled }), 'utf8');
  fs.renameSync(tmp, target);
}

/** CLI flag > environment > saved setting. */
export function resolveStartMode(argv: readonly string[], env: Record<string, string | undefined>, saved: DesktopSettings): AppMode {
  if (argv.includes('--pos')) return 'pos';
  if (argv.includes('--erp')) return 'erp';
  return parseMode((env.RIBDIGI_MODE || '').trim().toLowerCase()) ?? saved.lastMode;
}
