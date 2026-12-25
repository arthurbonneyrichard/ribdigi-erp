/** Asks the Ribdigi server for a licence, once. After this the app needs no server. */
import { checkLicence, REASON_TEXT } from './licence';

export type FetchLike = (url: string, init: { method: string; headers: Record<string, string>; body: string; signal?: AbortSignal }) => Promise<{ status: number; json: () => Promise<unknown> }>;

export type OnlineResult = { ok: true; licenceText: string } | { ok: false; message: string };

/** The code is typed by a person: tolerate spaces, lower case and a missing "RIB-" dash layout. */
export function tidyCode(raw: string): string {
  const letters = raw.toUpperCase().replace(/[^A-Z0-9]/g, '');
  const body = letters.startsWith('RIB') ? letters.slice(3) : letters;
  return `RIB-${body.slice(0, 4)}-${body.slice(4, 8)}-${body.slice(8, 12)}`;
}

export async function activateOnline(opts: {
  fetchFn: FetchLike;
  apiBase: string;
  code: string;
  machine: string;
  publicKeyPem: string;
  timeoutMs?: number;
}): Promise<OnlineResult> {
  const code = tidyCode(opts.code);
  if (!/^RIB-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$/.test(code)) return { ok: false, message: 'That does not look like an activation code. It starts with RIB- and has 12 letters and numbers.' };
  let res;
  try {
    res = await opts.fetchFn(`${opts.apiBase.replace(/\/$/, '')}/public/licence/activate`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ code, machine: opts.machine }),
      signal: AbortSignal.timeout(opts.timeoutMs ?? 20000),
    });
  } catch {
    return { ok: false, message: 'Could not reach the Ribdigi activation server. Check the internet connection, or use a licence file instead.' };
  }
  let body: { data?: { licence?: unknown }; detail?: unknown } = {};
  try {
    body = (await res.json()) as typeof body;
  } catch {
    /* not JSON */
  }
  if (res.status === 200 && typeof body.data?.licence === 'string') {
    const check = checkLicence(body.data.licence, opts.publicKeyPem, opts.machine);
    if (!check.ok) return { ok: false, message: `The server sent a licence this app does not accept. ${REASON_TEXT[check.reason]}` };
    return { ok: true, licenceText: body.data.licence };
  }
  if (res.status === 404) return { ok: false, message: 'This activation code is not valid. Check it and try again.' };
  if (res.status === 409) return { ok: false, message: 'This code was already used on another computer. Contact Ribdigi House to move it.' };
  if (res.status === 429) return { ok: false, message: 'Too many tries. Wait a few minutes and try again.' };
  if (res.status === 503) return { ok: false, message: 'Online activation is not available right now. Use a licence file, or try again later.' };
  return { ok: false, message: `The activation server answered with an error (${res.status}).` };
}
