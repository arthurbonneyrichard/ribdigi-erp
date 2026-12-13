import type { CSSProperties } from 'react';

/** The colours a restaurant chose for its website, as the till lock screen wears them. */
export type SiteColors = { primary?: string | null; accent?: string | null; background?: string | null };

const HEX = /^#[0-9a-f]{6}$/i;
const hex = (v?: string | null) => (v && HEX.test(v.trim()) ? v.trim().toUpperCase() : null);

function lum(h: string): number {
  const ch = [1, 3, 5].map((i) => {
    const c = parseInt(h.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

export function lockContrast(a: string, b: string): number {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** Ink or white, whichever reads better on this colour. */
export function readableOn(bg: string): string {
  return lockContrast('#10211B', bg) >= lockContrast('#FFFFFF', bg) ? '#10211B' : '#FFFFFF';
}

function mix(a: string, b: string, t: number): string {
  const p = (i: number) => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - t) + parseInt(b.slice(i, i + 2), 16) * t);
  return '#' + [1, 3, 5].map((i) => p(i).toString(16).padStart(2, '0')).join('').toUpperCase();
}

/** CSS variables for the lock screen; with no colours chosen the standard green look stays. */
export function lockColorVars(c?: SiteColors | null): CSSProperties | undefined {
  const primary = hex(c?.primary);
  const accent = hex(c?.accent);
  const background = hex(c?.background);
  if (!primary && !accent && !background) return undefined;
  const v: Record<string, string> = {};
  if (primary) {
    v['--pl-brand-top'] = mix(primary, '#FFFFFF', 0.12);
    v['--pl-brand-mid'] = primary;
    v['--pl-brand-bot'] = mix(primary, '#000000', 0.35);
    v['--pl-brand-fg'] = readableOn(primary);
  }
  if (background) {
    v['--pl-pad-bg'] = background;
    v['--pl-pad-fg'] = readableOn(background);
    v['--pl-key-bg'] = lum(background) > 0.5 ? '#FFFFFF' : mix(background, '#FFFFFF', 0.12);
    v['--pl-key-fg'] = readableOn(lum(background) > 0.5 ? '#FFFFFF' : mix(background, '#FFFFFF', 0.12));
  }
  const padBg = background || '#FFFFFF';
  let tint = accent || primary;
  if (tint) {
    if (lockContrast(tint, padBg) < 3) tint = readableOn(padBg);
    v['--pl-tint'] = tint;
    v['--pl-tint-fg'] = readableOn(tint);
  }
  return v as CSSProperties;
}
