/** Plain-text log in the app's data folder, for support. Never write sale contents, tokens or passwords here. */
import fs from 'node:fs';
import path from 'node:path';

const MAX_BYTES = 512 * 1024;

/** Defence in depth: if a message ever carries a credential by mistake, it never reaches the file. */
export function redact(message: string): string {
  return message
    .replace(/\beyJ[\w-]{5,}\.[\w-]{5,}\.[\w-]*/g, '[token]') // JWT access tokens
    .replace(/\b(Bearer|Basic)\s+[\w.~+/=-]{8,}/gi, '$1 [token]')
    .replace(/\brd[kp]_[\w-]{6,}/gi, '[token]') // API keys and print agent tokens
    .replace(/((?:password|passcode|secret|token|authorization)["']?\s*[:=]\s*["']?)[^\s"',;&]{3,}/gi, '$1[hidden]');
}

export function logLine(dir: string, level: 'info' | 'warn' | 'error', message: string): void {
  try {
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, 'desktop.log');
    if (fs.existsSync(file) && fs.statSync(file).size > MAX_BYTES) {
      fs.renameSync(file, path.join(dir, 'desktop.old.log'));
    }
    fs.appendFileSync(file, `${new Date().toISOString()} ${level.toUpperCase()} ${redact(message.replace(/\s+/g, ' ')).slice(0, 800)}\n`);
  } catch {
    /* logging must never stop the app */
  }
}
