import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';

// The app's bundler finds files without their extension; Node needs it
registerHooks({ resolve: (name, context, next) => next(/^\.\/(api|connection)$/.test(name) ? `${name}.ts` : name, context) });
const { timing } = await import('./api.ts');
const { answered } = await import('./connection.ts');
const { createSession } = await import('./session.ts');
// A twentieth of the real waits
Object.assign(timing, { readMs: 1000, checkMs: 100, giveUpMs: 400, failedCheckLastsMs: 100 });

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
/** What the server does: how long each path takes, and what it answers. `silent` never answers. */
let server;
globalThis.fetch = (url, { signal, headers }) =>
  new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new Error('aborted')));
    if (server.isRefusing) return reject(new Error('refused'));
    if (server.isSilent) return;
    const isHealth = url.endsWith('/health');
    const token = headers.Authorization?.slice('Bearer '.length);
    const status = isHealth ? 200 : (server.statuses[token] ?? 200);
    const body = status === 200 ? { name: `fresh ${token}` } : { detail: 'No' };
    setTimeout(() => resolve(new Response(JSON.stringify(body), { status })), isHealth ? server.healthMs : server.pageMs);
  });

/** An app that starts with `saved` in its storage. */
async function start(saved) {
  await wait(timing.giveUpMs + 50);
  answered();
  server = { healthMs: 0, pageMs: 0, statuses: {} };
  const kept = new Map(saved ? [['cairn.session', JSON.stringify(saved)]] : []);
  const app = { user: undefined, kept };
  app.session = createSession({
    storage: {
      get: async (key) => kept.get(key) ?? null,
      set: async (key, value) => void kept.set(key, value),
      remove: async (key) => void kept.delete(key),
    },
    show: (user) => (app.user = user),
    toUser: (profile, token) => ({ name: profile.name, token }),
  });
  return app;
}
const ann = { name: 'Ann', token: 'ann' };
const restored = async (app) => {
  const from = Date.now();
  await app.session.restore();
  return Date.now() - from;
};

test('a good connection opens the app with the profile as it is now', async () => {
  const app = await start(ann);
  await restored(app);
  assert.equal(app.user.name, 'fresh ann');
});

test('with no connection the saved session opens at once', async () => {
  const app = await start(ann);
  server.isRefusing = true;
  assert.ok((await restored(app)) < 50);
  assert.deepEqual(app.user, ann);
});

test('a silent server holds the app up only as long as the check', async () => {
  const app = await start(ann);
  server.isSilent = true;
  const waited = await restored(app);
  assert.ok(waited >= timing.checkMs && waited < timing.checkMs + 80, `${waited}`);
  assert.deepEqual(app.user, ann);
});

test('a slow profile is not waited for, and is used when it comes', async () => {
  const app = await start(ann);
  server.pageMs = 300;
  assert.ok((await restored(app)) < 250);
  assert.deepEqual(app.user, ann);
  await wait(250);
  assert.equal(app.user.name, 'fresh ann');
});

test('an expired session is signed out, also when that answer comes late', async () => {
  const app = await start(ann);
  server.statuses.ann = 401;
  server.pageMs = 300;
  await restored(app);
  await wait(250);
  assert.equal(app.user, null);
  assert.equal(app.kept.size, 0);
});

test('a failing server leaves the saved session in place', async () => {
  const app = await start(ann);
  server.statuses.ann = 500;
  await restored(app);
  assert.deepEqual(app.user, ann);
  assert.equal(app.kept.size, 1);
});

const ben = { name: 'Ben', token: 'ben' };
/** Lets an answer that was asked for before arrive after what the test does meanwhile. */
const slow = (app) => {
  server.pageMs = 300;
  return app;
};

test('a late 401 for an earlier sign-in does not sign out whoever signed in since', async () => {
  const app = slow(await start());
  app.session.signIn(ann);
  server.statuses.ann = 401;
  const old = assert.rejects(app.session.request('ann', '/strava/feed'), { status: 401 });
  app.session.signOutOf('ann');
  app.session.signIn(ben);
  await old;
  assert.deepEqual(app.user, ben);
  assert.equal(app.kept.size, 1);
});

test('a 401 for the session in use signs it out', async () => {
  const app = await start();
  app.session.signIn(ann);
  server.statuses.ann = 401;
  await assert.rejects(app.session.request('ann', '/strava/feed'), { status: 401 });
  assert.equal(app.user, null);
  assert.equal(app.kept.size, 0);
});

test('a changed profile that arrives after signing out does not sign in again', async () => {
  const app = await start();
  app.session.signIn(ann);
  app.session.signOutOf('ann');
  app.session.update('ann', { name: 'Ann, now private' });
  assert.equal(app.user, null);
  assert.equal(app.kept.size, 0);
  app.session.signIn(ben);
  app.session.update('ann', { name: 'Ann, now private' });
  assert.deepEqual(app.user, ben);
  app.session.update('ben', { name: 'Benjamin' });
  assert.equal(app.user.name, 'Benjamin');
});

test('signing out while the saved session is still being checked stays signed out', async () => {
  const app = slow(await start(ann));
  await app.session.restore(); // shown from storage, the profile is still on its way
  app.session.signOutOf('ann');
  await wait(250);
  assert.equal(app.user, null);
  assert.equal(app.kept.size, 0);
});

for (const status of [200, 401, 500]) {
  test(`signing in while the saved session is checked wins over a late ${status} for it`, async () => {
    const app = slow(await start(ann));
    server.statuses.ann = status;
    const restoring = app.session.restore();
    await wait(30); // the profile has been asked for
    app.session.signIn(ben);
    await restoring;
    await wait(300);
    assert.deepEqual(app.user, ben);
    assert.equal(JSON.parse(app.kept.get('cairn.session')).token, 'ben');
  });
}

test('signing in before the saved session is read wins too', async () => {
  const app = await start(ann);
  server.healthMs = 50;
  const restoring = app.session.restore();
  app.session.signIn(ben);
  await restoring;
  assert.deepEqual(app.user, ben);
});
