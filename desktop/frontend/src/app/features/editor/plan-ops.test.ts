import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { CaptionBlock, Framing, Sentence, Translation } from '../../core/models/plan.models';
import {
  blocksInClip,
  copyTranslation,
  cropBox,
  cutsDuration,
  dubDrift,
  editSentence,
  emptyTranslation,
  framePosition,
  gradePreview,
  keepFinished,
  keepManual,
  mergeTranslation,
  mergeWithNext,
  moveBlock,
  nextPlayable,
  outgrewFraming,
  patchTranslation,
  placeFrame,
  removeRange,
  resizeBlock,
  restoreGap,
  sentenceStatus,
  snap,
  splitBlock,
  toOutput,
  trimEnd,
  trimStart,
  withVoice,
} from './plan-ops.ts';

const cuts = [
  { start: 10, end: 20 },
  { start: 25, end: 30 },
];
const block = (id: string, ...words: [string, number, number][]): CaptionBlock => ({
  id,
  hidden: false,
  words: words.map(([text, t0, t1]) => ({ text, t0, t1 })),
});
const follow: Framing = {
  mode: 'follow',
  x: 0.5,
  y: 0.5,
  zoom: 1,
  dynamic_zoom: null,
  keyframes: [
    { t: 10, x: 0.2, y: 0.5, origin: 'auto' },
    { t: 20, x: 0.6, y: 0.5, origin: 'auto' },
  ],
};

test('time mapping skips removed parts', () => {
  assert.equal(cutsDuration(cuts), 15);
  assert.equal(toOutput(cuts, 12), 2);
  assert.equal(toOutput(cuts, 22), 10);
  assert.equal(toOutput(cuts, 26), 11);
  assert.equal(nextPlayable(cuts, 5), 10);
  assert.equal(nextPlayable(cuts, 20), 25);
  assert.equal(nextPlayable(cuts, 30), null);
});

test('removing and restoring a part', () => {
  assert.deepEqual(removeRange([{ start: 0, end: 10 }], 4, 6), [
    { start: 0, end: 4 },
    { start: 6, end: 10 },
  ]);
  assert.deepEqual(removeRange(cuts, 0, 99), cuts);
  assert.deepEqual(restoreGap(cuts, 0), [{ start: 10, end: 30 }]);
  assert.deepEqual(restoreGap(cuts, 1), cuts);
});

test('trimming can extend, shorten and drop whole parts', () => {
  assert.deepEqual(trimStart(cuts, 8)[0], { start: 8, end: 20 });
  assert.deepEqual(trimStart(cuts, 12)[0], { start: 12, end: 20 });
  assert.deepEqual(trimStart(cuts, 22), [{ start: 25, end: 30 }]);
  assert.deepEqual(trimEnd(cuts, 40, 35)[1], { start: 25, end: 35 });
  assert.deepEqual(trimEnd(cuts, 22, 100), [{ start: 10, end: 20 }]);
  assert.deepEqual(trimEnd(cuts, 0, 100), [{ start: 10, end: 11 }]);
});

test('snap only within reach', () => {
  assert.equal(snap(5.1, [5, 6], 0.2), 5);
  assert.equal(snap(5.5, [5, 6], 0.2), 5.5);
});

test('framing: interpolation, manual keyframes and crop limits', () => {
  assert.ok(Math.abs(framePosition(follow, 15).x - 0.4) < 1e-9);
  const placed = placeFrame(follow, 10.5, 0.9, 0.5);
  assert.deepEqual(
    placed.keyframes.map((k) => [k.t, k.origin]),
    [
      [10.5, 'manual'],
      [20, 'auto'],
    ]
  );
  assert.equal(placeFrame({ ...follow, mode: 'fixed' }, 0, 2, 0).x, 1);
  const size = { width: 1920, height: 1080 };
  const box = cropBox(placed, 10.5, size, { width: 1080, height: 1920 });
  assert.equal(Math.round(box.w), 608);
  assert.ok(box.x + box.w <= 1920);
  assert.equal(Math.round(cropBox({ ...follow, zoom: 2 }, 10, size, { width: 1080, height: 1920 }).w), 304);
});

