/** Ready-made looks for the online store. Shops can change anything after picking one. */

import type { StoreDesign } from '../../../lib/storeDesign';

export type Look = Omit<StoreDesign, 'show_stock' | 'show_description' | 'show_whatsapp' | 'headline' | 'intro'>;

const BASE: Look = {
  primary: null,
  accent: null,
  background: null,
  header_color: null,
  card_color: null,
  text_color: null,
  price_color: null,
  footer_color: null,
  font: 'sans',
  corners: 'round',
  cards: 'shadow',
  header: 'solid',
  hero: 'full',
  layout: 'grid',
  image_shape: 'square',
  align: 'left',
};

/** A template sets every look choice, so switching never leaves pieces of the last one behind. */
export const TEMPLATES: { name: string; use: string; look: Look }[] = [
  { name: 'Ribdigi classic', use: 'The standard look', look: BASE },
  {
    name: 'Fresh market',
    use: 'Groceries and provisions',
    look: { ...BASE, primary: '#0B6B3A', accent: '#F59E0B', background: '#FBFDF7', font: 'rounded' },
  },
  {
    name: 'Boutique',
    use: 'Fashion and beauty',
    look: { ...BASE, primary: '#831843', accent: '#DB2777', background: '#FDF2F8', font: 'elegant', corners: 'soft', cards: 'flat', header: 'light', hero: 'split', layout: 'large', image_shape: 'portrait', align: 'center' },
  },
  {
    name: 'Tech dark',
    use: 'Phones and electronics',
    look: { ...BASE, primary: '#1E293B', accent: '#38BDF8', background: '#0F172A', font: 'modern', corners: 'soft', cards: 'outline', image_shape: 'wide' },
  },
  {
    name: 'Hardware list',
    use: 'Spare parts and building supplies',
    look: { ...BASE, primary: '#27272A', accent: '#FACC15', background: '#FAFAFA', font: 'modern', corners: 'sharp', cards: 'outline', hero: 'plain', layout: 'list' },
  },
  {
    name: 'Sunset',
    use: 'Gifts and home goods',
    look: { ...BASE, primary: '#9A3412', accent: '#EA580C', background: '#FFF7ED', font: 'serif', corners: 'soft', hero: 'split' },
  },
  {
    name: 'Ocean',
    use: 'Pharmacy and health',
    look: { ...BASE, primary: '#0C4A6E', accent: '#0369A1', background: '#F0F9FF', header: 'light' },
  },
  {
    name: 'Black and gold',
    use: 'Premium goods',
    look: { ...BASE, primary: '#1C1917', accent: '#CA8A04', background: '#FAFAF9', font: 'serif', corners: 'sharp', layout: 'large', align: 'center' },
  },
  {
    name: 'Playful',
    use: 'Toys, kids and school items',
    look: { ...BASE, primary: '#4C1D95', accent: '#F472B6', background: '#FAF5FF', font: 'rounded', cards: 'outline', align: 'center' },
  },
  {
    name: 'Minimal',
    use: 'Plain black and white',
    look: { ...BASE, primary: '#18181B', accent: '#3F3F46', background: '#FFFFFF', font: 'modern', corners: 'sharp', cards: 'flat', header: 'light', hero: 'plain' },
  },
  {
    name: 'Kente',
    use: 'Local crafts and fabrics',
    look: { ...BASE, primary: '#14532D', accent: '#FBBF24', background: '#FFFBEB', header_color: '#7F1D1D', footer_color: '#1C1917', price_color: '#9A3412', font: 'serif', corners: 'sharp', cards: 'outline', align: 'center' },
  },
  {
    name: 'Night market',
    use: 'Dark with white cards',
    look: { ...BASE, primary: '#F97316', accent: '#F97316', background: '#18181B', card_color: '#FFFFFF', header_color: '#09090B', footer_color: '#09090B', price_color: '#C2410C', font: 'modern', corners: 'soft', hero: 'split' },
  },
  {
    name: 'Cosmetics',
    use: 'Skin and hair care',
    look: { ...BASE, primary: '#9D174D', accent: '#F9A8D4', background: '#FFF1F2', card_color: '#FFFFFF', font: 'elegant', cards: 'shadow', header: 'light', image_shape: 'portrait', align: 'center' },
  },
  {
    name: 'Farm fresh',
    use: 'Vegetables, fruit and farm produce',
    look: { ...BASE, primary: '#3F6212', accent: '#84CC16', background: '#F7FEE7', card_color: '#FFFFFF', price_color: '#3F6212', font: 'rounded', layout: 'large', image_shape: 'wide' },
  },
  {
    name: 'Bookshop',
    use: 'Books and stationery',
    look: { ...BASE, primary: '#78350F', accent: '#B45309', background: '#FAF6EF', card_color: '#FFFDF8', font: 'serif', corners: 'sharp', cards: 'flat', image_shape: 'portrait' },
  },
  {
    name: 'Furniture',
    use: 'Furniture and interiors',
    look: { ...BASE, primary: '#44403C', accent: '#A16207', background: '#F5F5F4', card_color: '#FFFFFF', font: 'elegant', corners: 'soft', hero: 'split', layout: 'large', image_shape: 'wide' },
  },
  {
    name: 'Sports',
    use: 'Sportswear and equipment',
    look: { ...BASE, primary: '#1D4ED8', accent: '#EF4444', background: '#F8FAFC', header_color: '#0F172A', footer_color: '#0F172A', font: 'modern', corners: 'sharp', cards: 'shadow' },
  },
  {
    name: 'Wholesale list',
    use: 'Long price lists and bulk orders',
    look: { ...BASE, primary: '#1E3A8A', accent: '#F59E0B', background: '#F8FAFC', card_color: '#FFFFFF', corners: 'soft', cards: 'outline', hero: 'plain', layout: 'list' },
  },
];

