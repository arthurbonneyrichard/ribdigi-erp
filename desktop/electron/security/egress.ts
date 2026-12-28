/**
 * What the app's windows may request. The web app's own CSP already limits scripts; this is a second, app-level fence that
 * does not need a list of providers:
 *   - only secure schemes leave the machine (https, wss), plus data:/blob:/about: for in-page content;
 *   - plain http/ws only to the configured ERP origin (the built-in local server or a development server);
 *   - a page can never reach this computer or the shop's private network (printers, routers, other tills' local ports) unless
 *     that address is the ERP origin itself. A compromised page therefore cannot probe or call devices on the LAN.
 * Not covered: a public host name that resolves to a private address (DNS rebinding).
 */
import net from 'node:net';
import { isPrivateAddress } from '../hardware/transport';

function isLocalName(host: string): boolean {
  const h = host.toLowerCase().replace(/^\[|\]$/g, '');
  if (h === 'localhost' || h.endsWith('.localhost') || h.endsWith('.local') || h.endsWith('.internal') || h.endsWith('.lan') || h.endsWith('.home')) return true;
  if (net.isIPv6(h)) return true; // IPv6 literals are never needed by the ERP
  if (net.isIPv4(h)) return isPrivateAddress(h) || h.startsWith('169.254.') || h.startsWith('0.') || h === '255.255.255.255';
  return !h.includes('.'); // single-label names such as "printer" or "router"
}

export function isRequestAllowed(rawUrl: string, allowedOrigins: readonly string[]): boolean {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    return false;
  }
  const scheme = url.protocol;
  if (scheme === 'data:' || scheme === 'blob:' || scheme === 'about:') return true;
  if (scheme === 'devtools:') return true;
  const origin = scheme === 'ws:' ? `http://${url.host}` : scheme === 'wss:' ? `https://${url.host}` : url.origin;
  if (allowedOrigins.includes(origin)) return scheme === 'http:' || scheme === 'https:' || scheme === 'ws:' || scheme === 'wss:';
  if (scheme !== 'https:' && scheme !== 'wss:') return false;
  if (url.username || url.password) return false;
  return !isLocalName(url.hostname);
}
