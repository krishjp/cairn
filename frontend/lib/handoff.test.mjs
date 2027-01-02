import assert from 'node:assert/strict';
import { test } from 'node:test';
import { forgetHandoffs, offered, readAnswer, SIGN_IN_FAILED, takeHandoff, VERIFIER_KEY } from './handoff.ts';

const all = { google: true, apple: true, apple_native: true };
const keep = (value) => {
  const kept = new Map(value ? [[VERIFIER_KEY, value]] : []);
  return { kept, get: async (key) => kept.get(key) ?? null, remove: async (key) => void kept.delete(key) };
};

test('only what the server has set up is offered', () => {
  assert.deepEqual(offered(null, true), []);
  assert.deepEqual(offered(all, true), ['apple', 'google']);
  assert.deepEqual(offered({ ...all, apple: false }, false), ['google']);
  assert.deepEqual(offered({ ...all, google: false }, false), ['apple']);
});

test('the iOS app never offers Google without Apple', () => {
  assert.deepEqual(offered({ ...all, apple_native: false }, true), []);
  // The website's Apple sign-in isn't needed for the app
  assert.deepEqual(offered({ ...all, apple: false }, true), ['apple', 'google']);
});

test('backing out is not an error, and anything else without a handoff is', () => {
  assert.equal(readAnswer({ social_error: 'cancelled' }), null);
  assert.equal(readAnswer({ handoff: 'h' }), 'h');
  assert.throws(() => readAnswer({ social_error: 'failed' }), { message: SIGN_IN_FAILED });
  assert.throws(() => readAnswer({}), { message: SIGN_IN_FAILED });
});

test('a handoff that arrives twice is sent once', async () => {
  const storage = keep('secret');
  let sent = 0;
  const send = async (body) => ({ ...body, sent: ++sent });
  const both = await Promise.all([takeHandoff('twice', { storage, send }), takeHandoff('twice', { storage, send })]);
  assert.deepEqual(both[0], { handoff: 'twice', verifier: 'secret', sent: 1 });
  assert.equal(both[1], both[0]);
  assert.equal(storage.kept.size, 0);
});

test('a link this device never asked for is not sent', async () => {
  await assert.rejects(takeHandoff('strange', { storage: keep(), send: assert.fail }), /expired/);
});

test('a lost connection can be tried again', async () => {
  const storage = keep('secret');
  await assert.rejects(takeHandoff('lost', { storage, send: async () => { throw new Error('offline'); } }), /offline/);
  assert.equal(await takeHandoff('lost', { storage, send: async () => 'in' }), 'in');
});

test('after signing out, an old answer does not sign anyone in', async () => {
  const storage = keep('secret');
  assert.equal(await takeHandoff('old', { storage, send: async () => 'in' }), 'in');
  forgetHandoffs();
  await assert.rejects(takeHandoff('old', { storage, send: assert.fail }), /expired/);
});
