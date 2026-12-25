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