test('caption blocks: move, resize, split and merge', () => {
  const blocks = [block('a', ['um', 1, 2]), block('b', ['dois', 3, 4], ['três', 4, 5]), block('c', ['fim', 6, 7])];
  assert.equal(moveBlock(blocks, 'b', 0.5)[1].words[0].t0, 3.5);
  assert.deepEqual(moveBlock(blocks, 'b', 0.5)[2], blocks[2]);
  // Neighbours in the way shrink, but never disappear.
  const pushed = moveBlock(blocks, 'b', -9);
  assert.deepEqual([pushed[0].words[0].t1, pushed[1].words[0].t0], [1.08, 1.08]);
  assert.deepEqual(resizeBlock(blocks, 'b', 'end', 6.5)[2].words[0], { text: 'fim', t0: 6.5, t1: 7 });
  assert.deepEqual(resizeBlock(blocks, 'b', 'end', 6)[1].words, [
    { text: 'dois', t0: 3, t1: 4.5 },
    { text: 'três', t0: 4.5, t1: 6 },
  ]);
  const split = splitBlock(blocks, 'b', 'n');
  assert.deepEqual(split.map((b) => b.id), ['a', 'b', 'n', 'c']);
  assert.deepEqual(mergeWithNext(split, 'b')[1], blocks[1]);
  assert.deepEqual(splitBlock(blocks, 'a', 'n'), blocks);
  assert.deepEqual(blocksInClip(blocks, [{ start: 0, end: 2.5 }]).map((b) => b.id), ['a']);
});

test('neutral grade leaves colors alone', () => {
  const neutral = {
    preset: 'none',
    brightness: 0,
    contrast: 1,
    saturation: 1,
    gamma: 1,
    sharpness: 0,
    warmth: 0,
    denoise: false,
    protect_highlights: false,
  };
  const values = gradePreview(neutral).r.split(' ').map(Number);
  assert.ok(values.every((v, i) => Math.abs(v - i / 32) < 1e-3));
});

test('a longer clip gets new automatic framing without losing manual positions', () => {
  const key = (t: number, x: number, origin: 'auto' | 'manual' = 'auto') => ({ t, x, y: 0.5, origin });
  const base: Framing = { mode: 'follow', x: 0.5, y: 0.5, zoom: 1.5, dynamic_zoom: false, keyframes: [key(5, 0.2), key(12, 0.9, 'manual'), key(33, 0.4)] };
  assert.equal(outgrewFraming(base, cuts), false);
  assert.equal(outgrewFraming(base, [{ start: 10, end: 40 }]), true);
  assert.equal(outgrewFraming({ ...base, mode: 'fixed' }, [{ start: 10, end: 40 }]), false);
  const auto: Framing = { ...base, zoom: 1, dynamic_zoom: null, keyframes: [key(5, 0.3), key(12.5, 0.3), key(43, 0.6)] };
  const kept = keepManual(auto, base);
  assert.deepEqual(kept.keyframes.map((k) => [k.t, k.origin]), [[5, 'auto'], [12, 'manual'], [43, 'auto']]);
  assert.deepEqual([kept.zoom, kept.dynamic_zoom], [1.5, false]);
});

const sentence = (over: Partial<Sentence> = {}): Sentence => ({
  id: 's1',
  start: 1,
  end: 3,
  source: 'Hello world',
  text: 'Olá mundo',
  translated_from: 'Hello world',
  edited: false,
  shortened: 0,
  audio: 's1.wav',
  duration: 1.8,
  words: [{ t0: 0, t1: 0.5, text: 'Olá' }],
  ...over,
});

const translation = (over: Partial<Translation> = {}): Translation => ({
  language: 'pt-BR',
  captions: false,
  audio: false,
  engine: '',
  voice: '',
  original_db: null,
  sentences: [],
  title: '',
  description: '',
  hashtags: [],
  ...over,
});

