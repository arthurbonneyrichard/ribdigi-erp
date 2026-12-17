import assert from 'node:assert/strict';
import test from 'node:test';
import { clampFloorHeight, clearFloorSpot, clampSpotScale, defaultFloorSpot, fitSpotScale, FLOOR_DEFAULT, FLOOR_MAX, FLOOR_MIN, FLOOR_PLACES_MAX, SCALE_DEFAULT, SCALE_MAX, SCALE_MIN } from './restaurantFloor';

test('floor height stays inside its limits', () => {
  assert.equal(clampFloorHeight(null), FLOOR_DEFAULT);
  assert.equal(clampFloorHeight('junk'), FLOOR_DEFAULT);
  assert.equal(clampFloorHeight(10), FLOOR_MIN);
  assert.equal(clampFloorHeight(99999), FLOOR_MAX);
  assert.equal(clampFloorHeight('800'), 800);
});

test('table size stays inside its limits', () => {
  assert.equal(clampSpotScale(null), SCALE_DEFAULT);
  assert.equal(clampSpotScale(1), SCALE_MIN);
  assert.equal(clampSpotScale(999), SCALE_MAX);
  assert.equal(clampSpotScale('70'), 70);
});

test('fit all shrinks tables until none covers another', () => {
  const roomy = [{ x: 0, y: 0, big: false }, { x: 50, y: 50, big: true }];
  assert.deepEqual(fitSpotScale(roomy, 1000, 640), { scale: 100, clear: true });
  const tight = [{ x: 0, y: 0, big: false }, { x: 7, y: 0, big: false }];
  assert.deepEqual(fitSpotScale(tight, 1000, 640), { scale: 80, clear: true });
  const same = [{ x: 10, y: 10, big: false }, { x: 10, y: 10, big: false }];
  assert.deepEqual(fitSpotScale(same, 1000, 640), { scale: SCALE_MIN, clear: false });
});

test('a hundred unplaced tables fit the smallest phone floor when made small', () => {
  const spots = Array.from({ length: 100 }, (_, index) => ({ ...defaultFloorSpot(index, 100), big: false }));
  assert.equal(fitSpotScale(spots, 700, 640).clear, true);
});

test('unplaced tables stay on the floor and apart, up to what the server saves', () => {
  for (let count = 1; count <= FLOOR_PLACES_MAX; count += 1) {
    const spots = Array.from({ length: count }, (_, index) => defaultFloorSpot(index, count));
    for (const spot of spots) assert.ok(spot.x >= 0 && spot.x <= 100 && spot.y >= 0 && spot.y <= 100, `${count}`);
    assert.equal(new Set(spots.map((spot) => `${spot.x}:${spot.y}`)).size, count);
  }
});

test('nine or fewer tables sit where they did before', () => {
  assert.deepEqual(defaultFloorSpot(0, 4), { x: 4, y: 8 });
  assert.deepEqual(defaultFloorSpot(8, 9), { x: 60, y: 72 });
});

test('a table dropped on another moves to a free spot, and a free drop stays put', () => {
  const floor = { w: 1000, h: 600, maxX: 90, maxY: 85 };
  const size = { w: 80, h: 80 };
  const others = [{ l: 500, t: 300, w: 80, h: 80 }];
  assert.deepEqual(clearFloorSpot({ x: 10, y: 10 }, size, floor, others), { x: 10, y: 10 });
  const moved = clearFloorSpot({ x: 50, y: 50 }, size, floor, others);
  const l = (moved.x * floor.w) / 100;
  const t = (moved.y * floor.h) / 100;
  assert.ok(l >= 580 || l + 80 <= 500 || t >= 380 || t + 80 <= 300, 'clear of the other table');
  assert.ok(moved.x >= 0 && moved.x <= floor.maxX && moved.y >= 0 && moved.y <= floor.maxY);
});
