import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isUnreachable, keptName } from './keptAnswers.ts';

test('keeps what a hiker reads about rankings, friends and trails', () => {
  assert.equal(keptName('/strava/feed'), 'strava-feed');
  assert.equal(keptName('/users/friends'), 'users-friends');
  assert.equal(keptName('/ranking/route/72'), 'ranking-route-72');
  assert.equal(keptName('/ranking/personal-leaderboard', { query: { limit: 1000 } }), 'ranking-personal-leaderboard_limit=1000');
});

test('keeps different queries apart', () => {
  const name = (limit) => keptName('/ranking/personal-leaderboard', { query: { limit } });
  assert.notEqual(name(1), name(1000));
});

test('keeps nothing that changes things, searches, exports or admin pages', () => {
  assert.equal(keptName('/users/friends', { method: 'POST' }), null);
  assert.equal(keptName('/users/search', { query: { query: 'sam' } }), null);
  assert.equal(keptName('/routes/search', { query: { q: 'mist' } }), null);
  assert.equal(keptName('/users/me/export'), null);
  assert.equal(keptName('/routes/72/gpx', { asText: true }), null);
  assert.equal(keptName('/admin/notices'), null);
  // Asked for where an old answer would mislead, as before replacing a review
  assert.equal(keptName('/activities/a', { fresh: true }), null);
});

test('counts a server that is down as unreachable, but not one that answered', () => {
  for (const status of [0, 502, 503, 504, 521, 530]) assert.ok(isUnreachable(status), String(status));
  for (const status of [200, 401, 404, 429, 500]) assert.ok(!isUnreachable(status), String(status));
});

test('keeps only the newest posts of the feed', () => {
  assert.equal(keptName('/strava/feed', { query: { offset: 20, limit: 20 } }), null);
});
