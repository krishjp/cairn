import assert from 'node:assert/strict';
import { test } from 'node:test';
import { noticeSource, noticeTitle } from './notices.ts';

test('a notice says what it is and until when', () => {
  assert.equal(noticeTitle({ kind: 'permit', end_on: null }), 'Permit needed');
  assert.equal(noticeTitle({ kind: 'closure', end_on: '2027-12-31' }), 'Closed through December 31, 2027');
});

test('a notice says when it was checked and where to look', () => {
  const source_url = 'https://www.nps.gov/zion/planyourvisit/angels-landing-hiking-permits.htm';
  assert.equal(noticeSource({ source_url, checked_on: '2026-01-05' }), 'Checked January 5, 2026. See nps.gov for what applies now.');
  assert.match(noticeSource({ source_url: 'http://example.org?a=1', checked_on: '2026-01-05' }), /See example\.org for/);
});
