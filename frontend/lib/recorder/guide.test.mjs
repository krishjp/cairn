import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import test from 'node:test';

// The app's imports leave the extension off
registerHooks({
  resolve: (specifier, context, next) =>
    specifier.startsWith('.') && !/\.[a-z]+$/.test(specifier) ? next(`${specifier}.ts`, context) : next(specifier, context),
});
const { follow, isOffSince, START, startsAtEnd, walkOf } = await import('./guide.ts');

const M = 1 / 110_574;
/** A kilometre due north, with a point every 100 m. */
const line = Array.from({ length: 11 }, (_, i) => [-119, 37 + i * 100 * M, i * 100]);
const there = { length_m: 1000, is_one_way: true, loop_m: null, parent: null };
const at = (metres, t = 0, east = 0) => ({ lat: 37 + metres * M, lon: -119 + east / 88_900, acc: 5, t });
const walked = (walk, spots) => spots.reduce((progress, spot) => follow(walk, progress, spot), START);

test('a trail that is walked there and back counts both ways', () => {
  const walk = walkOf(line, there);
  assert.equal(walk.meters, 2000);
  assert.equal(walk.isRoundTrip, true);
});

test('progress goes on past the turnaround instead of running backwards', () => {
  const walk = walkOf(line, there);
  const out = [0, 200, 400, 600, 800, 950, 1000].map((m) => at(m));
  assert.ok(Math.abs(walked(walk, out).along - 1000) < 5);
  const home = [...out, at(900), at(700), at(500)];
  assert.ok(Math.abs(walked(walk, home).along - 1500) < 5);
});

test('setting out is at the start of the walk, not its end at the same spot', () => {
  assert.ok(walked(walkOf(line, there), [at(5)]).along < 20);
});

test('turning back early moves progress back', () => {
  const along = walked(walkOf(line, there), [at(0), at(200), at(400), at(350)]).along;
  assert.ok(Math.abs(along - 350) < 5, String(along));
});

test('straying is said only once it has lasted, and keeps the place reached', () => {
  const walk = walkOf(line, there);
  let progress = walked(walk, [at(0), at(300)]);
  progress = follow(walk, progress, at(320, 1000, 120));
  assert.equal(progress.isOff, false);
  // Standing still, with no further fixes, it is still said in time
  assert.equal(isOffSince(progress.strayedAt, 1000 + 45_000), true);
  progress = follow(walk, progress, at(340, 61_000, 130));
  assert.equal(progress.isOff, true);
  assert.ok(Math.abs(progress.along - 300) < 5);
  assert.equal(follow(walk, progress, at(360, 70_000)).isOff, false);
});

test('starting at the far end walks the trail the other way', () => {
  assert.equal(startsAtEnd(line, at(990)), true);
  assert.equal(startsAtEnd(line, at(20)), false);
  assert.ok(walked(walkOf(line, there, true), [at(990)]).along < 20);
});

test('only the path to a loop is walked twice', () => {
  assert.equal(walkOf(line, { ...there, loop_m: 400 }).meters, 1600);
});

test('a loop along the way is walked once, and what is past it twice', () => {
  // 200 m to a loop of 300 m, and 500 m on from it
  const walk = walkOf(line, { ...there, loop_m: 300, loop_start_m: 200 });
  assert.equal(walk.meters, 1700);
  const home = walk.points.slice(line.length).map(([, lat, along]) => [Math.round((lat - 37) / M), along]);
  assert.deepEqual(home[0], [1000, 1000]);
  assert.deepEqual(home.at(-4), [500, 1500]);
  assert.deepEqual(home.at(-3), [200, 1500]);
  assert.deepEqual(home.at(-1), [0, 1700]);
  // The other way, the part past it comes first
  const turned = walkOf(line, { ...there, loop_m: 300, loop_start_m: 200 }, true).points.slice(line.length);
  assert.deepEqual(turned.map(([, , along]) => along), [1000, 1100, 1200, 1200, 1300, 1400, 1500, 1600, 1700]);
});

test('the way back goes through the ends of a loop that the line has no point at', () => {
  // The first and last of these points are 250 m from where the loop starts and stops
  const sparse = line.filter(([, , along]) => along % 500 === 0);
  const walk = walkOf(sparse, { ...there, loop_m: 500, loop_start_m: 250 });
  const home = walk.points.slice(sparse.length).map(([, lat, along]) => [Math.round((lat - 37) / M), Math.round(along)]);
  assert.deepEqual(home, [[1000, 1000], [750, 1250], [250, 1250], [0, 1500]]);
});
