import assert from 'node:assert/strict';
import { test } from 'node:test';
import { areaAround, boundsAround, closestResults, boundsOf, coordinateAt, findTapped, placesIn, trailFeatures } from './trailMap.ts';

// East along the equator, where a degree is about 111 km: 0 to 3 km
const DEGREE = 111_320;
const at = (east, north = 0) => [east / DEGREE, north / DEGREE];
const line = [[...at(0), 0], [...at(1000), 1000], [...at(3000), 3000]];
const places = [
  { id: 1, name: 'Trailhead', kind: 'trailhead', distance_m: 0 },
  { id: 2, name: 'Lake', kind: 'junction', distance_m: 2000 },
  { id: 3, name: 'Lake Junction', kind: 'junction', distance_m: 2000 },
];
const ZOOM = 14; // About 4.8 m a pixel
const close = (a, b, within = 1) => assert.ok(Math.abs(a - b) <= within, `${a} is not ${b}`);

test('a tap near a place picks it by name', () => {
  assert.deepEqual(findTapped(line, places, at(1950, 40), ZOOM, null), { meters: 2000, name: 'Lake' });
});

test('a tap elsewhere snaps to the line', () => {
  const tapped = findTapped(line, places, at(1500, 100), ZOOM, null);
  close(tapped.meters, 1500);
  assert.equal(tapped.name, undefined);
  close(findTapped(line, places, at(3050, 20), ZOOM, null).meters, 3000);
});

test('a tap far from the trail picks nothing, however far is on screen', () => {
  assert.equal(findTapped(line, places, at(1500, 400), ZOOM, null), null);
  assert.ok(findTapped(line, [], at(1500, 400), ZOOM - 2, null));
});

test('a tap that could mean several places is unclear until zoomed in', () => {
  const crowded = [...places, { id: 4, name: 'Ford', kind: 'junction', distance_m: 2120 }];
  assert.equal(findTapped(line, crowded, at(2010), ZOOM - 1, null).isUnclear, true);
  assert.equal(findTapped(line, crowded, at(2010), ZOOM + 1, null).name, 'Lake');
  // Far out, a finger covers miles of trail
  assert.equal(findTapped(line, [], at(1500), ZOOM - 3, null).isUnclear, true);
});

test('the list has only the places on screen', () => {
  const names = (view) => placesIn(view, line, places).map((p) => p.name);
  assert.deepEqual(names([...at(-100, -100), ...at(3000, 100)]), ['Trailhead', 'Lake', 'Lake Junction']);
  assert.deepEqual(names([...at(500, -100), ...at(3000, 100)]), ['Lake', 'Lake Junction']);
  assert.deepEqual(names([...at(500, 50), ...at(3000, 100)]), []);
});

test('distance on screen is right away from the equator', () => {
  const north = [[0, 60, 0], [0.1, 60, 5566]];
  const metresNorth = (m) => [0.05, 60 + m / DEGREE];
  // At 60 degrees a pixel is half as many metres: 36 px is about 86 m
  assert.ok(findTapped(north, [], metresNorth(80), ZOOM, null));
  assert.equal(findTapped(north, [], metresNorth(95), ZOOM, null), null);
});

test('where the trail passes twice, the shorter hike wins', () => {
  const thereAndBack = [[...at(0), 0], [...at(1000), 1000], [...at(0), 2000]];
  close(findTapped(thereAndBack, [], at(500), ZOOM, 0).meters, 500);
  close(findTapped(thereAndBack, [], at(500), ZOOM, 1900).meters, 1500);
});

test('a loop can end where it started', () => {
  const loop = [[...at(0), 0], [...at(1000), 1000], [...at(1000, 1000), 2000], [...at(0, 1000), 3000], [...at(0), 4000]];
  close(findTapped(loop, [], at(0), ZOOM, 0).meters, 4000);
  close(findTapped(loop, [], at(0), ZOOM, 1000).meters, 0);
});

test('positions along the line', () => {
  close(coordinateAt(line, 2000)[0] * DEGREE, 2000);
  assert.deepEqual(coordinateAt(line, -5), at(0));
  // The trail's length is rounded in the line, so it can be a little past the end
  assert.deepEqual(coordinateAt(line, 3000.04), at(3000));
});

