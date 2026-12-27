import assert from 'node:assert/strict';
import { test } from 'node:test';
import { spotOf } from './photoSpot.ts';

test('reads which side of the equator and Greenwich a photo was taken on', () => {
  assert.deepEqual(spotOf({ GPSLatitude: 33.5, GPSLatitudeRef: 'N', GPSLongitude: 117.8, GPSLongitudeRef: 'W' }), [-117.8, 33.5]);
  assert.deepEqual(spotOf({ GPSLatitude: -33.5, GPSLongitude: 151.2 }), [151.2, -33.5]);
});

test('gives nothing for a photo without a location', () => {
  assert.equal(spotOf({ GPSLatitude: 33.5 }), undefined);
  assert.equal(spotOf(null), undefined);
});
