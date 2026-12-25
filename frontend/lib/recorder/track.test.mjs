import assert from 'node:assert/strict';
import { test } from 'node:test';
import './testNative.mjs'; // lets these modules import each other in plain Node
import { openNodeDb } from './testDb.mjs';

const { exportFiles, keptPoints, stepIndex, totalMs, trackStats, uploadGpx } = await import('./export.ts');
const { detectDrive } = await import('./drive.ts');
const { Store, DB_VERSION, daysLeft } = await import('./store.ts');
const { formatElapsed, hasLostSignal, resumeAction, statusText } = await import('./summary.ts');

const T0 = Date.UTC(2026, 0, 1, 12);

/** A track made of stretches: how long, how fast, and how often a fix arrives. */
function track(...stretches) {
  const points = [{ t: T0, lat: 37, lon: -119, ele: 1200, acc: 5, segment: 0 }];
  let meters = 0;
  let t = T0;
  for (const [seconds, mps, every = 10, extra = {}] of stretches) {
    for (let s = every; s <= seconds; s += every) {
      t += every * 1000;
      meters += mps * every;
      points.push({ t, lat: 37 + meters / 111_195, lon: -119, ele: 1200, acc: 5, segment: 0, ...extra });
    }
  }
  return points;
}
const walkFor = (seconds) => [seconds, 1.3];
const driveFor = (seconds) => [seconds, 18, 5];
/** The time `seconds` into the track, give or take a little. */
const about = (actual, seconds) => assert.ok(Math.abs(actual - T0 - seconds * 1000) <= 30_000, `${(actual - T0) / 1000} s, not ${seconds}`);

test('a drive home is found from where it began', () => {
  const drive = detectDrive(track(walkFor(3600), driveFor(600)));
  about(drive.from, 3600);
  assert.equal(drive.until, null);
});

test('a drive to the trailhead is found up to where it ended', () => {
  const drive = detectDrive(track(driveFor(600), walkFor(3600)));
  about(drive.until, 600);
  assert.equal(drive.from, null);
});

test('a drive next to a short walk is found on the right side of it', () => {
  const home = detectDrive(track(walkFor(400), driveFor(180)));
  about(home.from, 400);
  assert.equal(home.until, null);
  const there = detectDrive(track(driveFor(180), walkFor(400)));
  about(there.until, 180);
  assert.equal(there.from, null);
});

test('city driving counts, though it never goes two minutes without a stop', () => {
  const stops = Array.from({ length: 5 }, () => [driveFor(70), [30, 0]]).flat();
  about(detectDrive(track(walkFor(3600), ...stops)).from, 3600);
});

test('a position reported twice does not break up a drive', () => {
  const points = track(walkFor(1800), driveFor(180));
  const repeated = points.flatMap((p, i) => (i % 5 === 0 ? [p, { ...p, t: p.t + 1 }] : [p]));
  about(detectDrive(repeated).from, 1800);
});

test('a lost signal is mentioned only until the next point', () => {
  const lastError = `${new Date(T0).toISOString()} kCLErrorDomain`;
  assert.equal(hasLostSignal({ lastError, lastPointAt: T0 - 1000 }), true);
  assert.equal(hasLostSignal({ lastError, lastPointAt: T0 + 1000 }), false);
  assert.equal(hasLostSignal({ lastError: null, lastPointAt: null }), false);
  assert.equal(hasLostSignal({ lastError: 'While pausing: failed', lastPointAt: null }), false);
});

test('traffic lights and a walk to the front door are part of the drive home', () => {
  const drive = detectDrive(track(walkFor(3600), driveFor(300), [120, 0], driveFor(300), walkFor(120)));
  about(drive.from, 3600);
});

test('no drive: walking, a trail run, a GPS spike, poor accuracy, or one short burst', () => {
  assert.equal(detectDrive(track(walkFor(7200))), null);
  assert.equal(detectDrive(track([3600, 4.5])), null);
  const spiked = track(walkFor(1800));
  spiked[175] = { ...spiked[175], lat: spiked[175].lat + 0.05 };
  spiked[176] = { ...spiked[176], lat: spiked[176].lat + 0.05 };
  assert.equal(detectDrive(spiked), null);
  assert.equal(detectDrive(track(walkFor(1800), [300, 18, 5, { acc: 300 }])), null);
  assert.equal(detectDrive(track(walkFor(1800), driveFor(60))), null);
});

test('a ferry or lift in the middle of a hike is not trimmed', () => {
  assert.equal(detectDrive(track(walkFor(1800), [600, 9, 5], walkFor(1800))), null);
});

test('a recording that is all driving suggests nothing', () => {
  assert.equal(detectDrive(track(driveFor(900))), null);
});