test('mergeTranslation keeps user choices and edited sentences, takes the rest from done', () => {
  const current = translation({
    captions: true,
    audio: false,
    engine: 'gemini',
    voice: 'Kore',
    original_db: null,
    title: 'Meu título',
    description: 'Minha desc',
    hashtags: ['#fe'],
    sentences: [
      sentence({ id: 's1', start: 1, text: 'Editada', edited: true, audio: 'old1.wav', duration: 1.2 }),
      sentence({ id: 's2', start: 4, text: 'Mesmo texto', edited: true, audio: 'old2.wav' }),
      sentence({ id: 'extra', start: 2.5, text: 'Só local', edited: true, audio: 'extra.wav' }),
    ],
  });
  const done = translation({
    captions: false,
    audio: true,
    engine: 'gemini',
    voice: 'Charon',
    original_db: -12,
    title: 'Título IA',
    description: 'Desc IA',
    hashtags: ['#ia'],
    sentences: [
      sentence({ id: 's1', start: 1, text: 'Do servidor', audio: 'd1.wav' }),
      sentence({ id: 's2', start: 4, text: 'Mesmo texto', audio: 'd2.wav', duration: 2.0 }),
      sentence({ id: 's3', start: 6, text: 'Nova', audio: 'd3.wav', duration: 1.5 }),
    ],
  });

  const merged = mergeTranslation(current, done);
  assert.equal(merged.captions, true);
  assert.equal(merged.audio, false);
  assert.equal(merged.original_db, null);
  assert.equal(merged.engine, 'gemini');
  assert.equal(merged.voice, 'Kore');
  assert.equal(merged.title, 'Meu título');
  assert.equal(merged.description, 'Minha desc');
  assert.deepEqual(merged.hashtags, ['#fe']);
  assert.deepEqual(
    merged.sentences.map((s) => s.id),
    ['s1', 'extra', 's2', 's3']
  );
  // Edited sentence with different text stays as it is in current (keeps its own audio).
  assert.equal(merged.sentences[0].text, 'Editada');
  assert.equal(merged.sentences[0].audio, 'old1.wav');
  // Current edited sentence missing from done is kept in start order.
  assert.equal(merged.sentences[1].id, 'extra');
  assert.equal(merged.sentences[1].audio, 'extra.wav');
  // Resulting voice (Kore) differs from done (Charon): audio from done is cleared.
  assert.equal(merged.sentences[2].audio, '');
  assert.equal(merged.sentences[2].duration, 0);
  assert.deepEqual(merged.sentences[2].words, []);
  assert.equal(merged.sentences[3].audio, '');
  assert.equal(merged.sentences[3].duration, 0);
  assert.deepEqual(merged.sentences[3].words, []);

  // Different language returns current unchanged.
  assert.equal(mergeTranslation(current, { ...done, language: 'en' }), current);

  // Empty engine/voice/title fall back to done and keep done's audio when voice matches.
  const blank = translation({ original_db: -6, title: '   ' });
  const filled = mergeTranslation(blank, done);
  assert.equal(filled.engine, 'gemini');
  assert.equal(filled.voice, 'Charon');
  assert.equal(filled.original_db, -6);
  assert.equal(filled.title, 'Título IA');
  assert.equal(filled.description, 'Desc IA');
  assert.deepEqual(filled.hashtags, ['#ia']);
  assert.equal(filled.sentences[0].audio, 'd1.wav');
});

test('undoing a change made while translating keeps what the engine finished', () => {
  const now = translation({ captions: true, audio: true, engine: 'server', voice: 'pm_alex', title: 'T', sentences: [sentence(), sentence({ id: 's2' })] });
  const before = translation({ captions: true });
  const undone = keepFinished(before, now);
  assert.deepEqual([undone.audio, undone.title, undone.voice], [false, 'T', 'pm_alex']);
  assert.deepEqual(undone.sentences, now.sentences);
  // Undoing a text edit still brings back the old text and its voice.
  const old = { ...now, sentences: [sentence({ text: 'Antes', audio: 'antes.wav' }), sentence({ id: 's2', audio: '' })] };
  assert.deepEqual(keepFinished(old, now).sentences.map((s) => [s.text, s.audio]), [['Antes', 'antes.wav'], ['Olá mundo', 's1.wav']]);
  // Another voice: the text stays, its audio has to be made again.
  assert.deepEqual(keepFinished({ ...before, engine: 'server', voice: 'pf_dora' }, now).sentences.map((s) => [s.text, s.audio]), [['Olá mundo', ''], ['Olá mundo', '']]);
  assert.equal(keepFinished(translation({ language: 'es' }), now).sentences.length, 0);
});

