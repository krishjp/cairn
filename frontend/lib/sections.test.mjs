import assert from 'node:assert/strict';
import { test } from 'node:test';
import { byPopularity, byRating, elevationWalk, hasParts, hikedLength, onTrail, pageFacts, parseMile, pickedName, pointAt, searchPoints, toMileText, toRange, trailClimb, trailDistance, withArticle } from './sections.ts';

const MILE = 1609.34;

test('only long trails and trails with sections ask which part', () => {
  assert.equal(hasParts({ id: 1, name: 'Short', length_m: 9000, section_count: 0 }), false);
  assert.equal(hasParts({ id: 1, name: 'Short with a section', length_m: 9000, section_count: 1 }), true);
  assert.equal(hasParts({ id: 1, name: 'Long', length_m: 15_001, section_count: 0 }), true);
  assert.equal(hasParts({ id: 1, name: 'Long section', length_m: 40_000, parent: { id: 2, name: 'JMT' } }), false);
  assert.equal(hasParts({ id: 1, name: 'Length unknown' }), false);
});

test('hiking a trail backwards gives the same range', () => {
  assert.deepEqual(toRange(900, 100), { start_m: 100, end_m: 900 });
  assert.deepEqual(toRange(100, 900), { start_m: 100, end_m: 900 });
});

test('mile markers', () => {
  const length = 9.76 * MILE;
  assert.equal(parseMile('0', length), 0);
  assert.equal(parseMile(' 2.5 ', length), 2.5 * MILE);
  assert.equal(parseMile('2,5', length), 2.5 * MILE);
  assert.equal(parseMile('.5', length), 0.5 * MILE);
  // The length is shown as 9.8, so 9.8 has to mean the end
  assert.equal(parseMile(toMileText(length), length), length);
  for (const bad of ['', ' ', '-1', 'abc', '1e3', '.', '9.9', '1.2.3']) assert.equal(parseMile(bad, length), null, bad);
});

const points = [
  { id: 1, name: 'Happy Isles', kind: 'trailhead', distance_m: 0 },
  { id: 2, name: 'Vernal Fall Footbridge', kind: 'bridge', distance_m: 1300 },
  { id: 3, name: 'Nevada Fall', kind: 'waterfall', distance_m: 5500 },
];

test('points by position and by name', () => {
  assert.equal(pointAt(points, 1400).id, 2);
  assert.equal(pointAt(points, 3000), null);
  assert.equal(pointAt([], 0), null);
  assert.deepEqual(searchPoints(points, 'fall').map((p) => p.id), [2, 3]);
  assert.deepEqual(searchPoints(points, ' FALL nev ').map((p) => p.id), [3]);
  assert.equal(searchPoints(points, '').length, 3);
});

test('section order', () => {
  const section = (id, rating, rating_count) => ({ id, rating, rating_count, start_m: id });
  const sections = [section(1, null, 0), section(2, 6, 9), section(3, 8, 2)];
  assert.deepEqual([...sections].sort(byRating).map((s) => s.id), [3, 2, 1]);
  assert.deepEqual([...sections].sort(byPopularity).map((s) => s.id), [2, 3, 1]);
});

test('trail names in a sentence', () => {
  assert.equal(withArticle('John Muir Trail'), 'the John Muir Trail');
  assert.equal(withArticle('The Mist Trail'), 'The Mist Trail');
  assert.equal(withArticle('Half Dome'), 'Half Dome');
});

test('a suggestion names its trail only once', () => {
  const trail = { id: 1, name: 'John Muir Trail', length_m: 333_324 };
  assert.equal(onTrail({ name: 'Donohue Pass to Island Pass', trail }), ' on the John Muir Trail');
  assert.equal(onTrail({ name: 'John Muir Trail, mile 43.0 to 46.5', trail }), '');
});

test('a new section is named after the places picked', () => {
  assert.equal(pickedName({ start_name: 'Donohue Pass', end_name: 'Island Pass' }), 'Donohue Pass to Island Pass');
  assert.equal(pickedName({ start_name: 'Donohue Pass' }), undefined);
  assert.equal(pickedName({ start_name: 'Garnet Lake junction', end_name: 'Garnet Lake junction' }), undefined);
  assert.equal(pickedName({ start_name: 'a'.repeat(60), end_name: 'b'.repeat(60) }), undefined);
});

test('says how much of a trail was hiked', () => {
  const trail = { id: 1, name: 'Bommer Ridge', length_m: 6116 };
  assert.equal(hikedLength({ is_whole: false, start_m: 161, end_m: 3058, trail }), '1.8 of 3.8 mi');
  assert.equal(hikedLength({ is_whole: true, start_m: 0, end_m: 6116, trail }), 'all 3.8 mi');
  // Said as one way unless the trail is a loop
  const oneWay = { ...trail, is_one_way: true };
  assert.equal(hikedLength({ is_whole: false, start_m: 161, end_m: 3058, trail: oneWay }), '1.8 of 3.8 mi one way');
  assert.equal(hikedLength({ is_whole: true, start_m: 0, end_m: 6116, trail: oneWay }), 'all 3.8 mi one way');
});

test('one-way trails count the way back, unless people hike through', () => {
  assert.equal(trailDistance({ length_m: 2.07 * MILE, is_one_way: true }), '4.1 mi round trip');
  assert.equal(trailDistance({ length_m: 12.5 * MILE, is_one_way: true }), '12.5 mi one way');
  assert.equal(trailDistance({ length_m: 3 * MILE, is_one_way: true, parent: { id: 1, name: 'JMT' } }), '3.0 mi one way');
  assert.equal(trailDistance({ length_m: 3 * MILE, is_one_way: false }), '3.0 mi');
  assert.equal(trailDistance({ length_m: null, is_one_way: true }), null);
});

