import assert from 'node:assert/strict';
import test from 'node:test';
import { monthGrid, timeAgo } from './date.ts';

test('every month takes six weeks, so the calendar keeps its height', () => {
  // February 2026 fits four weeks exactly, August 2026 needs six
  for (const [month, days] of [[1, 28], [7, 31], [11, 31]]) {
    const grid = monthGrid(2026, month);
    assert.equal(grid.length, 6);
    assert.ok(grid.every((week) => week.length === 7));
    assert.equal(grid.flat().filter(Boolean).length, days);
  }
});

test('a review says how long ago it was for a week, then its date', () => {
  const now = new Date('2026-05-10T12:00:00Z');
  const before = (minutes) => timeAgo(new Date(now.getTime() - minutes * 60_000).toISOString(), now);
  assert.equal(before(-2), 'just now');
  assert.equal(before(0), 'just now');
  assert.equal(before(1), '1 minute ago');
  assert.equal(before(59), '59 minutes ago');
  assert.equal(before(60), '1 hour ago');
  assert.equal(before(23 * 60 + 59), '23 hours ago');
  assert.equal(before(24 * 60), '1 day ago');
  assert.equal(before(6 * 24 * 60), '6 days ago');
  assert.equal(before(7 * 24 * 60), new Date('2026-05-03T12:00:00Z').toLocaleDateString());
});
