/** Plain-text log in the app's data folder, for support. Never write sale contents, tokens or passwords here. */
import fs from 'node:fs';
import path from 'node:path';

const MAX_BYTES = 512 * 1024;

export function logLine(dir: string, level: 'info' | 'warn' | 'error', message: string): void {
  try {
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, 'desktop.log');
    if (fs.existsSync(file) && fs.statSync(file).size > MAX_BYTES) {
      fs.renameSync(file, path.join(dir, 'desktop.old.log'));
    }
    fs.appendFileSync(file, `${new Date().toISOString()} ${level.toUpperCase()} ${message.replace(/\s+/g, ' ').slice(0, 800)}\n`);
  } catch {
    /* logging must never stop the app */
  }
}
