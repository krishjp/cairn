import assert from 'node:assert/strict';
import { test } from 'node:test';
import { withSearch } from './recentSearches.ts';

test('puts a search first, and keeps it once', () => {
  assert.deepEqual(withSearch(['zion', 'baldy'], ' Baldy '), ['Baldy', 'zion']);
});

test('forgets the oldest', () => {
  const kept = ['a', 'b', 'c', 'd', 'e', 'f', 'g'].reduce(withSearch, []);
  assert.deepEqual(kept, ['g', 'f', 'e', 'd', 'c', 'b']);
});