/** Colours only: name, main, button, page background. */
export const COLOUR_THEMES: [string, string, string, string][] = [
  ['Forest', '#003D1F', '#4AB012', '#F5F7EC'],
  ['Emerald', '#065F46', '#10B981', '#ECFDF5'],
  ['Teal', '#115E59', '#14B8A6', '#F0FDFA'],
  ['Lime', '#365314', '#A3E635', '#F7FEE7'],
  ['Olive', '#3F6212', '#CA8A04', '#FEFCE8'],
  ['Sky', '#075985', '#38BDF8', '#F0F9FF'],
  ['Royal blue', '#1E3A8A', '#2563EB', '#EFF6FF'],
  ['Navy and orange', '#172554', '#FB923C', '#F8FAFC'],
  ['Indigo', '#312E81', '#6366F1', '#EEF2FF'],
  ['Purple', '#581C87', '#9333EA', '#FAF5FF'],
  ['Lavender', '#6D28D9', '#C4B5FD', '#F5F3FF'],
  ['Plum', '#701A75', '#D946EF', '#FDF4FF'],
  ['Pink', '#9D174D', '#EC4899', '#FDF2F8'],
  ['Rose', '#9F1239', '#FB7185', '#FFF1F2'],
  ['Red', '#991B1B', '#DC2626', '#FEF2F2'],
  ['Wine', '#4C0519', '#BE123C', '#FFF8F6'],
  ['Orange', '#9A3412', '#F97316', '#FFF7ED'],
  ['Amber', '#78350F', '#F59E0B', '#FFFBEB'],
  ['Sunshine', '#854D0E', '#FACC15', '#FEFCE8'],
  ['Chocolate', '#3E2723', '#B7791F', '#FBF7F2'],
  ['Coffee cream', '#5D4037', '#D7A86E', '#F6EFE6'],
  ['Sand', '#57534E', '#D97706', '#F5F5F4'],
  ['Slate', '#334155', '#0EA5E9', '#F8FAFC'],
  ['Charcoal red', '#27272A', '#EF4444', '#FAFAFA'],
  ['Mono', '#09090B', '#52525B', '#FFFFFF'],
  ['Midnight', '#111827', '#F59E0B', '#0B1120'],
  ['Dark green', '#14532D', '#4ADE80', '#06140D'],
  ['Dark purple', '#3B0764', '#C084FC', '#14091F'],
  ['Dark red', '#450A0A', '#F87171', '#1C0A0A'],
  ['Graphite', '#27272A', '#22D3EE', '#18181B'],
];