test('the map starts on the chosen stretch, else on the whole trail', () => {
  assert.deepEqual(boundsOf(line, null, null), [...at(0), ...at(3000)]);
  assert.deepEqual(boundsOf(line, 1000, 0), [...at(0), ...at(1000)]);
  assert.deepEqual(boundsOf(line, 1000, null), [...at(0), ...at(3000)]);
});

test('only what is chosen is drawn', () => {
  const roles = (start, end) => trailFeatures({ line, places: [], start, end }).features.map((f) => f.properties.role);
  assert.deepEqual(roles(null, null), ['trail']);
  assert.deepEqual(roles(500, null), ['trail', 'start']);
  assert.deepEqual(roles(2500, 500), ['trail', 'part', 'start', 'end']);
  const part = trailFeatures({ line, places: [], start: 2500, end: 500 }).features[1].geometry.coordinates;
  assert.deepEqual(part.map(([lon]) => Math.round(lon * DEGREE)), [500, 1000, 2500]);
});

test('a paused recording is drawn with a gap where it jumped', () => {
  const paused = [[...at(0), 0], [...at(1000), 1000], [...at(5000), 1000], [...at(6000), 2000]];
  const [trail, part] = trailFeatures({ line: paused, places: [], start: 500, end: 1500 }).features;
  assert.deepEqual(trail.geometry, { type: 'MultiLineString', coordinates: [[at(0), at(1000)], [at(5000), at(6000)]] });
  assert.deepEqual(part.geometry.coordinates.map((piece) => piece.length), [2, 2]);
});

test('routes shown together colour only each way there, and all fit on screen', () => {
  const detour = [[...at(0, 500), 0], [...at(1000), 1000], [...at(3000), 3000]];
  const routes = [{ line, own: 1000, color: 'a' }, { line: detour, own: 1000, color: 'b' }];
  const { features } = trailFeatures({ line, places: [], start: 0, end: 3000, routes });
  const ways = features.filter((f) => f.properties.role === 'route');
  assert.deepEqual(ways.map((f) => f.properties.color), ['a', 'b']);
  assert.equal(features.filter((f) => f.properties.role === 'part').length, 0);
  close(boundsOf(line, 0, 3000, routes)[3] * DEGREE, 500);
});

test("a recording's corners are rounded off, and its ends stay put", () => {
  const line = [[0, 0, 0], [0.001, 0, 111], [0.001, 0.001, 222]];
  const drawnLine = (smooth) => trailFeatures({ line, places: [], start: null, end: null, smooth }).features[0].geometry.coordinates;
  const smoothed = drawnLine(true);
  assert.deepEqual([smoothed[0], smoothed.at(-1)], [[0, 0], [0.001, 0.001]]);
  assert.ok(!smoothed.some(([lon, lat]) => lon === 0.001 && lat === 0));
  assert.equal(drawnLine(undefined).length, 3);
});

test('a box holds every place in it', () => {
  assert.deepEqual(boundsAround([[-113, 37], [-118.5, 34], [-112, 36]]), [-118.5, 34, -112, 37]);
  assert.deepEqual(boundsAround([[-113, 37]]), [-113, 37, -113, 37]);
});

test('the area around someone does not tell where they are', () => {
  const area = areaAround([-122.4194, 37.7749]);
  assert.deepEqual(areaAround([-122.4391, 37.7601]), area);
  const [west, south, east, north] = area;
  assert.ok(west < -122.4194 && east > -122.4194 && south < 37.7749 && north > 37.7749);
  assert.ok(Math.abs((west + east) / 2 + 122.4) < 1e-9 && Math.abs((south + north) / 2 - 37.8) < 1e-9);
});

test('the map moves to the results with the words typed', () => {
  const half = { name: 'Half Dome Trail', area: 'Yosemite National Park' };
  const loose = { name: 'De Haldimand à home pool', region: 'Quebec' };
  assert.deepEqual(closestResults([half, loose], 'half dome'), [half]);
  assert.deepEqual(closestResults([half, loose], 'Yosemite '), [half]);
  assert.deepEqual(closestResults([half, loose], 'québec'), [loose]);
  assert.deepEqual(closestResults([half, loose], 'halfdmoe'), [half, loose]);
});
