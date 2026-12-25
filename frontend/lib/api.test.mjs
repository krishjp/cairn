import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';

// The app's bundler finds files without their extension; Node needs it
registerHooks({ resolve: (name, context, next) => next(name === './connection' ? './connection.ts' : name, context) });
const { apiRequest, canReachCairn } = await import('./api.ts');
const { getIsOffline } = await import('./connection.ts');

/** `up` answers, `down` refuses, `silent` never answers, `gateway` has something else answer for it. */
let server = 'up';
let calls = [];
let slowPage = 0;
let pageStatus = 200;
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
globalThis.fetch = (url, { signal }) => {
  calls.push(url);
  return new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new Error('aborted')));
    if (server === 'down') reject(new Error('refused'));
    if (server === 'gateway') resolve(new Response('{}', { status: 502 }));
    const isHealth = url.endsWith('/health');
    if (server === 'up') setTimeout(() => resolve(new Response('{"ok":true}', { status: isHealth ? 200 : pageStatus })), isHealth ? 0 : slowPage);
  });
};
const seconds = async (run) => {
  const start = Date.now();
  await run();
  return (Date.now() - start) / 1000;
};
const fails = () => assert.rejects(apiRequest('/strava/feed'), { status: 0, message: /Can't reach Cairn/ });

test('a server that goes silent is given up on within seconds, then known to be gone', async () => {
  server = 'silent';
  assert.ok((await seconds(fails)) < 4.5);
  assert.equal(getIsOffline(), true);
  calls = [];
  assert.ok((await seconds(fails)) < 0.1);
  assert.equal(calls.length, 0);
});

test('it loads again as soon as the server is back', async () => {
  server = 'up';
  await wait(2000);
  assert.deepEqual(await apiRequest('/strava/feed'), { ok: true });
  assert.equal(getIsOffline(), false);
});

test('a slow page is waited for while the server is there', async () => {
  slowPage = 3000;
  assert.deepEqual(await apiRequest('/strava/feed'), { ok: true });
  assert.equal(getIsOffline(), false);
  slowPage = 0;
});

test('an error from in front of the server counts as gone, and a hike is still sent', async () => {
  server = 'gateway';
  assert.equal(await canReachCairn(), false);
  assert.equal(getIsOffline(), true);
  server = 'up';
  calls = [];
  await apiRequest('/activities', { method: 'POST', body: {} });
  assert.equal(calls.length, 1);
  assert.equal(getIsOffline(), false);
});

test('a gateway error on a page asks whether Cairn is there', async () => {
  server = 'up';
  pageStatus = 502;
  await assert.rejects(apiRequest('/strava/feed'), { status: 502 });
  await wait(10);
  assert.equal(getIsOffline(), false); // Cairn's own 502: it answers its health check
  server = 'gateway';
  await assert.rejects(apiRequest('/strava/feed'), { status: 502 });
  await wait(10);
  assert.equal(getIsOffline(), true);
  server = 'up';
  pageStatus = 200;
});
