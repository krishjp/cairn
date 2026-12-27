import assert from 'node:assert/strict';
import test from 'node:test';
import { monthGrid } from './date.ts';

test('every month takes six weeks, so the calendar keeps its height', () => {
  // February 2026 fits four weeks exactly, August 2026 needs six
  for (const [month, days] of [[1, 28], [7, 31], [11, 31]]) {
    const grid = monthGrid(2026, month);
    assert.equal(grid.length, 6);
    assert.ok(grid.every((week) => week.length === 7));
    assert.equal(grid.flat().filter(Boolean).length, days);
  }
});
