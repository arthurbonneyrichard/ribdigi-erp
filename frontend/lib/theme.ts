/** Per-user Light / Dark / System preference (browser-local). Not tenant-wide. */

/** What is painted: always written to <html data-theme>. */
export type ThemeMode = 'light' | 'dark';
/** What the person chose. `system` follows the device setting. */
export type ThemePreference = ThemeMode | 'system';

/** Default dashboard theme for new users (and login when no preference). */
export const DEFAULT_THEME: ThemeMode = 'light';
export const SYSTEM_DARK_QUERY = '(prefers-color-scheme: dark)';

const LEGACY_KEY = 'theme';
const ACTIVE_USER_KEY = 'ribdigi.theme.userId';
/** Last choice used on this browser, used only while nobody is signed in. */
const DEVICE_KEY = 'ribdigi.theme.device';

export function themeKeyForUser(userId: string): string {
  return `ribdigi.theme.${String(userId || '').trim()}`;
}

function isPreference(value: unknown): value is ThemePreference {
  return value === 'light' || value === 'dark' || value === 'system';
}

export function resolveTheme(preference: ThemePreference): ThemeMode {
  if (preference !== 'system') return preference;
  const dark = typeof window !== 'undefined' && window.matchMedia?.(SYSTEM_DARK_QUERY).matches;
  return dark ? 'dark' : 'light';
}

/** The choice now on screen (set by `applyTheme` and by the script that runs before paint). */
function shownPreference(): ThemePreference | null {
  if (typeof document === 'undefined') return null;
  const chosen = document.documentElement.getAttribute('data-theme-choice');
  if (isPreference(chosen)) return chosen;
  const painted = document.documentElement.getAttribute('data-theme');
  return isPreference(painted) ? painted : null;
}

export function applyTheme(preference: ThemePreference): void {
  if (typeof document === 'undefined') return;
  document.documentElement.setAttribute('data-theme', resolveTheme(preference));
  document.documentElement.setAttribute('data-theme-choice', preference);
}

/** While the choice is `system`, repaint when the device switches between light and dark. */
export function followSystemTheme(): () => void {
  if (typeof window === 'undefined' || !window.matchMedia) return () => undefined;
  const query = window.matchMedia(SYSTEM_DARK_QUERY);
  const onChange = () => {
    if (shownPreference() === 'system') applyTheme('system');
  };
  query.addEventListener('change', onChange);
  return () => query.removeEventListener('change', onChange);
}

/** Apply and persist theme for one authenticated user only. */
export function writeUserTheme(userId: string, preference: ThemePreference): void {
  if (typeof localStorage === 'undefined') return;
  const id = String(userId || '').trim();
  if (!id || !isPreference(preference)) return;
  localStorage.setItem(themeKeyForUser(id), preference);
  localStorage.setItem(ACTIVE_USER_KEY, id);
  // Drop legacy global key so the next user on this browser cannot inherit it.
  localStorage.removeItem(LEGACY_KEY);
  applyTheme(preference);
}

/**
 * Load theme for the signed-in user. Migrates a one-time legacy `theme` value
 * into that user's scoped key, then removes the global key.
 * New users (no saved preference) get light/white mode by default.
 */
export function loadUserTheme(userId: string): ThemePreference {
  if (typeof localStorage === 'undefined') return DEFAULT_THEME;
  const id = String(userId || '').trim();
  if (!id) {
    applyTheme(DEFAULT_THEME);
    return DEFAULT_THEME;
  }

  const scoped = localStorage.getItem(themeKeyForUser(id));
  if (isPreference(scoped)) {
    localStorage.setItem(ACTIVE_USER_KEY, id);
    applyTheme(scoped);
    return scoped;
  }

  const legacy = localStorage.getItem(LEGACY_KEY);
  // First login / no preference: white (light) dashboard by default.
  const preference: ThemePreference = isPreference(legacy) ? legacy : DEFAULT_THEME;
  writeUserTheme(id, preference);
  return preference;
}

/**
 * After logout: forget the active user but keep the theme on screen, so signing out in dark
 * mode stays dark. The sign-in page uses this device-level value only; the next person who
 * signs in gets their own saved theme (or light when they have none), never this one.
 */
export function clearSessionTheme(): void {
  if (typeof localStorage === 'undefined') return;
  const shown = shownPreference() || DEFAULT_THEME;
  localStorage.setItem(DEVICE_KEY, shown);
  localStorage.removeItem(ACTIVE_USER_KEY);
  localStorage.removeItem(LEGACY_KEY);
  applyTheme(shown);
}
