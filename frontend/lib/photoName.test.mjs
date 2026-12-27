import assert from 'node:assert/strict';
import { test } from 'node:test';
import { keptPhotoName } from './photoName.ts';

const address = (path) => `https://cairn.example${path}`;

test('a preview keeps its name when its address is signed again', () => {
  const at = (expires) => address(`/api/v1/photos/0a1b-2c?expires=${expires}&signature=abc${expires}&size=preview`);
  assert.equal(keptPhotoName(at(1)), 'photo-0a1b-2c.jpg');
  assert.equal(keptPhotoName(at(2)), keptPhotoName(at(1)));
});

test('a new profile picture has a new name', () => {
  const at = (v) => address(`/api/v1/avatars/0a1b-2c?expires=1&signature=abc&v=${v}`);
  assert.notEqual(keptPhotoName(at(1)), keptPhotoName(at(2)));
});

test('whole photos and other pictures are not kept', () => {
  assert.equal(keptPhotoName(address('/api/v1/photos/0a1b-2c?expires=1&signature=abc')), null);
  assert.equal(keptPhotoName('https://upload.wikimedia.org/a.jpg'), null);
  assert.equal(keptPhotoName('file:///photos/a.jpg'), null);
});