test('a cleared sentence takes the new automatic translation', () => {
  const current = translation({ sentences: editSentence([sentence()], 's1', '') });
  assert.equal(mergeTranslation(current, translation({ sentences: [sentence({ text: 'De novo' })] })).sentences[0].text, 'De novo');
});

test('editSentence marks only the changed sentence and clears its audio', () => {
  const list = [sentence({ id: 'a' }), sentence({ id: 'b', audio: 'b.wav' })];
  assert.equal(editSentence(list, 'a', 'Olá mundo'), list);
  assert.equal(editSentence(list, 'missing', 'x'), list);
  const edited = editSentence(list, 'a', 'Novo texto');
  assert.equal(edited[0].text, 'Novo texto');
  assert.equal(edited[0].edited, true);
  assert.equal(edited[0].audio, '');
  assert.equal(edited[0].duration, 0);
  assert.deepEqual(edited[0].words, []);
  assert.equal(edited[1], list[1]);
});

test('withVoice clears all audio and returns same object when unchanged', () => {
  const t = translation({ engine: 'gemini', voice: 'Charon', sentences: [sentence({ id: 'a' }), sentence({ id: 'b' })] });
  assert.equal(withVoice(t, 'gemini', 'Charon'), t);
  const changed = withVoice(t, 'server', 'v1');
  assert.equal(changed.engine, 'server');
  assert.equal(changed.voice, 'v1');
  assert.ok(changed.sentences.every((s) => s.audio === '' && s.duration === 0 && s.words.length === 0));
});

test('dubDrift computes expected drift', () => {
  assert.ok(Math.abs(dubDrift(2, 10, 11.5, 3.6) - 0.1) < 1e-9);
});

test('patchTranslation clears text on language change and voice on engine change', () => {
  const t = translation({
    language: 'pt-BR',
    engine: 'server',
    voice: 'br-1',
    captions: true,
    title: 'Título',
    description: 'Desc',
    hashtags: ['#a'],
    sentences: [sentence()],
  });
  const langChanged = patchTranslation(t, { language: 'en' });
  assert.equal(langChanged.language, 'en');
  assert.equal(langChanged.engine, 'server');
  assert.equal(langChanged.voice, '');
  assert.deepEqual(langChanged.sentences, []);
  assert.equal(langChanged.title, '');
  assert.equal(langChanged.description, '');
  assert.deepEqual(langChanged.hashtags, []);

  const engChanged = patchTranslation(t, { engine: 'gemini' });
  assert.equal(engChanged.engine, 'gemini');
  assert.equal(engChanged.voice, '');
  assert.equal(engChanged.sentences[0].audio, '');
  assert.equal(engChanged.title, 'Título');

  const engWithVoice = patchTranslation(t, { engine: 'gemini', voice: 'Charon' });
  assert.equal(engWithVoice.engine, 'gemini');
  assert.equal(engWithVoice.voice, 'Charon');
  assert.equal(engWithVoice.sentences[0].audio, '');
});

