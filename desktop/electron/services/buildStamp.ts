import fs from 'node:fs';
import path from 'node:path';

/** Names one installed build. A new installer changes the app file, so the stamp changes even when the version number does not. */
export function buildStamp(version: string, appFileMtimeMs: number): string {
  return `${version}:${Math.round(appFileMtimeMs)}`;
}

/**
 * True when this build differs from the one that last ran here (and remembers this one). The app then clears the web cache and
 * the service worker once, so a person who upgrades never keeps seeing the screens of the old version. Records, settings and
 * the offline sales queue are not touched: they live elsewhere.
 */
export function takeCacheReset(userData: string, stamp: string): boolean {
  const file = path.join(userData, 'build-stamp.txt');
  let before = '';
  try {
    before = fs.readFileSync(file, 'utf8').trim();
  } catch {
    /* first run */
  }
  if (before === stamp) return false;
  try {
    fs.mkdirSync(userData, { recursive: true });
    fs.writeFileSync(file, stamp, 'utf8');
  } catch {
    return false; // cannot remember it: do not clear on every start
  }
  return true;
}
