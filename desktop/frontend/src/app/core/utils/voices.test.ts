import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  VIDEO_LANGUAGES,
  defaultSettings,
  normalizeVideoLanguage,
  videoLanguageOptions,
} from '../models/studio.models.ts';
import {
  buildVoiceOptions,
  shouldClearVoiceOnLanguageChange,
  shouldUseVoiceInput,
  voiceForEngine,
  voiceSampleUrl,
} from './voices.ts';

test('video language list has exact order, codes and labels', () => {
  assert.deepEqual(VIDEO_LANGUAGES, [
    { code: '', label: 'Automático' },
    { code: 'pt', label: 'Português' },
    { code: 'en', label: 'Inglês' },
    { code: 'es', label: 'Espanhol' },
    { code: 'fr', label: 'Francês' },
    { code: 'it', label: 'Italiano' },
    { code: 'de', label: 'Alemão' },
  ]);
});

test('normalizeVideoLanguage treats empty and whitespace as null', () => {
  assert.equal(normalizeVideoLanguage(null), null);
  assert.equal(normalizeVideoLanguage(undefined), null);
  assert.equal(normalizeVideoLanguage(''), null);
  assert.equal(normalizeVideoLanguage('   '), null);
  assert.equal(normalizeVideoLanguage('en'), 'en');
  assert.equal(normalizeVideoLanguage(' fr '), 'fr');
});

test('videoLanguageOptions keeps unknown stored codes as one extra option', () => {
  assert.deepEqual(videoLanguageOptions(null), VIDEO_LANGUAGES);
  assert.deepEqual(videoLanguageOptions(''), VIDEO_LANGUAGES);
  assert.deepEqual(videoLanguageOptions('pt'), VIDEO_LANGUAGES);
  assert.deepEqual(videoLanguageOptions('en'), VIDEO_LANGUAGES);
  assert.deepEqual(videoLanguageOptions('   '), VIDEO_LANGUAGES);

  const withJa = videoLanguageOptions('ja');
  assert.equal(withJa.length, VIDEO_LANGUAGES.length + 1);
  assert.deepEqual(withJa.at(-1), { code: 'ja', label: 'ja' });

  const withTrimmed = videoLanguageOptions(' ko ');
  assert.deepEqual(withTrimmed.at(-1), { code: 'ko', label: 'ko' });

  // Original constant must not be mutated.
  assert.equal(VIDEO_LANGUAGES.length, 7);
});

test('buildVoiceOptions handles local server default, Gemini and unknown stored voice', () => {
  const list = [
    { id: 'Charon', label: 'Charon' },
    { id: 'Puck', label: 'Puck' },
  ];

  // Local server: "Automática" first, unknown stored voice preserved.
  assert.deepEqual(buildVoiceOptions(list, '', 'Automática'), [
    { id: '', label: 'Automática' },
    { id: 'Charon', label: 'Charon' },
    { id: 'Puck', label: 'Puck' },
  ]);
  assert.deepEqual(buildVoiceOptions(list, 'custom-voice', 'Automática'), [
    { id: '', label: 'Automática' },
    { id: 'custom-voice', label: 'custom-voice' },
    { id: 'Charon', label: 'Charon' },
    { id: 'Puck', label: 'Puck' },
  ]);
  assert.deepEqual(buildVoiceOptions(list, 'Charon', 'Automática'), [
    { id: '', label: 'Automática' },
    { id: 'Charon', label: 'Charon' },
    { id: 'Puck', label: 'Puck' },
  ]);

  // Gemini: no empty option, keeps stored voice if missing.
  assert.deepEqual(buildVoiceOptions(list, 'Charon'), list);
  assert.deepEqual(buildVoiceOptions(list, 'Kore'), [{ id: 'Kore', label: 'Kore' }, ...list]);
  assert.deepEqual(buildVoiceOptions([], 'Kore'), [{ id: 'Kore', label: 'Kore' }]);
  assert.deepEqual(buildVoiceOptions([], '', 'Automática'), [{ id: '', label: 'Automática' }]);
});

test('shouldUseVoiceInput falls back to text input on error or empty loaded list', () => {
  const list = [{ id: 'v1', label: 'Voice 1' }];
  assert.equal(shouldUseVoiceInput(true, false, '', []), false);
  assert.equal(shouldUseVoiceInput(true, true, 'boom', []), false);
  assert.equal(shouldUseVoiceInput(false, false, '', []), false);
  assert.equal(shouldUseVoiceInput(false, true, '', []), true);
  assert.equal(shouldUseVoiceInput(false, true, '', list), false);
  assert.equal(shouldUseVoiceInput(false, false, 'offline', list), true);
  assert.equal(shouldUseVoiceInput(false, true, 'offline', list), true);
});

test('voiceForEngine and shouldClearVoiceOnLanguageChange match backend', () => {
  const s = defaultSettings();
  assert.equal(voiceForEngine(s, 'gemini'), 'Charon');
  assert.equal(voiceForEngine(s, 'server'), '');
  assert.equal(voiceForEngine({ ...s, tts_voice: 'pf_dora' }, 'server'), 'pf_dora');
  assert.equal(shouldClearVoiceOnLanguageChange('server'), true);
  assert.equal(shouldClearVoiceOnLanguageChange('gemini'), false);
});

test('voiceSampleUrl joins base URL and cache file cleanly', () => {
  assert.equal(voiceSampleUrl('http://127.0.0.1:9000', 'sample.wav'), 'http://127.0.0.1:9000/cache/sample.wav');
  assert.equal(voiceSampleUrl('http://127.0.0.1:9000/', 'sample.wav'), 'http://127.0.0.1:9000/cache/sample.wav');
});
