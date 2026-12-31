import assert from 'node:assert/strict';
import { test } from 'node:test';
import { clearPainted, mayBePainted } from './blankPhoto.ts';

const at = (z, y, x = 0) => `https://example.com/tile/${z}/${y}/${x}`;
const BORDER = at(11, 700); // 49° north
const ALASKA = at(11, 600); // 60° north

/** A photo from rows of letters: w for white, a for almost white, and g for ground. */
const photo = (...rows) => new Uint8ClampedArray([...rows.join('')].flatMap((c) => [...Array(3).fill({ w: 255, a: 251, g: 90 }[c]), 255]));
const seeThrough = (pixels, width) =>
  pixels.reduce((rows, value, i) => (i % 4 === 3 ? rows + (value ? '#' : '.') + ((i + 1) % (width * 4) ? '' : ' ') : rows), '').trim();

test('clears what is painted beyond the border, and the specks along it', () => {
  const pixels = photo('wwaggggggg', 'wwagwggggg', 'wwaggggggg');
  assert.equal(clearPainted(pixels, 10, 3, BORDER), true);
  assert.equal(seeThrough(pixels, 10), '.......### .......### .......###');
});

test('keeps white that is surrounded by ground, such as snow on a peak', () => {
  const pixels = photo('gggg', 'gwwg', 'gggg');
  assert.equal(clearPainted(pixels, 4, 3, BORDER), false);
  assert.equal(seeThrough(pixels, 4), '#### #### ####');
});

test('keeps a glacier in Alaska, and clears what is painted next to it', () => {
  assert.equal(clearPainted(photo('wwaw', 'wwww'), 4, 2, ALASKA), false);
  const painted = photo('wwgggggg', 'wwgggggg');
  assert.equal(clearPainted(painted, 8, 2, ALASKA), true);
  assert.equal(seeThrough(painted, 8), '......## ......##');
});

test('only looks at the zooms that are painted', () => {
  assert.deepEqual([8, 9, 12, 13].map((z) => mayBePainted(at(z, 5))), [false, true, true, false]);
});
