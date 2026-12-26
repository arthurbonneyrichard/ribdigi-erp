/**
 * A packaged app must not be drivable from outside. Chromium's remote debugging port gives any local program full
 * control of the page (and so of the preload bridge). The fuses already switch off Node's own inspector; this closes the
 * Chromium one. Developer builds (not packaged) are unaffected. The end-to-end tests run the packaged app, so they place a
 * marker file in the app's resources folder, which a normal install does not have.
 */
const DEBUG_SWITCHES = /^--(remote-debugging-(port|pipe)|remote-allow-origins|inspect(-brk|-port|-publish-uid)?|debug-?port|js-flags)\b/i;

export const DEBUG_MARKER_FILE = 'allow-e2e-debug';

export function debuggingRequested(argv: readonly string[]): boolean {
  return argv.some((a) => DEBUG_SWITCHES.test(a));
}

export function mayStartWithDebugging(opts: { packaged: boolean; markerExists: boolean }): boolean {
  return !opts.packaged || opts.markerExists;
}
