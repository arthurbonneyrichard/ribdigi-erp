/**
 * Addresses only a scanner asks the web app for: secret files, database dumps, other products' admin pages.
 * Nothing here exists in this app, so the proxy answers 404 and writes one log line (the web server keeps
 * no request log, so without it these visits leave no trace).
 */
const PROBE = /(^|\/)\.(env|git|aws|ssh|svn|htpasswd|htaccess)(\.|\/|$)|\.(sql|bak|pem)$|(^|\/)(wp-admin|wp-login\.php|wp-content|wp-includes|xmlrpc\.php|phpmyadmin)(\/|$)/i;

export function isProbePath(pathname: string): boolean {
  return !pathname.startsWith('/api/') && PROBE.test(pathname);
}

const PER_MINUTE = 30;
let windowStart = 0;
let written = 0;

/** At most PER_MINUTE lines, so a sweep cannot fill the log. No query string. */
export function probeLogLine(pathname: string, forwardedFor: string | null, now: number): string | null {
  if (now - windowStart >= 60_000) {
    windowStart = now;
    written = 0;
  }
  if (written >= PER_MINUTE) return null;
  written += 1;
  // The proxy appends the visitor's address at the end; anything before it was sent by the caller.
  const ip = (forwardedFor || '').split(',').pop()!.trim().slice(0, 64) || 'unknown';
  return JSON.stringify({ event: 'web_probe', ip, path: pathname.slice(0, 200) });
}
