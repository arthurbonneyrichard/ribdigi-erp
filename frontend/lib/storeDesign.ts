/** Online store design: the shop's chosen template and colours. Text colours are picked for contrast. */

import type { CSSProperties } from 'react';

export type StoreDesign = {
  primary: string | null;
  accent: string | null;
  background: string | null;
  header_color: string | null;
  card_color: string | null;
  text_color: string | null;
  price_color: string | null;
  footer_color: string | null;
  font: 'sans' | 'serif' | 'elegant' | 'modern' | 'rounded';
  corners: 'round' | 'soft' | 'sharp';
  cards: 'shadow' | 'outline' | 'flat';
  header: 'solid' | 'light';
  hero: 'full' | 'split' | 'plain';
  layout: 'grid' | 'large' | 'list';
  image_shape: 'square' | 'portrait' | 'wide';
  align: 'left' | 'center';
  show_stock: boolean;
  show_description: boolean;
  show_whatsapp: boolean;
  headline: string | null;
  intro: string | null;
};

/** Messages between the Design tab and its preview of the shop (same origin only). */
export const STORE_DESIGN_MESSAGE = 'ribdigi-store-design';
export const STORE_READY_MESSAGE = 'ribdigi-store-ready';

const HEX = /^#[0-9A-Fa-f]{6}$/;
const INK = '#10211B';
const WHITE = '#FFFFFF';
const BLACK = '#000000';

const channels = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

