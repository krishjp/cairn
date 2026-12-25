import assert from 'node:assert/strict';
import { test } from 'node:test';

const { createOutbox } = await import('./outbox.ts');

const failure = (status) => Object.assign(new Error(`status ${status}`), { status });

/** `answers` says how each send goes: nothing for success, else the status it fails with. */
function setup(ids, answers = {}) {
  const queue = new Set(ids);
  const sent = [];
  const outbox = createOutbox({
    waiting: () => [...queue],
    send: async (id) => {
      sent.push(id);
      if (id in answers) throw failure(answers[id]);
      queue.delete(id);
      return `added ${id}`;
    },
    giveUp: (id) => queue.delete(id),
  });
  return { outbox, queue, sent };
}

test('hikes that are waiting are sent in turn', async () => {
  const { outbox, queue, sent } = setup([1, 2]);
  await outbox.flush('me');
  assert.deepEqual(sent, [1, 2]);
  assert.equal(queue.size, 0);
  assert.deepEqual(outbox.getState().results, { 1: 'added 1', 2: 'added 2' });
  assert.equal(outbox.getState().sending, null);
});

test('with no connection they all stay waiting, and go once it is back', async () => {
  const answers = { 1: 0 };
  const { outbox, queue, sent } = setup([1, 2], answers);
  await outbox.flush('me');
  assert.deepEqual(sent, [1]);
  assert.equal(queue.size, 2);
  delete answers[1];
  await outbox.flush('me');
  assert.equal(queue.size, 0);
});

test('one the server refuses is dropped with its reason, and the rest still go', async () => {
  const { outbox, queue } = setup([1, 2], { 1: 400 });
  await outbox.flush('me');
  assert.equal(queue.size, 0);
  assert.deepEqual(outbox.getState().errors, { 1: 'status 400' });
  assert.deepEqual(outbox.getState().results, { 2: 'added 2' });
});

test('asking twice at once sends each hike once', async () => {
  const { outbox, sent } = setup([1]);
  await Promise.all([outbox.flush('me'), outbox.flush('me')]);
  assert.deepEqual(sent, [1]);
});
