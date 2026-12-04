/**
 * Saved table filters: named sets of filter values kept on this device, per company and per table.
 * They hold only filter choices (search text, status, category), never records or tokens.
 */

export type FilterValues = Record<string, string>;
export type SavedFilter = { name: string; values: FilterValues };

export const MAX_SAVED_FILTERS = 12;
const NAME_MAX = 40;

export function storageKey(tenant: string, scope: string): string {
  return `ribdigi.savedFilters:${tenant || 'none'}:${scope}`;
}

function clean(values: FilterValues): FilterValues {
  const out: FilterValues = {};
  for (const [k, v] of Object.entries(values || {})) {
    if (typeof v === 'string' && v.trim() !== '') out[k] = v.trim().slice(0, 200);
  }
  return out;
}

export function parseSaved(raw: string | null): SavedFilter[] {
  if (!raw) return [];
  try {
    const data = JSON.parse(raw);
    if (!Array.isArray(data)) return [];
    return data
      .filter((x) => x && typeof x.name === 'string' && x.name.trim() && x.values && typeof x.values === 'object')
      .map((x) => ({ name: String(x.name).trim().slice(0, NAME_MAX), values: clean(x.values) }))
      .slice(0, MAX_SAVED_FILTERS);
  } catch {
    return [];
  }
}

/** Validates the name and returns the new list (same name replaces the old one). Throws a plain message. */
export function withSaved(list: SavedFilter[], name: string, values: FilterValues): SavedFilter[] {
  const label = name.trim();
  if (!label) throw new Error('Give the filter a name');
  if (label.length > NAME_MAX) throw new Error(`Keep the name under ${NAME_MAX + 1} characters`);
  if (!/[0-9A-Za-zÀ-ɏͰ-￿]/.test(label)) throw new Error('The name needs a letter or number');
  const cleaned = clean(values);
  if (Object.keys(cleaned).length === 0) throw new Error('Nothing is filtered yet, so there is nothing to save');
  const rest = list.filter((f) => f.name.toLowerCase() !== label.toLowerCase());
  if (rest.length >= MAX_SAVED_FILTERS) throw new Error(`You can keep up to ${MAX_SAVED_FILTERS} saved filters; delete one first`);
  return [...rest, { name: label, values: cleaned }].sort((a, b) => a.name.localeCompare(b.name));
}

export function without(list: SavedFilter[], name: string): SavedFilter[] {
  return list.filter((f) => f.name !== name);
}
