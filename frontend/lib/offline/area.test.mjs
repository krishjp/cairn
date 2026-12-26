import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MARGIN_KM, partsOf, sizeOf } from './area.ts';

const inside = (parts, [lon, lat]) => parts.some(([w, s, e, n]) => lon >= w && lon <= e && lat >= s && lat <= n);

test('a short trail is one part with room around it', () => {
  const line = [[-112.95, 37.26], [-112.948, 37.276]];
  const parts = partsOf(line);
  assert.equal(parts.length, 1);
  assert.ok(inside(parts, [-112.95, 37.26 - (MARGIN_KM - 0.1) / 111]));
});

test('a long trail is split into parts that are each within the limits', () => {
  const line = [[-119.57, 37.73], [-118.9, 37.2], [-118.29, 36.58]];
  const parts = partsOf(line);
  assert.ok(parts.length > 1);
  for (const part of parts) {
    const { tiles, mb } = sizeOf(part);
    assert.ok(tiles <= 3000 && mb <= 35, `${tiles} tiles, ${mb} MB`);
  }
  for (let i = 0; i <= 100; i++) {
    assert.ok(inside(parts, [-119.57 + (0.67 * i) / 100, 37.73 - (0.53 * i) / 100]), `gap at ${i}`);
  }
});

test('no line, no parts', () => {
  assert.deepEqual(partsOf([]), []);
});
