import assert from 'node:assert/strict';
import { test } from 'node:test';
import { answered, getIsOffline, gotNoAnswer, reloadDecider, subscribe } from './connection.ts';

test('offline after a request gets no answer, until one does', () => {
  let changes = 0;
  const unsubscribe = subscribe(() => changes++);
  answered(100);
  assert.equal(getIsOffline(), false);
  gotNoAnswer(200);
  gotNoAnswer(210);
  assert.equal(getIsOffline(), true);
  answered(300);
  assert.equal(getIsOffline(), false);
  assert.equal(changes, 2); // only told when it changes
  unsubscribe();
});

test('one slow request does not mean offline when a later one was answered', () => {
  answered(500);
  gotNoAnswer(400);
  assert.equal(getIsOffline(), false);
});

test('what failed is loaded again once the connection is back, and only that', () => {
  const failed = reloadDecider();
  assert.equal(failed(true, true), false); // still offline
  assert.equal(failed(false, true), true);
  assert.equal(failed(false, true), false); // failed again with the connection there: no loop

  const loaded = reloadDecider();
  loaded(true, false);
  assert.equal(loaded(false, false), false);
});

test('a failure that comes after the connection is back is loaded again too', () => {
  const decide = reloadDecider();
  decide(true, false);
  decide(false, false);
  assert.equal(decide(false, true), true);
});

test('an error with the connection there all along is left alone', () => {
  assert.equal(reloadDecider()(false, true), false);
});