test('trimming changes what counts and what is exported, and deletes nothing', () => {
  const store = new Store(openNodeDb(':memory:'));
  const id = store.start('balanced', {}, 90, T0);
  const points = track(walkFor(600), driveFor(600));
  store.append(id, points, 1);
  store.finish(id, points.at(-1).t);

  store.setTrim(id, null, T0 + 600_000);
  const session = store.get(id);
  const kept = keptPoints(store.points(id), session);
  assert.equal(kept.length, 61);
  assert.equal(trackStats(kept).hikingMs, 600_000);
  assert.equal(totalMs(session, 0), 600_000);
  assert.equal(store.points(id).length, points.length);

  const files = exportFiles(session, store.points(id), []);
  assert.equal(files['track.gpx'].match(/<trkpt /g).length, 61);
  assert.equal(files['points.csv'].trim().split('\n').length, points.length + 1);
  const json = JSON.parse(files['session.json']);
  assert.equal(json.hike.totalSeconds, 600);
  assert.ok(json.trackMeters > json.hike.meters * 5);

  store.setTrim(id, null, null);
  assert.equal(keptPoints(store.points(id), store.get(id)).length, points.length);
});

test('the step buttons move about a minute, and always at least one point', () => {
  const points = track(walkFor(600));
  assert.equal(stepIndex(points, 30, 60_000), 36);
  assert.equal(stepIndex(points, 30, -60_000), 24);
  assert.equal(stepIndex(points, 0, -60_000), 0);
  assert.equal(stepIndex([{ t: 0 }, { t: 600_000 }, { t: 900_000 }], 0, 60_000), 1);
});

test('the uploaded GPX has a time on every point and stays within the limits', () => {
  const points = track(walkFor(3000)).map((p, i) => ({ ...p, segment: i < 150 ? 0 : 1 }));
  const full = uploadGpx('Hike', points);
  assert.equal(full.match(/<trkpt /g).length, points.length);
  assert.equal(full.match(/<time>2026-01-01T\d\d:\d\d:\d\d\.000Z<\/time>/g).length, points.length);
  assert.equal(full.match(/<trkseg>/g).length, 2);
  assert.equal(uploadGpx('Hike', points), full); // the same file again, so a retry is recognised

  const thinned = uploadGpx('Hike', points, 100);
  assert.ok(thinned.match(/<trkpt /g).length <= 100);
  assert.equal(thinned.match(/<trkseg>/g).length, 2);
  for (const i of [0, 149, 150, points.length - 1]) {
    assert.ok(thinned.includes(new Date(points[i].t).toISOString()), 'both ends of each segment are kept');
  }
  assert.ok(uploadGpx('Hike', points, 1000, 5000).length <= 5000);
});

test('each recording has its own random id, which exports leave out', () => {
  const store = new Store(openNodeDb(':memory:'));
  const ids = [1, 2].map(() => {
    const id = store.start('balanced', {}, null, T0);
    store.finish(id, T0 + 1000);
    const { recordingId } = store.get(id);
    assert.match(recordingId, /^[0-9a-f]{32}$/);
    assert.ok(!Object.values(exportFiles(store.get(id), track(walkFor(60)), [])).join().includes(recordingId));
    return recordingId;
  });
  assert.notEqual(ids[0], ids[1]);
});

/** The tables as the first release made them. */
const VERSION_1 = `
CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, startedAt INTEGER NOT NULL, endedAt INTEGER, preset TEXT NOT NULL,
  setup TEXT NOT NULL, segment INTEGER NOT NULL DEFAULT 0, wakeups INTEGER NOT NULL DEFAULT 0, startPct REAL, endPct REAL, lastError TEXT);
CREATE TABLE points (sessionId INTEGER NOT NULL, t INTEGER NOT NULL, segment INTEGER NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL,
  ele REAL, acc REAL, PRIMARY KEY (sessionId, t)) WITHOUT ROWID;
CREATE TABLE battery (sessionId INTEGER NOT NULL, t INTEGER NOT NULL, event TEXT NOT NULL, level REAL, state INTEGER, lowPower INTEGER,
  appState TEXT NOT NULL, points INTEGER NOT NULL, wakeups INTEGER NOT NULL);
INSERT INTO sessions (startedAt, endedAt, preset, setup, startPct) VALUES (1000, 5000, 'balanced', '{}', 90);
INSERT INTO sessions (startedAt, preset, setup) VALUES (6000, 'saver', '{}');
INSERT INTO points VALUES (1, 2000, 0, 37, -119, NULL, 5), (1, 3000, 0, 37.001, -119, 1200, 5), (2, 7000, 0, 37, -119, NULL, 5);
INSERT INTO battery VALUES (1, 1000, 'start', 0.9, 1, 0, 'active', 0, 0);
`;

