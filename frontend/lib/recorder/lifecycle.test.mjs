import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import { deliver, launch, newPhone, phone, walk } from './testNative.mjs';

const { keptPoints, totalMs, trackStats } = await import('./export.ts');
const MINUTE = 60_000;

beforeEach(newPhone);

const finished = (store) => {
  const [session] = store.list();
  const points = store.points(session.id);
  return { session, points, ...trackStats(keptPoints(points, session)) };
};
/** Within a few seconds, or metres. */
const near = (actual, expected, slack) => assert.ok(Math.abs(actual - expected) <= slack, `${actual} is not about ${expected}`);

test('a pause counts in neither time nor distance, and stops location updates', async () => {
  const { recorder, store } = await launch();
  await recorder.startRecording('balanced', null);
  await walk(600);
  await recorder.pauseRecording();
  assert.equal(phone.isUpdating, false);
  assert.ok(store.active().pausedAt);

  // A long break, ending some way from where it started
  phone.clock += 45 * MINUTE;
  phone.at += 500;
  await recorder.resumeRecording();
  assert.equal(store.active().pausedAt, null);
  await walk(300);
  await recorder.stopRecording();

  const { session, points, hikingMs, meters, movingMs } = finished(store);
  near(hikingMs, 15 * MINUTE, 30_000);
  near(meters, 900 * 1.2, 40);
  near(totalMs(session, 0), 60 * MINUTE, 30_000);
  near(movingMs, 15 * MINUTE, 30_000);
  assert.equal(new Set(points.map((p) => p.segment)).size, 2);
  assert.equal(session.pausedAt, null);
});

test('finishing while paused ends the hike where the break began', async () => {
  const { recorder, store } = await launch();
  await recorder.startRecording('balanced', null);
  await walk(300);
  await recorder.pauseRecording();
  const pausedAt = phone.clock;
  phone.clock += 90 * MINUTE;
  await recorder.stopRecording();
  assert.equal(store.list()[0].endedAt, pausedAt);
});

test('closing the app never ends a hike: opening it again carries on, in a new segment', async () => {
  let app = await launch();
  await app.recorder.startRecording('balanced', null);
  await walk(600);
  app.task.flushLive();
  phone.isUpdating = false; // swiped away, and the system stopped locations too
  phone.clock += 15 * MINUTE;
  phone.at += 900;

  app = await launch();
  const launchedAt = phone.clock;
  const result = await app.recorder.resumeOnOpen(launchedAt);
  assert.equal(result.kind, 'resumed');
  assert.equal(result.gapTo - result.gapFrom, 15 * MINUTE);
  assert.equal(phone.isUpdating, true);
  await walk(300);
  await app.recorder.stopRecording();

  const { points, hikingMs, meters } = finished(app.store);
  assert.equal(new Set(points.map((p) => p.segment)).size, 2);
  near(hikingMs, 15 * MINUTE, 30_000);
  near(meters, 900 * 1.2, 40); // nothing drawn across the gap
});

test('a paused hike reopens paused and does not resume by itself', async () => {
  let app = await launch();
  await app.recorder.startRecording('balanced', null);
  await walk(60);
  await app.recorder.pauseRecording();
  phone.clock += 3 * 60 * MINUTE;

  app = await launch();
  assert.equal(await app.recorder.resumeOnOpen(phone.clock), null);
  assert.equal(phone.isUpdating, false);
  assert.ok(app.store.active().pausedAt);
  assert.equal(app.summary.recordingState(app.store.active(), app.task.liveSessionId()), 'paused');

  // Nor does a location the system hands over late
  const before = app.store.points(app.store.active().id).length;
  phone.isUpdating = true;
  await deliver();
  assert.equal(phone.isUpdating, false);
  assert.equal(app.store.points(app.store.active().id).length, before);
});

for (const [hours, expected] of [[11, 'resumed'], [13, 'ask']]) {
  test(`a ${hours} hour gap: ${expected}`, async () => {
    let app = await launch();
    await app.recorder.startRecording('balanced', null);
    await walk(60);
    app.task.flushLive();
    phone.isUpdating = false;
    phone.clock += hours * 60 * MINUTE;

    app = await launch();
    const result = await app.recorder.resumeOnOpen(phone.clock);
    assert.equal(result.kind, expected);
    assert.equal(phone.isUpdating, expected === 'resumed');
    assert.equal(app.store.list()[0].endedAt, null);
    if (expected === 'ask') {
      const last = app.store.list()[0].lastPointAt;
      await app.recorder.stopRecording();
      assert.equal(app.store.list()[0].endedAt, last);
    }
  });
}

