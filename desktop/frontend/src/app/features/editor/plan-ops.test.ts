import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { CaptionBlock, Framing, Sentence, Translation } from '../../core/models/plan.models';
import {
  blocksInClip,
  captionsOutdated,
  copyTranslation,
  cropBox,
  cutsDuration,
  dubDrift,
  editSentence,
  emptyTranslation,
  framePosition,
  gradePreview,
  joinSentence,
  keepFinished,
  keepManual,
  latestTexts,
  mergeTranslation,
  mergeWithNext,
  moveBlock,
  moveGap,
  moveSentence,
  nextPlayable,
  outgrewFraming,
  patchTranslation,
  placeFrame,
  removeRange,
  resizeBlock,
  restoreGap,
  sentenceBlocks,
  sentenceStatus,
  sentenceWords,
  snap,
  splitBlock,
  splitSentence,
  splitText,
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
  assert.deepEqual(fromEmpty, { ...source, sentences: [], breaks: [], timings: [] });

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
    breaks: [],
    timings: [],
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

const spoken = [
  block('a', ['And', 0, 0.3], ['I', 0.3, 0.5], ['tell', 0.5, 0.8], ['you,', 0.8, 1.2]),
  block('b', ['God', 1.4, 1.8], ['is', 1.8, 2], ['love.', 2, 2.6], ['Amen.', 3, 3.5]),
];
const speech = { cuts: [{ start: 0, end: 5 }], captions: spoken };
const whole = sentence({
  id: 'w', start: 0, end: 2.6, source: 'And I tell you, God is love.', translated_from: 'And I tell you, God is love.',
  text: 'E eu digo a vocês: Deus é amor.',
});
const ids = (): (() => string) => {
  let n = 0;
  return () => `n${++n}`;
};

test('a translated text is split at its line break or near the end of a phrase', () => {
  assert.deepEqual(splitText('E eu digo:\n\n Deus é  amor.', 0.9), ['E eu digo:', 'Deus é amor.']);
  assert.deepEqual(splitText('E eu digo a vocês: Deus é amor.', 0.5), ['E eu digo a vocês:', 'Deus é amor.']);
  assert.deepEqual(splitText('um dois três quatro', 0.4), ['um dois', 'três quatro']);
  assert.deepEqual(splitText('Amém', 0.5), ['Amém', '']);
  assert.deepEqual(splitText('', 0.5), ['', '']);
});

test('sentence words leave out other sentences and removed words', () => {
  assert.deepEqual(sentenceWords(speech, whole).map((w) => w.text), ['And', 'I', 'tell', 'you,', 'God', 'is', 'love.']);
  const cut = { ...speech, cuts: [{ start: 0, end: 0.8 }, { start: 1.8, end: 5 }] };
  assert.deepEqual(sentenceWords(cut, whole).map((w) => w.text), ['And', 'I', 'tell', 'is', 'love.']);
});

test('splitting and joining a sentence keeps its translation', () => {
  const t = translation({ captions: true, sentences: [whole] });
  const split = splitSentence(t, t.sentences, 'w', sentenceWords(speech, whole), 4, ids());
  assert.deepEqual(
    split.sentences.map((s) => [s.id, s.source, s.text, s.start, s.end, s.audio, s.translated_from === s.source]),
    [
      ['n1', 'And I tell you,', 'E eu digo a vocês:', 0, 1.2, '', true],
      ['n2', 'God is love.', 'Deus é amor.', 1.4, 2.6, '', true],
    ]
  );
  assert.deepEqual(split.breaks, [{ at: 1.4, split: true }]);
  const joined = joinSentence(split, split.sentences, 'n1', ids());
  assert.deepEqual([joined.sentences.length, joined.sentences[0].source, joined.sentences[0].text], [1, whole.source, whole.text]);
  assert.equal(joined.sentences[0].translated_from, whole.source);
  assert.deepEqual(joined.breaks, [{ at: 1.4, split: false }]);
  assert.equal(joinSentence(joined, joined.sentences, 'n1', ids()), joined);
  assert.equal(splitSentence(t, t.sentences, 'w', sentenceWords(speech, whole), 0, ids()), t);
});

test('joining with an untranslated sentence asks for a new translation', () => {
  const list = [whole, sentence({ id: 'x', start: 3, end: 3.5, source: 'Amen.', text: '', translated_from: '' })];
  const [s] = joinSentence(translation({ sentences: list }), list, 'w', ids()).sentences;
  assert.deepEqual([s.text, s.translated_from, s.edited, s.end], ['', '', false, 3.5]);
});

test('a translation finishing after a split or join does not bring the old sentences back', () => {
  const other = sentence({ id: 'x', start: 3, end: 3.5, source: 'Amen.', text: '', translated_from: '' });
  const before = translation({ captions: true, sentences: [whole, other] });
  const current = splitSentence(before, before.sentences, 'w', sentenceWords(speech, whole), 4, ids());
  const done = { ...before, sentences: [whole, { ...other, text: 'Amém.' }] };
  const merged = mergeTranslation(current, done);
  assert.deepEqual(merged.sentences.map((s) => [s.id, s.text]), [['n1', 'E eu digo a vocês:'], ['n2', 'Deus é amor.'], ['x', 'Amém.']]);
  assert.deepEqual(merged.breaks, current.breaks);
  assert.deepEqual(keepFinished(before, merged).sentences.map((s) => s.id), ['w', 'x']);
});

test('a text typed just before joining is not lost', () => {
  const list = [whole, sentence({ id: 'x', start: 3, end: 3.5 })];
  const t = translation({ sentences: editSentence(list, 'w', 'Texto novo.') });
  assert.deepEqual(latestTexts(list, t).map((s) => s.text), ['Texto novo.', 'Olá mundo']);
  assert.equal(joinSentence(t, latestTexts(list, t), 'w', ids()).sentences[0].text, 'Texto novo. Olá mundo');
});

test('dragging a sentence changes its time and keeps its words', () => {
  const list = [
    sentence({ id: 'a', start: 0, end: 1.2, text: 'E eu digo a vocês:' }),
    sentence({ id: 'b', start: 1.4, end: 2.6, text: '' }),
  ];
  const t = translation({ captions: true, sentences: list });
  const clip = [{ start: 0, end: 5 }];
  assert.deepEqual(sentenceBlocks(list).map((b) => [b.id, b.words.length, b.hidden]), [['a', 5, false], ['b', 2, true]]);

  const later = moveSentence(t, list, 'b', 'move', 1, clip);
  assert.deepEqual(later.timings, [{ at: 1.4, start: 2.4, end: 3.6 }]);
  assert.deepEqual([later.sentences[0], later.sentences[1].spoken_start, later.sentences[1].audio], [list[0], 1.4, 's1.wav']);
  // Never outside the clip, and dragging again replaces the mark.
  const far = moveSentence(later, later.sentences, 'b', 'move', 99, clip);
  assert.deepEqual(far.timings, [{ at: 1.4, start: 3.8, end: 5 }]);
  // The end of one pushes the start of the next.
  const longer = moveSentence(t, list, 'a', 'end', 1.8, clip);
  assert.deepEqual(longer.sentences.map((s) => [s.start, s.end]), [[0, 1.8], [1.8, 2.6]]);
  assert.equal(longer.timings?.length, 2);
});

test('a moved sentence can still be split and joined', () => {
  const base = translation({ captions: true, sentences: [whole] });
  const moved = moveSentence(base, [whole], 'w', 'move', 2, speech.cuts);
  const words = sentenceWords(speech, moved.sentences[0]);
  assert.equal(words.length, 7);
  const split = splitSentence(moved, moved.sentences, 'w', words, 4, ids());
  assert.deepEqual(split.sentences.map((s) => [s.start, s.end, s.spoken_start, s.spoken_end]), [[2, 3.2, 0, 1.2], [3.4, 4.6, 1.4, 2.6]]);
  assert.deepEqual(split.breaks, [{ at: 1.4, split: true }]);
  assert.deepEqual(split.timings, [{ at: 0, start: 2, end: 3.2 }, { at: 1.4, start: 3.4, end: 4.6 }]);
  const joined = joinSentence(split, split.sentences, 'n1', ids());
  assert.deepEqual([joined.sentences[0].start, joined.sentences[0].end, joined.breaks], [2, 4.6, [{ at: 1.4, split: false }]]);
  assert.deepEqual(joined.timings?.find((x) => x.at === 0), { at: 0, start: 2, end: 4.6 });
});

test('captions are regrouped when what decides the line changes, never undoing manual work', () => {
  const style = { max_words: 5, size: 0.09, font: null, uppercase: true };
  const fit = { size: 0.09, font: null, uppercase: true, width: 1080, height: 1920 };
  const plan = { captions_max_words: 5, captions_edited: false, captions_fit: fit };
  const check = (p: object, s: object = {}): boolean =>
    captionsOutdated({ ...plan, ...p } as never, { ...style, ...s } as never, { width: 1080, height: 1920 });
  assert.equal(check({}), false);
  assert.equal(check({}, { size: 0.05 }), true);
  assert.equal(check({ captions_fit: undefined }), true);
  assert.equal(check({ captions_edited: true }, { size: 0.05 }), false);
  assert.equal(check({ captions_edited: true }, { max_words: 2 }), true);
});

test('the limits of what was removed move to the millisecond', () => {
  const cuts = [{ start: 0, end: 4 }, { start: 4.35, end: 10 }];
  assert.deepEqual(moveGap(cuts, 0, 'start', 4.1234), [{ start: 0, end: 4.123 }, { start: 4.35, end: 10 }]);
  assert.deepEqual(moveGap(cuts, 0, 'end', 4.001), [{ start: 0, end: 4 }, { start: 4.001, end: 10 }]);
  assert.equal(moveGap(cuts, 0, 'end', 3)[1].start, 4.001); // never closes or crosses by accident
  assert.equal(moveGap(cuts, 0, 'start', -1)[0].end, 0.04);
  assert.equal(moveGap(cuts, 5, 'start', 1), cuts);
});

test('a few milliseconds can be removed', () => {
  assert.deepEqual(removeRange([{ start: 0, end: 10 }], 4, 4.005), [{ start: 0, end: 4 }, { start: 4.005, end: 10 }]);
});
