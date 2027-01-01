import assert from 'node:assert/strict';
import { test } from 'node:test';
import { joinTags, parseTags, tagsNote } from './tags.ts';

test('hashtags are shown with commas and read back with or without them', () => {
  assert.equal(joinTags(['#fe', '#graça']), '#fe, #graça');
  assert.deepEqual(parseTags('#fe, graça,,  #paz vida '), ['#fe', '#graça', '#paz', '#vida']);
  assert.deepEqual(parseTags(joinTags(['#a', '#b'])), ['#a', '#b']);
});

test('the note counts the characters, separators included', () => {
  assert.equal(tagsNote(['#fe', '#paz']), '9 de 500 caracteres');
  assert.match(tagsNote(['#' + 'x'.repeat(500)]), /501 de 500 caracteres\. O YouTube aceita até 500/);
});