test('with location access removed the hike is kept and the reason given', async () => {
  let app = await launch();
  await app.recorder.startRecording('balanced', null);
  await walk(60);
  app.task.flushLive();
  phone.isUpdating = false;
  phone.permission = false;

  app = await launch();
  const result = await app.recorder.resumeOnOpen(phone.clock);
  assert.equal(result.kind, 'blocked');
  assert.match(result.message, /location access/);
  assert.equal(phone.isUpdating, false);
  assert.ok(app.store.active());
});

test('the system restarting the app and the hiker opening it start one recording, once', async () => {
  let app = await launch();
  await app.recorder.startRecording('balanced', null);
  await walk(60);
  app.task.flushLive();
  phone.clock += 40 * MINUTE; // longer than the old 30 minute limit

  app = await launch();
  await Promise.all([deliver(), app.recorder.resumeOnOpen(phone.clock)]);
  app.task.flushLive();
  assert.equal(app.store.list().length, 1);
  assert.equal(app.store.active().segment, 1);
});

test('two presses of Start make one recording', async () => {
  const { recorder, store } = await launch();
  const results = await Promise.allSettled([recorder.startRecording('saver', null), recorder.startRecording('saver', null)]);
  assert.deepEqual(results.map((r) => r.status), ['fulfilled', 'rejected']);
  assert.equal(store.list().length, 1);
  assert.equal(phone.isUpdating, true);
});

test('a full disk is reported, nothing is lost, and finishing waits for the points to be saved', async () => {
  const { recorder, task, store } = await launch();
  await recorder.startRecording('balanced', null);
  phone.isFull = true;
  await walk(600);
  assert.match(task.saveProblem().error, /full/);
  assert.equal(task.saveProblem().unsaved, 60);
  await assert.rejects(recorder.stopRecording(), recorder.UnsavedPointsError);
  assert.equal(store.list()[0].endedAt, null);
  assert.equal(phone.isUpdating, true);

  phone.isFull = false;
  await walk(30);
  assert.equal(task.saveProblem(), null);
  assert.ok(store.list()[0].points >= 61);
  await recorder.stopRecording();
  assert.ok(store.list()[0].endedAt);
});

test('points that could not be saved before a pause stay in their own segment', async () => {
  const { recorder, store } = await launch();
  await recorder.startRecording('balanced', null);
  phone.isFull = true;
  await walk(100);
  phone.clock += 1000; // so the fix drained at the pause is not the last one again
  await recorder.pauseRecording();
  phone.clock += 10 * MINUTE;
  phone.isFull = false;
  await recorder.resumeRecording();
  await walk(100);
  await recorder.stopRecording();
  const segments = finished(store).points.map((p) => p.segment);
  assert.equal(segments.filter((s) => s === 0).length, 11); // ten walked, and one drained at the pause
  assert.equal(segments.filter((s) => s === 1).length, 10);
});

test('leaving the app saves what is buffered', async () => {
  const { recorder, store } = await launch();
  await recorder.startRecording('balanced', null);
  await walk(20);
  assert.equal(store.list()[0].points, 0);
  for (const listener of phone.listeners) listener('background');
  assert.equal(store.list()[0].points, 2);
});

test('discarding stops location updates, and the recording can be brought back', async () => {
  const { recorder, store } = await launch();
  await recorder.startRecording('balanced', null);
  await walk(300);
  const id = store.active().id;
  await recorder.discardRecording();
  assert.equal(phone.isUpdating, false);
  assert.equal(store.active(), null);
  const discarded = store.get(id);
  assert.equal(discarded.deletedAt, phone.clock);
  assert.ok(discarded.points > 20);
  assert.equal(discarded.endedAt, discarded.lastPointAt);
  store.setDeleted(id, null);
  assert.equal(store.get(id).deletedAt, null);
});

test('a recording is sent with the same id after its answer was lost and it was trimmed', async () => {
  const { recorder, store, upload } = await launch();
  await recorder.startRecording('balanced', null);
  await walk(600);
  await recorder.stopRecording();
  const { id, startedAt, recordingId } = store.list()[0];
  const offTrail = { activity_id: 'hike', trail: { id: 7, name: 'Ridge' }, is_one_of_several: false };
  const sent = [];
  let isLost = true;
  const api = async (path, options) => {
    if (path !== '/activities/gpx') return { name: 'Ridge' };
    sent.push(options.body.get('recording_id'));
    if (isLost) throw new Error('The connection was lost.');
    return { route_id: 7, already_logged: true, updated: true, off_trail: [offTrail] };
  };

  await assert.rejects(upload.addToHikes(id, 'me', api));
  assert.equal(store.get(id).addedAt, null);
  store.setTrim(id, startedAt + 60_000, null);
  isLost = false;
  const added = await upload.addToHikes(id, 'me', api);

  assert.deepEqual(sent, [recordingId, recordingId]);
  assert.deepEqual(added, { routeId: 7, trailName: 'Ridge', alreadyLogged: true, updated: true, offTrail: [offTrail] });
  assert.equal(store.get(id).routeId, 7);
});
