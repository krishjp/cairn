import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { beforeEach, test } from 'node:test';

// The app's bundler finds files without their extension; Node needs it
registerHooks({ resolve: (name, context, next) => next(/^\.\/(api|connection)$/.test(name) ? `${name}.ts` : name, context) });
const { STILL_TO_SET, signUp } = await import('./signUp.ts');

/** The account on the server, once there is one. */
let account;
let calls;
let savesChoice;
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

beforeEach(() => {
  account = null;
  calls = [];
  savesChoice = true;
});

globalThis.fetch = async (url, { method = 'GET', body, headers } = {}) => {
  const path = new URL(url, 'http://test').pathname.replace('/api/v1', '');
  if (path === '/health') return json({});
  calls.push(`${method} ${path}`);
  const sent = JSON.parse(body);
  if (path === '/auth/email/signup') {
    if (sent.signup_token !== 'good') return json({ detail: 'This sign-up has expired. Please start again.' }, 400);
    account ??= { display_name: sent.display_name, is_private: false };
    return json({ status: 'signed_in', token: 'session', user: account });
  }
  assert.equal(new Headers(headers).get('Authorization'), 'Bearer session');
  if (!savesChoice) return json({ detail: 'Not now' }, 500);
  account = { ...account, ...sent };
  return json(account);
};

test('a public account needs nothing more', async () => {
  const { user, token } = await signUp('good', 'Ana', false);
  assert.equal(user.is_private, false);
  assert.equal(token, 'session');
  assert.deepEqual(calls, ['POST /auth/email/signup']);
});

test('a private account is private before anyone is signed in', async () => {
  const { user, token } = await signUp('good', 'Ana', true);
  assert.equal(user.is_private, true);
  assert.equal(account.is_private, true);
  assert.equal(token, 'session');
});

test('a choice that could not be saved is never passed over, and trying again saves it', async () => {
  savesChoice = false;
  await assert.rejects(signUp('good', 'Ana', true), { message: STILL_TO_SET });
  savesChoice = true;
  assert.equal((await signUp('good', 'Ana', true)).user.is_private, true);
});

test('changing to public on a second try is kept too', async () => {
  await signUp('good', 'Ana', true);
  assert.equal((await signUp('good', 'Ana', false)).user.is_private, false);
});

test('an expired sign-up says so', async () => {
  await assert.rejects(signUp('old', 'Ana', true), { message: 'This sign-up has expired. Please start again.' });
  assert.deepEqual(calls, ['POST /auth/email/signup']);
});
