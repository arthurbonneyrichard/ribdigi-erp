/**
 * What the company's subscription package leaves switched off, as `/me.package_locked_features`
 * reports it. The server refuses the work itself; this only decides what the screens say.
 */
export type LockedFeature = {
  key: string;
  label: string;
  mode: 'block' | 'readonly';
  /** locked: the whole screen. banner: view only. partial: one part of the screen. */
  page: 'locked' | 'banner' | 'partial';
  nav: string[];
  upgrade_to: string;
  upgrade_to_name: string;
};

export type UpgradeAsk = {
  message: string;
  feature: string;
  feature_label: string;
  upgrade_to: string;
  upgrade_to_name: string;
};

export const UPGRADE_CODE = 'PACKAGE_UPGRADE_REQUIRED';
export const UPGRADE_EVENT = 'ribdigi:upgrade-required';

export function isPackageLocked(err: unknown): boolean {
  const detail = (err as { detail?: { code?: string } } | null)?.detail;
  return detail?.code === UPGRADE_CODE;
}

/** For a page that loads a package feature beside other things: locked means empty, not broken. */
export function hideIfLocked(err: unknown): { data: null } {
  if (isPackageLocked(err)) return { data: null };
  throw err;
}

export function announceUpgrade(detail: unknown) {
  if (typeof window === 'undefined') return;
  const ask = detail as (UpgradeAsk & { code?: string }) | null | undefined;
  if (!ask || ask.code !== UPGRADE_CODE) return;
  window.dispatchEvent(new CustomEvent<UpgradeAsk>(UPGRADE_EVENT, { detail: ask }));
}

/** The words for a refused request made with plain `fetch`; a package refusal also offers the upgrade. */
export async function refusalMessage(res: Response, fallback = 'Request failed'): Promise<string> {
  const body = (await res.json().catch(() => ({}))) as { detail?: unknown; message?: string };
  const detail = body.detail;
  if (typeof detail === 'string' && detail) return detail;
  announceUpgrade(detail);
  return (detail as { message?: string } | null | undefined)?.message || body.message || fallback;
}

function matches(entry: string, path: string, search: string): boolean {
  const [base, query] = entry.split('?');
  if (query) {
    if (path !== base) return false;
    const have = new URLSearchParams(search);
    return Array.from(new URLSearchParams(query)).every(([k, v]) => have.get(k) === v);
  }
  return path === base || path.startsWith(`${base}/`);
}

/** Locks that belong to a screen. `href` may carry a query string. */
export function locksForHref(href: string, locked: LockedFeature[]): LockedFeature[] {
  const [beforeHash] = href.split('#');
  const [path, search = ''] = beforeHash.split('?');
  return locked.filter((feature) => (feature.nav || []).some((entry) => matches(entry, path, search)));
}
