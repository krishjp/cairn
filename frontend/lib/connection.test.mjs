import assert from 'node:assert/strict';
import { test } from 'node:test';
import { answered, getIsOffline, gotNoAnswer, subscribe } from './connection.ts';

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
