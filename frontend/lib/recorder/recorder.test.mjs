import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { Batcher, FLUSH_MS, FLUSH_POINTS } from './batcher.ts';
import { exportFiles, toGpx, trackMeters } from './export.ts';
import { PRESET_IDS, taskOptions } from './presets.ts';
import { Store } from './store.ts';
import { openNodeDb } from './testDb.mjs';

const T0 = Date.UTC(2026, 0, 1, 12);
const point = (i, extra = {}) => ({ t: T0 + i * 1000, lat: 37 + i * 1e-4, lon: -119, ele: 1200, acc: 5, ...extra });
const sample = (t, event = 'sample') => ({ t, level: 0.85, state: 1, lowPower: false, appState: 'background', event });

test('batcher writes on count or age, and keeps points when a write fails', () => {
  const writes = [];
  let broken = false;
  const batcher = new Batcher((points, wakeups) => {
    if (broken) throw new Error('disk full');
    writes.push([points.length, wakeups]);
  }, 0);

  for (let i = 0; i < FLUSH_POINTS - 1; i++) batcher.add([point(i)], 1);
  assert.deepEqual(writes, []);
  batcher.add([point(99)], 1);
  assert.deepEqual(writes, [[FLUSH_POINTS, FLUSH_POINTS]]);

  batcher.add([point(100)], FLUSH_MS + 1);
  assert.deepEqual(writes[1], [1, 1]);

  broken = true;
  assert.throws(() => batcher.add([point(101)], 2 * FLUSH_MS + 1));
  broken = false;
  batcher.add([point(102)], 3 * FLUSH_MS + 1);
  assert.deepEqual(writes[2], [2, 2]);

  batcher.flush(4 * FLUSH_MS);
  assert.equal(writes.length, 3);
});

test('store ignores repeated fixes, separates sessions and refuses a second recording', () => {
  const store = new Store(openNodeDb(':memory:'));
  const a = store.start('saver', {}, 90, T0);
  assert.throws(() => store.start('saver', {}, null, T0));
  store.append(a, [point(1), point(1), point(2)], 2);
  store.finish(a, T0 + 5000);

  const b = store.start('detailed', {}, null, T0);
  store.append(b, [point(1)], 1);
  store.logBattery(b, sample(T0));
  assert.equal(store.get(a).points, 2);
  assert.equal(store.get(a).wakeups, 2);
  assert.equal(store.get(b).points, 1);
  assert.equal(store.battery(b)[0].points, 1);

  store.remove(b);
  assert.equal(store.get(b), null);
  assert.equal(store.points(a).length, 2);
});

test('a killed process keeps every batch it had written', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'cairn-recorder-'));
  try {
    const path = join(dir, 'recorder.db');
    const child = spawn(process.execPath, [fileURLToPath(new URL('./testDb.mjs', import.meta.url)), path], {
      stdio: ['ignore', 'pipe', 'inherit'],
    });
    // The child appends without end and prints the point count after each commit.
    let confirmed = 0;
    for await (const chunk of child.stdout) {
      confirmed = Number(chunk.toString().trim().split('\n').at(-1));
      if (confirmed >= 200) break;
    }
    const exited = child.exitCode ?? (await new Promise((r) => { child.on('exit', (_, signal) => r(signal)); child.kill('SIGKILL'); }));
    assert.equal(exited, 'SIGKILL');

    const store = new Store(openNodeDb(path));
    const session = store.active();
    assert.ok(session, 'the recording is still open, so the app can offer to continue it');
    const { points } = store.get(session.id);
    assert.ok(points >= confirmed, `${points} stored, ${confirmed} confirmed`);
    assert.equal(points % 20, 0, 'no half-written batch');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('export keeps a gap as separate segments and pairs the track with the battery log', () => {
  const store = new Store(openNodeDb(':memory:'));
  const id = store.start('balanced', { os: 'ios', debugBuild: false }, 90, T0);
  store.logBattery(id, sample(T0, 'start'));
  store.append(id, [point(0), point(10)], 1);
  store.newSegment(id);
  store.append(id, [point(1000), point(1010, { ele: null })], 1);
  store.logBattery(id, { ...sample(T0 + 2_000_000, 'stop'), level: null });
  store.finish(id, T0 + 2_000_000);
  store.setEndPct(id, 84);

  const files = exportFiles(store.get(id), store.points(id), store.battery(id));
  assert.deepEqual(Object.keys(files), ['track.gpx', 'battery.csv', 'points.csv', 'session.json']);
  assert.equal(files['track.gpx'].match(/<trkseg>/g).length, 2);
  assert.equal(files['track.gpx'].match(/<trkpt /g).length, 4);
  assert.equal(files['track.gpx'].match(/<ele>/g).length, 3);

  const battery = files['battery.csv'].trim().split('\n');
  assert.equal(battery[1], '2026-01-01T12:00:00.000Z,0,balanced,start,85,1,0,background,0,0');
  assert.equal(battery[2], '2026-01-01T12:33:20.000Z,2000,balanced,stop,,1,0,background,4,2');

  const session = JSON.parse(files['session.json']);
  assert.equal(session.startPct, 90);
  assert.equal(session.endPct, 84);
  assert.equal(session.setup.debugBuild, false);
  // Two stretches of 0.001 degrees of latitude, about 111 m each; the gap between them is left out.
  assert.ok(Math.abs(session.trackMeters - 222) <= 1, String(session.trackMeters));
});

test('an empty or oddly named track is still well-formed', () => {
  assert.match(toGpx('a < b & c', []), /<name>a &lt; b &amp; c<\/name>/);
  assert.equal(trackMeters([]), 0);
});

test('every preset runs the Android foreground service', () => {
  for (const id of PRESET_IDS) {
    for (const os of ['ios', 'android']) assert.ok(taskOptions(id, os).foregroundService);
  }
});
