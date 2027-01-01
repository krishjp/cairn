import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';

// The app's bundler finds files without their extension; Node needs it
registerHooks({ resolve: (name, context, next) => next(/^\.\/(api|connection)$/.test(name) ? `${name}.ts` : name, context) });
const { apiRequest, canReachServer, timing } = await import('./api.ts');
const { answered, getIsOffline } = await import('./connection.ts');
// A twentieth of the real waits
Object.assign(timing, { readMs: 1000, checkMs: 100, giveUpMs: 400, failedCheckLastsMs: 100 });

/** `up` answers, `down` refuses, `silent` never answers, `gateway` has something else answer for it. */
let server = 'up';
let calls = [];
let slowPage = 0;
let slowHealth = 0;
let pageStatus = 200;
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
globalThis.fetch = (url, { signal }) => {
  calls.push(url);
  const isHealth = url.endsWith('/health');
  return new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new Error('aborted')));
    if (server === 'down') reject(new Error('refused'));
    if (server === 'gateway') resolve(new Response('{}', { status: 502 }));
    if (server === 'up') setTimeout(() => resolve(new Response('{"ok":true}', { status: isHealth ? 200 : pageStatus })), isHealth ? slowHealth : slowPage);
  });
};
const milliseconds = async (run) => {
  const start = Date.now();
  await run();
  return Date.now() - start;
};
const fails = () => assert.rejects(apiRequest('/strava/feed'), { status: 0, message: /Can't reach Ometto/ });
/** Connected, with no check left over from the test before. */
const reset = async () => {
  await wait(timing.giveUpMs + 50);
  server = 'up';
  slowPage = slowHealth = 0;
  pageStatus = 200;
  calls = [];
  answered();
};

test('a server that goes silent is called offline soon, and given up on a little later', async () => {
  await reset();
  server = 'silent';
  const page = milliseconds(fails);
  await wait(timing.checkMs * 2 + 50);
  assert.equal(getIsOffline(), true); // said while the page is still waiting
  const waited = await page;
  // About `checkMs + giveUpMs`. Well short of `readMs`, with room for a slow machine
  assert.ok(waited >= timing.giveUpMs && waited < timing.readMs - 100, `${waited}`);
  calls = [];
  assert.ok((await milliseconds(fails)) < 50);
  assert.equal(calls.length, 0);
});

test('it loads again as soon as the server is back', async () => {
  server = 'up';
  await wait(timing.failedCheckLastsMs);
  assert.deepEqual(await apiRequest('/strava/feed'), { ok: true });
  assert.equal(getIsOffline(), false);
});

test('a refused connection is known at once', async () => {
  await reset();
  server = 'down';
  assert.ok((await milliseconds(fails)) < 50);
  assert.equal(getIsOffline(), true);
});

test('a refused check ends a page that is under way', async () => {
  await reset();
  slowPage = 800;
  const page = milliseconds(fails);
  server = 'down'; // lost after the page was asked for
  assert.ok((await page) < timing.checkMs * 2);
});

test('a slow page is waited for while the server is there', async () => {
  await reset();
  slowPage = 300;
  assert.deepEqual(await apiRequest('/strava/feed'), { ok: true });
  assert.equal(getIsOffline(), false);
});

test('a slow connection is called offline, but what it answers is used', async () => {
  await reset();
  slowHealth = slowPage = 300; // longer than the check waits, shorter than it takes to give up
  const page = apiRequest('/strava/feed');
  await wait(250);
  assert.equal(getIsOffline(), true);
  assert.deepEqual(await page, { ok: true });
  assert.equal(getIsOffline(), false);
});

test('a slow connection is not refused the next page either', async () => {
  await reset();
  slowHealth = slowPage = 300;
  assert.equal(await canReachServer(), false);
  assert.equal(getIsOffline(), true);
  await wait(timing.failedCheckLastsMs);
  assert.deepEqual(await apiRequest('/strava/feed'), { ok: true });
});

test('a page slower than the check gives up is kept while others are answered', async () => {
  await reset();
  slowPage = 600;
  const page = apiRequest('/strava/feed');
  slowHealth = 10_000; // the check gets no answer
  await wait(300);
  answered(); // but something else does
  assert.deepEqual(await page, { ok: true });
});

test('a read gives up in the end', async () => {
  await reset();
  slowPage = 5000;
  await assert.rejects(apiRequest('/strava/feed'), { status: 0, message: /too long/ });
});

test('a write is sent once, and waited for, whatever the check says', async () => {
  await reset();
  slowHealth = 10_000;
  slowPage = 600;
  await apiRequest('/activities', { method: 'POST', body: {} });
  assert.equal(calls.length, 1);
});

test('an error from in front of the server counts as gone, and a hike is still sent', async () => {
  await reset();
  server = 'gateway';
  assert.equal(await canReachServer(), false);
  assert.equal(getIsOffline(), true);
  server = 'up';
  calls = [];
  await apiRequest('/activities', { method: 'POST', body: {} });
  assert.equal(calls.length, 1);
  assert.equal(getIsOffline(), false);
});

test('a gateway error on a page asks whether Ometto is there', async () => {
  await reset();
  pageStatus = 502;
  await assert.rejects(apiRequest('/strava/feed'), { status: 502 });
  await wait(10);
  assert.equal(getIsOffline(), false); // Ometto's own 502: it answers its health check
  server = 'gateway';
  await assert.rejects(apiRequest('/strava/feed'), { status: 502 });
  await wait(10);
  assert.equal(getIsOffline(), true);
  server = 'up';
  pageStatus = 200;
});
