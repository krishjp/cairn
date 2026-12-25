import assert from 'node:assert/strict';
import { test } from 'node:test';
import { draftProblem, groupNotices, noticeSource, noticeTitle, toDraft, toFields } from './notices.ts';

test('a notice says what it is and until when', () => {
  assert.equal(noticeTitle({ kind: 'permit', end_on: null }), 'Permit needed');
  assert.equal(noticeTitle({ kind: 'closure', end_on: '2027-12-31' }), 'Closed through December 31, 2027');
});

test('a notice says when it was checked and where to look', () => {
  const source_url = 'https://www.nps.gov/zion/planyourvisit/angels-landing-hiking-permits.htm';
  assert.equal(noticeSource({ source_url, checked_on: '2026-01-05' }), 'Checked January 5, 2026. See nps.gov for what applies now.');
  assert.match(noticeSource({ source_url: 'http://example.org?a=1', checked_on: '2026-01-05' }), /See example\.org for/);
});

const draft = { ...toDraft(), text: ' Closed at the top. ', source_url: 'https://www.nps.gov/yose ' };

test('a draft is sent without spaces around it, and without empty days', () => {
  assert.equal(draftProblem(draft), null);
  assert.deepEqual(toFields(draft), { kind: 'caution', text: 'Closed at the top.', source_url: 'https://www.nps.gov/yose', start_on: null, end_on: null });
  const dated = { ...draft, start_on: '2028-02-29', end_on: '2028-02-29' };
  assert.equal(draftProblem(dated), null);
  assert.equal(toFields(dated).end_on, '2028-02-29');
});

test('a draft says what is wrong with it', () => {
  assert.match(draftProblem({ ...draft, text: '  ' }), /Write what/);
  for (const source_url of ['', 'nps.gov', 'javascript:alert(1)', 'https://nps']) assert.match(draftProblem({ ...draft, source_url }), /link/);
  for (const end_on of ['May 28', '2027-02-29', '2027-13-01', '2027-1-1', '2027-01-00']) assert.match(draftProblem({ ...draft, end_on }), /like 2027/);
  assert.match(draftProblem({ ...draft, start_on: '2027-05-02', end_on: '2027-05-01' }), /before/);
});

test('each notice is in one group, with those that need something first', () => {
  const make = (id, is_shown, is_over, is_due) => ({ id, is_shown, is_over, is_due });
  const groups = groupNotices([make(1, true, false, false), make(2, false, true, false), make(3, true, false, true), make(4, false, false, false), make(5, false, false, true)]);
  assert.deepEqual(groups.map((g) => [g.title, g.notices.map((n) => n.id)]), [
    ['Not checked for a while', [3, 5]],
    ['Past their last day', [2]],
    ['Showing now', [1]],
    ['Not started yet', [4]],
  ]);
  assert.deepEqual(groupNotices([]), []);
});