test('copyTranslation copies choices without sentences and respects language match', () => {
  const source = translation({
    language: 'pt-BR',
    captions: true,
    audio: true,
    engine: 'gemini',
    voice: 'Kore',
    original_db: -10,
    sentences: [sentence({ id: 'src' })],
  });
  const fromEmpty = copyTranslation(source, null);
  assert.deepEqual(fromEmpty, { ...source, sentences: [] });

  const sameLang = translation({
    language: 'pt-BR',
    engine: 'gemini',
    voice: 'Charon',
    title: 'Keep title',
    sentences: [sentence({ id: 'dst', audio: 'dst.wav' })],
  });
  const copiedSame = copyTranslation(source, sameLang);
  assert.equal(copiedSame.title, 'Keep title');
  assert.equal(copiedSame.captions, true);
  assert.equal(copiedSame.audio, true);
  assert.equal(copiedSame.original_db, -10);
  assert.equal(copiedSame.voice, 'Kore');
  assert.equal(copiedSame.sentences[0].id, 'dst');
  assert.equal(copiedSame.sentences[0].audio, '');

  const diffLang = translation({
    language: 'en',
    title: 'Old EN',
    sentences: [sentence({ id: 'en1' })],
  });
  const copiedDiff = copyTranslation(source, diffLang);
  assert.equal(copiedDiff.language, 'pt-BR');
  assert.equal(copiedDiff.title, '');
  assert.deepEqual(copiedDiff.sentences, []);
  assert.equal(copiedDiff.voice, 'Kore');

  assert.deepEqual(emptyTranslation('es'), {
    language: 'es',
    captions: false,
    audio: false,
    engine: '',
    voice: '',
    original_db: null,
    sentences: [],
    title: '',
    description: '',
    hashtags: [],
  });
});

test('sentenceStatus follows first-match priority and audio flag rules', () => {
  const ready = { state: 'ready' as const, speed: 1, flag: '' };
  const outdated = { state: 'outdated' as const, speed: 1.2, flag: 'overflow' };
  const pending = { state: 'pending' as const, speed: 1, flag: '' };

  // Outdated + hand-edited wins over everything else
  assert.deepEqual(
    sentenceStatus(sentence({ edited: true, text: 'Editada', audio: '' }), outdated, true),
    { label: 'o original mudou', problem: true, retranslate: true }
  );
  // Outdated without hand-edit does not show "o original mudou"
  assert.deepEqual(
    sentenceStatus(sentence({ edited: false, text: 'Auto', audio: 'a.wav' }), outdated, false),
    { label: 'ok', problem: false }
  );

  // Missing text or pending state -> aguardando
  assert.deepEqual(
    sentenceStatus(sentence({ text: '   ', audio: 'a.wav' }), ready, false),
    { label: 'aguardando', problem: false }
  );
  assert.deepEqual(
    sentenceStatus(sentence({ text: 'Texto', audio: 'a.wav' }), pending, false),
    { label: 'aguardando', problem: false }
  );
  assert.deepEqual(
    sentenceStatus(sentence({ text: 'Texto', audio: 'a.wav' }), undefined, false),
    { label: 'aguardando', problem: false }
  );

  // Audio on without audio file -> aguardando
  assert.deepEqual(
    sentenceStatus(sentence({ audio: '' }), ready, true),
    { label: 'aguardando', problem: false }
  );
  assert.deepEqual(
    sentenceStatus(sentence({ audio: '' }), ready, false),
    { label: 'ok', problem: false }
  );

  // Overflow flag -> problem
  assert.deepEqual(
    sentenceStatus(sentence(), { state: 'ready', speed: 1.3, flag: 'overflow' }, true),
    { label: 'não cabe: encurte', problem: true }
  );
  // Late flag wins over speed
  assert.deepEqual(
    sentenceStatus(sentence(), { state: 'ready', speed: 1.2, flag: 'late' }, true),
    { label: 'atrasa a próxima', problem: false }
  );
  // Speed > 1.005 uses comma and two decimals
  assert.deepEqual(
    sentenceStatus(sentence(), { state: 'ready', speed: 1.12, flag: 'fast' }, true),
    { label: 'acelerada 1,12x', problem: false }
  );
  assert.deepEqual(
    sentenceStatus(sentence(), { state: 'ready', speed: 1.005, flag: '' }, true),
    { label: 'ok', problem: false }
  );
  assert.deepEqual(
    sentenceStatus(sentence(), { state: 'ready', speed: 1.006, flag: '' }, true),
    { label: 'acelerada 1,01x', problem: false }
  );

  // Speed and flags ignored when audio is off
  assert.deepEqual(
    sentenceStatus(sentence(), { state: 'ready', speed: 1.3, flag: 'overflow' }, false),
    { label: 'ok', problem: false }
  );
  assert.deepEqual(
    sentenceStatus(sentence(), { state: 'ready', speed: 1.2, flag: 'late' }, false),
    { label: 'ok', problem: false }
  );
});