test('a database from the first release is upgraded with every recording intact', () => {
  const db = openNodeDb(':memory:');
  db.execSync(VERSION_1);
  const store = new Store(db);
  assert.equal(db.getAllSync('PRAGMA user_version', [])[0].user_version, DB_VERSION);
  assert.deepEqual(store.list().map((s) => [s.id, s.points, s.endedAt, s.startPct]), [[2, 1, null, null], [1, 2, 5000, 90]]);
  assert.equal(store.battery(1).length, 1);
  const old = store.get(1);
  for (const column of ['gapFrom', 'gapTo', 'addedAt', 'addedBy', 'routeId', 'pausedAt', 'trimFrom', 'trimTo', 'driveAnswered', 'deletedAt']) {
    assert.equal(old[column], null, column);
  }
  assert.equal(store.active().pausedAt, null);
  store.append(2, [{ t: 8000, lat: 37, lon: -119, ele: null, acc: null }], 1);
  assert.equal(new Store(db).get(2).points, 2); // opening it again changes nothing
});

test('a database from version 3 keeps every recording and gives each an id', () => {
  const db = openNodeDb(':memory:');
  db.execSync(VERSION_1);
  const added = ['gapFrom INTEGER', 'gapTo INTEGER', 'addedAt INTEGER', 'addedBy TEXT', 'routeId INTEGER', 'pausedAt INTEGER',
    'trimFrom INTEGER', 'trimTo INTEGER', 'driveAnswered INTEGER', 'deletedAt INTEGER'];
  for (const column of added) db.execSync(`ALTER TABLE sessions ADD COLUMN ${column}`);
  db.execSync(`
    UPDATE sessions SET addedAt = 9000, addedBy = 'me', routeId = 7, trimFrom = 2000, trimTo = 3000, driveAnswered = 1 WHERE id = 1;
    UPDATE sessions SET pausedAt = 7500 WHERE id = 2;
    INSERT INTO sessions (startedAt, endedAt, preset, setup, deletedAt) VALUES (8000, 8500, 'saver', '{}', 9500);
    PRAGMA user_version = 3;`);
  const all = () => ['sessions', 'points', 'battery'].map((table) => db.getAllSync(`SELECT * FROM ${table}`, []).map((row) => ({ ...row })));
  const before = all();

  const store = new Store(db);
  const [sessions, ...others] = all();
  assert.deepEqual([sessions.map(({ recordingId, queuedBy, ...rest }) => rest), ...others], before);
  assert.equal(db.getAllSync('PRAGMA user_version', [])[0].user_version, DB_VERSION);
  const ids = sessions.map((s) => s.recordingId);
  assert.equal(new Set(ids).size, 3);
  for (const id of ids) assert.match(id, /^[0-9a-f]{32}$/);
  assert.equal(store.active().id, 2); // the unfinished one can still be carried on

  new Store(db); // opening it again keeps the ids
  assert.deepEqual(all()[0].map((s) => s.recordingId), ids);
});

test('a deleted recording waits 30 days, and one deleted for good leaves nothing', () => {
  const db = openNodeDb(':memory:');
  db.execSync(VERSION_1);
  const store = new Store(db);
  const DAY = 24 * 3600 * 1000;
  store.setDeleted(2, T0); // still recording, so it can't be
  assert.equal(store.get(2).deletedAt, null);
  store.setDeleted(1, T0);
  assert.equal(daysLeft(T0, T0), 30);
  assert.equal(daysLeft(T0, T0 + 29.5 * DAY), 1);
  store.removeOldDeleted(T0 + 29.5 * DAY);
  assert.equal(store.points(1).length, 2);
  store.removeOldDeleted(T0 + 30 * DAY);
  assert.equal(store.get(1), null);
  assert.equal(store.points(1).length + store.battery(1).length, 0);
  assert.equal(store.points(2).length, 1); // the other one is untouched
});

test('words about a recording', () => {
  assert.equal(formatElapsed(45_000), '45 sec');
  assert.equal(formatElapsed(80 * 60_000), '1 h 20 min');
  const session = { pausedAt: T0, lastPointAt: T0, startedAt: T0, points: 3, gapFrom: null, gapTo: null };
  assert.match(statusText(session, 'paused', T0 + 12 * 60_000), /^Paused for 12 min/);
  assert.equal(statusText({ ...session, pausedAt: null }, 'recording', T0 + 3_600_000, T0 + 3_599_000), null);
  assert.equal(resumeAction(session, false, T0), 'none');
  assert.equal(resumeAction(null, false, T0), 'none');
  assert.equal(resumeAction({ ...session, pausedAt: null }, true, T0), 'ensure');
});

test('a finished hike waits for whoever queued it, until it is added or deleted', () => {
  const store = new Store(openNodeDb(':memory:'));
  const id = store.start('balanced', {}, null, T0);
  store.setQueued(id, 'me');
  assert.deepEqual(store.queued('me'), [], 'not while it is still being recorded');
  store.finish(id, T0 + 1000);
  store.setQueued(id, 'me');
  assert.deepEqual([store.queued('me'), store.queued('you')], [[id], []]);
  store.setDeleted(id, T0 + 2000);
  assert.deepEqual(store.queued('me'), []);
  store.setDeleted(id, null);
  store.markAdded(id, 'me', 7, T0 + 3000);
  assert.deepEqual(store.queued('me'), []);
});