test('the loop at the end of a path is walked once', () => {
  // Burroughs Mountain Loop: 2.2 miles to a loop of 5.0
  const lollipop = { length_m: 7.27 * MILE, is_one_way: true, loop_m: 5.05 * MILE };
  assert.equal(trailDistance(lollipop), '9.5 mi round trip');
  assert.equal(trailClimb({ ...lollipop, elevation: { up_m: 600, down_m: 400, round_trip_up_m: 700 } }), '2,300 ft elevation gain');
  // It leads back however long it is, but nobody walks 15 miles back for a loop at the end
  assert.equal(trailDistance({ length_m: 15 * MILE, is_one_way: true, loop_m: 12 * MILE }), '18.0 mi round trip');
  assert.equal(trailDistance({ length_m: 15 * MILE, is_one_way: true, loop_m: 0.2 * MILE }), '15.0 mi one way');
});

test('a loop with a part missing is not walked there and back', () => {
  const trail = { length_m: 3.2 * MILE, is_one_way: true, is_open_loop: true, elevation: { up_m: 300, down_m: 100 } };
  assert.equal(trailDistance(trail), 'at least 3.2 mi');
  assert.deepEqual(pageFacts(trail), ['at least 3.2 mi', '980 ft elevation gain']);
  assert.equal(trailDistance({ ...trail, parent: { id: 1, name: 'Big Loop' } }), '3.2 mi one way');
});

test('the climb is for the same hike as the distance', () => {
  const elevation = { up_m: 600, down_m: 40 };
  const trail = { length_m: 3 * MILE, is_one_way: true, elevation };
  assert.equal(trailClimb(trail), '2,100 ft elevation gain'); // There and back
  const section = { ...trail, parent: { id: 1, name: 'JMT' } };
  assert.equal(trailClimb(section), '1,970 ft elevation gain, 130 ft the other way');
  assert.equal(trailClimb({ ...trail, length_m: 12 * MILE }), '1,970 ft elevation gain, 130 ft the other way');
  assert.equal(trailClimb({ ...section, elevation: { up_m: 600, down_m: 500 } }), '1,970 ft elevation gain');
  assert.equal(trailClimb({ ...section, elevation: { up_m: 0, down_m: 760 } }), 'under 10 ft elevation gain, 2,490 ft the other way');
  assert.equal(trailClimb({ ...trail, is_one_way: false, elevation: { up_m: 520, down_m: 515 } }), '1,710 ft elevation gain');
});

test('a page says both ways to hike a short one-way trail', () => {
  const trail = { length_m: 2.07 * MILE, is_one_way: true, elevation: { up_m: 600, down_m: 40 } };
  assert.deepEqual(pageFacts(trail), ['4.1 mi round trip, 2,100 ft elevation gain', '2.1 mi one way']);
  assert.deepEqual(pageFacts({ ...trail, elevation: null }), ['4.1 mi round trip', '2.1 mi one way']);
  // A loop at the end leads back, so nobody hikes it through
  assert.deepEqual(pageFacts({ ...trail, loop_m: MILE, elevation: null }), ['3.1 mi round trip']);
  assert.deepEqual(pageFacts({ ...trail, length_m: 12 * MILE }), ['12.0 mi one way', '1,970 ft elevation gain, 130 ft the other way']);
  assert.deepEqual(pageFacts({ ...trail, is_one_way: false }), ['2.1 mi', '1,970 ft elevation gain']);
  assert.deepEqual(pageFacts({ length_m: null, is_one_way: true }), []);
});

test('the climb is rounded to the nearest 10 ft', () => {
  const climb = (up_m) => trailClimb({ length_m: MILE, is_one_way: false, elevation: { up_m, down_m: up_m } });
  assert.equal(climb(1), 'under 10 ft elevation gain');
  assert.equal(climb(3), '10 ft elevation gain');
  assert.equal(climb(47), '150 ft elevation gain');
  assert.equal(climb(14_300), '46,920 ft elevation gain');
});

test('no climb without heights or a length', () => {
  assert.equal(trailClimb({ length_m: MILE, elevation: null }), null);
  assert.equal(trailClimb({ length_m: MILE }), null);
  assert.equal(trailClimb({ length_m: null, elevation: { up_m: 9, down_m: 9 } }), null);
});

test('the elevation chart covers the whole hike, there and back', () => {
  const trail = { length_m: 3300, is_one_way: true };
  const walk = elevationWalk(trail, { up_m: 640, down_m: 0, low_m: 100, high_m: 740 }, [100, 120, 740]);
  assert.deepEqual(walk.heights, [100, 120, 740, 740, 120, 100]);
  assert.equal(walk.meters, 6600);
  assert.equal(walk.gain, walk.loss);
  assert.deepEqual(walk.steepness, [0, 2, 0, 2, 0]);
});

test('the elevation chart says how much was climbed by each point', () => {
  const trail = { length_m: 3300, is_one_way: true };
  const { soFar } = elevationWalk(trail, { up_m: 700, down_m: 0, low_m: 100, high_m: 740 }, [100, 120, 740]);
  assert.deepEqual(soFar[0], { up: 0, down: 0 });
  assert.deepEqual(soFar[2], { up: 700, down: 0 });
  assert.deepEqual(soFar.at(-1), { up: 700, down: 700 });
});
