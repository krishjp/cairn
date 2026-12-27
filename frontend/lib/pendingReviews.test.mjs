import assert from 'node:assert/strict';
import test from 'node:test';
import { isOvertaken, isWaiting, sendReview } from './pendingReviews.ts';

const pending = { id: '1', userId: 'u', activityId: 'a', trailName: null, bucket: 3, comment: 'Great', isPrivate: false, base: { text: null, at: null } };
const hike = { trail: { id: 7, name: 'Ridge' }, is_reviewed: false, review: null, reviewed_at: null };

function server(found) {
  const sent = [];
  return { sent, request: async (path, options) => (options?.method ? sent.push([path, options]) : found) };
}

test('sends a review and leaves its comparisons to ask', async () => {
  const { sent, request } = server(hike);
  const after = await sendReview(pending, request, () => {});
  assert.equal(after.sentRouteId, 7);
  assert.equal(after.trailName, 'Ridge');
  assert.equal(sent[0][0], '/ranking/initialize-with-bucket');
  assert.equal(isWaiting(after), false);
});

test('asks the server itself what the review is now, not a kept copy', async () => {
  let asked;
  await sendReview(pending, async (path, options) => (path === '/activities/a' ? ((asked = options), hike) : null), () => {});
  assert.equal(asked.fresh, true);
});

test('changes only the words without a level', async () => {
  const { sent, request } = server(hike);
  assert.equal(await sendReview({ ...pending, bucket: undefined }, request, () => {}), null);
  assert.equal(sent[0][0], '/ranking/comment/7');
});

test('never replaces a review changed somewhere else', async () => {
  const { sent, request } = server({ ...hike, is_reviewed: true, review: 'From the website', reviewed_at: '2026-01-02' });
  const after = await sendReview(pending, request, () => {});
  assert.deepEqual(after.theirs, { text: 'From the website', at: '2026-01-02' });
  assert.equal(sent.length, 0);
});

test('waits for a hike that has no trail yet, which has no page', async () => {
  const request = async (path) => {
    if (path === '/activities/a') throw Object.assign(new Error('Hike not found.'), { status: 404 });
    return [];
  };
  assert.equal(await sendReview(pending, request, () => {}), pending);
});

test('knows its own review again when the answer was lost', () => {
  const now = { text: 'Great', at: '2026-01-02' };
  assert.equal(isOvertaken(pending, now), true);
  assert.equal(isOvertaken({ ...pending, wasTried: true }, now), false);
});

test('asks when it did not know what it was written over', () => {
  const unknown = { ...pending, base: undefined };
  assert.equal(isOvertaken(unknown, { text: null, at: null }), false);
  assert.equal(isOvertaken(unknown, { text: 'Other', at: '2026-01-02' }), true);
});