function luminance(hex: string): number {
  const [r, g, b] = channels(hex)
    .map((v) => v / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

/** White or near-black, whichever reads better on this colour. */
function readable(bg: string): string {
  const best = contrast(bg, WHITE) >= contrast(bg, INK) ? WHITE : INK;
  if (contrast(bg, best) >= 4.5) return best;
  // Mid-tone colours: pure black clears the line where the softer ink does not.
  return contrast(bg, BLACK) >= contrast(bg, WHITE) ? BLACK : WHITE;
}

/** `share` of colour a, the rest colour b. */
function mix(a: string, b: string, share: number): string {
  const other = channels(b);
  return `#${channels(a)
    .map((v, i) => Math.round(share * v + (1 - share) * other[i]).toString(16).padStart(2, '0'))
    .join('')
    .toUpperCase()}`;
}

/** A shade that moves away from the text colour, so the text stays readable on it. */
const away = (bg: string, share: number) => mix(bg, readable(bg) === WHITE ? BLACK : WHITE, share);

const own = (c?: string | null) => (c && HEX.test(c) ? c.toUpperCase() : null);

type Palette = {
  page: string;
  surface: string;
  pageText: string;
  cardText: string;
};

/** The page and card colours, with writing that can be read on each. */
function palette(d?: StoreDesign): Palette {
  const background = own(d?.background);
  const page = background || WHITE;
  const surface = own(d?.card_color) || (background && readable(background) === WHITE ? mix(background, WHITE, 0.92) : page);
  const chosen = own(d?.text_color);
  const textOn = (bg: string) => (chosen && contrast(chosen, bg) >= 4.5 ? chosen : readable(bg));
  return { page, surface, pageText: textOn(page), cardText: textOn(surface) };
}

/** Colour choices the shop cannot use as picked, because shoppers could not read them. */
export function colourWarnings(d: StoreDesign): Partial<Record<'text_color' | 'price_color', string>> {
  const { page, surface } = palette(d);
  const out: Partial<Record<'text_color' | 'price_color', string>> = {};
  const text = own(d.text_color);
  if (text && (contrast(text, page) < 4.5 || contrast(text, surface) < 4.5)) {
    out.text_color = 'Hard to read on this page or card colour, so a readable colour is used there instead.';
  }
  const price = own(d.price_color);
  if (price && contrast(price, surface) < 3) {
    out.price_color = 'Too faint on the product cards, so prices use a readable colour instead.';
  }
  return out;
}

/** The shop's colours as CSS variables. With no colours chosen the standard look stays untouched. */
export function storeDesignVars(d?: StoreDesign): CSSProperties {
  const primary = own(d?.primary);
  const accent = own(d?.accent);
  const background = own(d?.background);
  const header = own(d?.header_color);
  const card = own(d?.card_color);
  const text = own(d?.text_color);
  const price = own(d?.price_color);
  const footer = own(d?.footer_color);
  const vars: Record<string, string> = {};
  const { page, surface, pageText, cardText } = palette(d);

  /** The main colour where it stands out from what is behind it, otherwise the writing colour. */
  const headingOn = (bg: string, ink: string) => {
    if (text && ink === text) return text;
    return primary && contrast(primary, bg) >= 4.5 ? primary : ink;
  };

  if (primary) {
    const on = readable(primary);
    vars['--sf-primary'] = primary;
    vars['--sf-on-primary'] = on;
    vars['--sf-hover'] = away(primary, 0.82);
    vars['--sf-hero'] = `linear-gradient(135deg,${primary} 0%,${away(primary, 0.78)} 100%)`;
    vars['--sf-hero-ink'] = on;
    vars['--sf-veil'] = `linear-gradient(90deg,${primary}E6 0%,${primary}B3 70%,transparent 100%)`;
    vars['--sf-foot'] = away(primary, 0.7);
    vars['--sf-foot-ink'] = on;
    vars['--sf-foot-link'] = on;
    vars['--sf-foot-muted'] = on;
  }

  if (header) {
    const on = readable(header);
    vars['--sf-bar'] = header;
    vars['--sf-on-bar'] = on;
    vars['--sf-bar-hover'] = away(header, 0.82);
    vars['--sf-bar-light'] = header;
    vars['--sf-on-bar-light'] = on;
  }

  if (footer) {
    const on = readable(footer);
    vars['--sf-foot'] = footer;
    vars['--sf-foot-ink'] = on;
    vars['--sf-foot-link'] = on;
    vars['--sf-foot-muted'] = on;
  }

  if (background || card || text || primary) {
    // Writing on the page itself.
    if (background) vars['--sf-page'] = background;
    if (background || text) {
      vars['--ink'] = pageText;
      vars['--muted'] = mix(pageText, page, 0.78);
    }
    if (background) {
      vars['--sand'] = background;
      vars['--white'] = surface;
      vars['--line'] = mix(pageText, page, 0.18);
      vars['--mist'] = mix(pageText, page, 0.06);
    }
    vars['--sf-heading'] = headingOn(page, pageText);
    // Writing on product cards and boxes, which may be a different shade from the page.
    const heading = headingOn(surface, cardText);
    vars['--sf-card'] = surface;
    vars['--sf-card-ink'] = cardText;
    vars['--sf-card-muted'] = mix(cardText, surface, 0.78);
    vars['--sf-card-line'] = mix(cardText, surface, 0.18);
    vars['--sf-card-mist'] = mix(cardText, surface, 0.06);
    vars['--sf-card-heading'] = heading;
    vars['--sf-price-ink'] = heading;
    // The light top bar sits on the card colour, so its writing must be picked for that colour.
    if (!header) {
      vars['--sf-bar-light'] = surface;
      vars['--sf-on-bar-light'] = cardText;
    }
  }

  if (price && contrast(price, surface) >= 3) vars['--sf-price-ink'] = price;

  if (accent) {
    const hover = away(accent, 0.82);
    vars['--sf-accent'] = accent;
    vars['--sf-on-accent'] = readable(accent);
    vars['--sf-accent-hover'] = hover;
    vars['--sf-on-accent-hover'] = readable(hover);
  }
  if (accent || background || card) {
    const soft = mix(accent || '#4AB012', surface, 0.18);
    vars['--sf-soft'] = soft;
    vars['--sf-on-soft'] = readable(soft);
  }
  return vars as CSSProperties;
}

export function storeDesignClass(d?: StoreDesign): string {
  if (!d) return 'sf-shell';
  return [
    'sf-shell',
    d.background || d.primary || d.card_color || d.text_color ? 'sf-themed' : '',
    `sf-font-${d.font}`,
    `sf-corners-${d.corners}`,
    `sf-cards-${d.cards}`,
    `sf-header-${d.header}`,
    `sf-layout-${d.layout}`,
    `sf-shape-${d.image_shape}`,
    `sf-align-${d.align}`,
  ]
    .filter(Boolean)
    .join(' ');
}

export function whatsappLink(phone: string | null | undefined, shop: string): string {
  const digits = String(phone || '').replace(/\D/g, '');
  if (digits.length < 8) return '';
  return `https://wa.me/${digits}?text=${encodeURIComponent(`Hello ${shop}, I have a question about your online store.`)}`;
}
