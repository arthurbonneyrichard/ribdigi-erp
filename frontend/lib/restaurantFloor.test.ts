import assert from 'node:assert/strict';
import test from 'node:test';
import { clampFloorHeight, defaultFloorSpot, FLOOR_DEFAULT, FLOOR_MAX, FLOOR_MIN } from './restaurantFloor';

test('floor height stays inside its limits', () => {
  assert.equal(clampFloorHeight(null), FLOOR_DEFAULT);
  assert.equal(clampFloorHeight('junk'), FLOOR_DEFAULT);
  assert.equal(clampFloorHeight(10), FLOOR_MIN);
  assert.equal(clampFloorHeight(99999), FLOOR_MAX);
  assert.equal(clampFloorHeight('800'), 800);
});

test('unplaced tables stay on the floor and apart, up to the 40 the server keeps', () => {
  for (let count = 1; count <= 40; count += 1) {
    const spots = Array.from({ length: count }, (_, index) => defaultFloorSpot(index, count));
    for (const spot of spots) assert.ok(spot.x >= 0 && spot.x <= 100 && spot.y >= 0 && spot.y <= 100, `${count}`);
    assert.equal(new Set(spots.map((spot) => `${spot.x}:${spot.y}`)).size, count);
  }
});

test('nine or fewer tables sit where they did before', () => {
  assert.deepEqual(defaultFloorSpot(0, 4), { x: 4, y: 8 });
  assert.deepEqual(defaultFloorSpot(8, 9), { x: 60, y: 72 });
});
