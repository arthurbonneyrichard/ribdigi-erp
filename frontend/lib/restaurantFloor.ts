'use client';

// How big the floor and its tables are drawn. Screen settings, so they are kept on this device, per company.
import { useEffect, useState } from 'react';

export const FLOOR_MIN = 360;
export const FLOOR_MAX = 1200;
export const FLOOR_STEP = 40;
export const FLOOR_DEFAULT = 640;

export const SCALE_MIN = 50;
export const SCALE_MAX = 140;
export const SCALE_STEP = 10;
export const SCALE_DEFAULT = 100;
// Table sizes at 100%, matching restaurant-desk.css.
export const SPOT = { w: 86, h: 86 };
export const BIG_SPOT = { w: 110, h: 76 };
// The server saves up to this many places at once (restaurant_api.FloorPlacesBody).
export const FLOOR_PLACES_MAX = 200;

export function clampSpotScale(value: unknown) {
  const scale = Number(value);
  if (!Number.isFinite(scale) || scale <= 0) return SCALE_DEFAULT;
  return Math.max(SCALE_MIN, Math.min(SCALE_MAX, Math.round(scale / SCALE_STEP) * SCALE_STEP));
}

// The largest table size, up to normal, at which no two tables cover each other on a floor this big.
export function fitSpotScale(tables: Array<{ x: number; y: number; big: boolean }>, width: number, height: number) {
  for (let scale = SCALE_DEFAULT; scale >= SCALE_MIN; scale -= SCALE_STEP) {
    const boxes = tables.map((table) => {
      const base = table.big ? BIG_SPOT : SPOT;
      const w = (base.w * scale) / 100;
      const h = (base.h * scale) / 100;
      return { left: Math.min((table.x / 100) * width, width - w), top: Math.min((table.y / 100) * height, height - h), w, h };
    });
    const covered = boxes.some((a, i) =>
      boxes.slice(i + 1).some((b) => a.left < b.left + b.w && b.left < a.left + a.w && a.top < b.top + b.h && b.top < a.top + a.h),
    );
    if (!covered) return { scale, clear: true };
  }
  return { scale: SCALE_MIN, clear: false };
}

export function clampFloorHeight(value: unknown) {
  const height = Number(value);
  if (!Number.isFinite(height) || height <= 0) return FLOOR_DEFAULT;
  return Math.max(FLOOR_MIN, Math.min(FLOOR_MAX, Math.round(height / FLOOR_STEP) * FLOOR_STEP));
}

function storageKey(what: 'height' | 'table-size') {
  return `ribdigi:restaurant-floor-${what}:${localStorage.getItem('tenant') || ''}`;
}

function remember(what: 'height' | 'table-size', value: number) {
  try {
    localStorage.setItem(storageKey(what), String(value));
  } catch {
    // Not remembered, but the screen still changes.
  }
}

export function useFloorView() {
  const [height, setHeight] = useState(FLOOR_DEFAULT);
  const [scale, setScale] = useState(SCALE_DEFAULT);
  const [full, setFull] = useState(false);

  useEffect(() => {
    try {
      setHeight(clampFloorHeight(localStorage.getItem(storageKey('height'))));
      setScale(clampSpotScale(localStorage.getItem(storageKey('table-size'))));
    } catch {
      // Private browsing can refuse storage; the default size still works.
    }
  }, []);

  useEffect(() => {
    if (!full) return;
    const before = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setFull(false);
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = before;
      window.removeEventListener('keydown', onKey);
    };
  }, [full]);

  function resize(value: number) {
    const next = clampFloorHeight(value);
    setHeight(next);
    remember('height', next);
  }

  function rescale(value: number) {
    const next = clampSpotScale(value);
    setScale(next);
    remember('table-size', next);
  }

  return { height, resize, scale, rescale, full, setFull };
}

// Where a table that has never been dragged sits. Up to nine keep the roomy three across; more
// go six, eight or ten across so every one of them stays on the floor (and can be saved).
export function defaultFloorSpot(index: number, count: number) {
  const cols = count <= 9 ? 3 : count <= 42 ? 6 : count <= 80 ? 8 : 10;
  const rows = Math.max(1, Math.ceil(count / cols));
  const col = index % cols;
  const row = Math.floor(index / cols);
  const x = cols === 3 ? 4 + col * 28 : 3 + Math.floor((col * 82) / (cols - 1));
  const y = rows <= 3 ? (cols === 3 ? 8 : 4) + row * 32 : 4 + Math.floor((row * 84) / (rows - 1));
  return { x, y: Math.min(88, y) };
}
