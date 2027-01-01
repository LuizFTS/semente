import assert from 'node:assert/strict';
import { test } from 'node:test';
import { defaultSettings } from '../models/studio.models.ts';
import { aiMode, backendForMode } from './ai-providers.ts';

test('each backend belongs to one of the three options', () => {
  assert.equal(aiMode('openai'), 'local');
  assert.equal(aiMode('none'), 'none');
  for (const b of ['gemini', 'openai-cloud', 'anthropic']) assert.equal(aiMode(b), 'external');
});

test('choosing the external option goes back to the provider used before', () => {
  const s = { ...defaultSettings(), backend: 'openai', gemini_api_key: 'g' };
  assert.equal(backendForMode('external', s, 'anthropic'), 'anthropic');
});

test('without one, it picks a provider that has a key, or Gemini', () => {
  const s = { ...defaultSettings(), backend: 'openai' };
  assert.equal(backendForMode('external', s), 'gemini');
  assert.equal(backendForMode('external', { ...s, anthropic_api_key: 'a' }), 'anthropic');
});

test('choosing the current option changes nothing', () => {
  assert.equal(backendForMode('external', { ...defaultSettings(), backend: 'anthropic', gemini_api_key: 'g' }), 'anthropic');
  assert.equal(backendForMode('local', defaultSettings()), 'openai');
  assert.equal(backendForMode('none', defaultSettings()), 'none');
});
