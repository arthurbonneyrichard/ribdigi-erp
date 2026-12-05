'use client';

// How big the table floor is drawn. A screen setting, so it is kept on this device, per company.
import { useEffect, useState } from 'react';

export const FLOOR_MIN = 360;
export const FLOOR_MAX = 1200;
export const FLOOR_STEP = 40;
export const FLOOR_DEFAULT = 640;

export function clampFloorHeight(value: unknown) {
  const height = Number(value);
  if (!Number.isFinite(height) || height <= 0) return FLOOR_DEFAULT;
  return Math.max(FLOOR_MIN, Math.min(FLOOR_MAX, Math.round(height / FLOOR_STEP) * FLOOR_STEP));
}

function storageKey() {
  return `ribdigi:restaurant-floor-height:${localStorage.getItem('tenant') || ''}`;
}

export function useFloorView() {
  const [height, setHeight] = useState(FLOOR_DEFAULT);
  const [full, setFull] = useState(false);

  useEffect(() => {
    try {
      setHeight(clampFloorHeight(localStorage.getItem(storageKey())));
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
    try {
      localStorage.setItem(storageKey(), String(next));
    } catch {
      // Not remembered, but the floor still changes size.
    }
  }

  return { height, resize, full, setFull };
}

// Where a table that has never been dragged sits. Up to nine keep the roomy three across;
// more than that go six across so every one of them stays on the floor (and can be saved).
export function defaultFloorSpot(index: number, count: number) {
  const cols = count > 9 ? 6 : 3;
  const rows = Math.max(1, Math.ceil(count / cols));
  const across = cols === 3 ? 28 : 16;
  const down = rows > 3 ? Math.floor(84 / (rows - 1)) : 32;
  return {
    x: (cols === 3 ? 4 : 3) + (index % cols) * across,
    y: Math.min(88, (cols === 3 ? 8 : 4) + Math.floor(index / cols) * down),
  };
}
