import type {
  CaptionBlock,
  CaptionWord,
  Cut,
  EditPlan,
  Framing,
  Keyframe,
  PlanWarning,
  Sentence,
  SentenceBreak,
  SentenceTiming,
  Translation,
} from '../../core/models/plan.models';
import type { SubtitleStyle, VideoGrade } from '../../core/models/studio.models';

/** Shorter leftovers, about one frame, are dropped. Same value in the engine. */
export const MIN_CUT = 0.04;
/** Smallest stretch that can be removed. */
export const MIN_GAP = 0.001;
/** Shortest clip that dragging the edges can produce. */
export const MIN_CLIP = 1;
export const DYNAMIC_ZOOM = 0.06;
export const MAX_ZOOM = 3;
/** A manual position replaces the automatic ones this close to it. */
const MANUAL_REACH = 1;

export const clamp = (v: number, lo: number, hi: number): number => Math.min(Math.max(v, lo), hi);
export const ms = (v: number): number => Math.round(v * 1000) / 1000;

// --- Cuts -------------------------------------------------------------------------------------

export function cutsDuration(cuts: Cut[]): number {
  return cuts.reduce((sum, c) => sum + c.end - c.start, 0);
}

export function clipStart(cuts: Cut[]): number {
  return cuts[0].start;
}

export function clipEnd(cuts: Cut[]): number {
  return cuts[cuts.length - 1].end;
}

/** Output time of a source time; removed moments map to the join. */
export function toOutput(cuts: Cut[], t: number): number {
  let out = 0;
  for (const c of cuts) {
    if (t < c.start) return out;
    if (t <= c.end) return out + t - c.start;
    out += c.end - c.start;
  }
  return out;
}

/** Closest moment at or after `t` that is part of the clip, or null past the end. */
export function nextPlayable(cuts: Cut[], t: number): number | null {
  for (const c of cuts) {
    if (t < c.start) return c.start;
    if (t < c.end) return t;
  }
  return null;
}

/** Take [start, end] out of the clip. Returns the same array if nothing would remain. */
export function removeRange(cuts: Cut[], start: number, end: number): Cut[] {
  const out: Cut[] = [];
  for (const c of cuts) {
    if (end <= c.start || start >= c.end) {
      out.push({ ...c });
      continue;
    }
    out.push({ start: c.start, end: ms(Math.min(c.end, start)) });
    out.push({ start: ms(Math.max(c.start, end)), end: c.end });
  }
  const kept = out.filter((c) => c.end - c.start >= MIN_CUT);
  return kept.length ? kept : cuts;
}

/** Bring back what was removed between cut `index` and the next one. */
export function restoreGap(cuts: Cut[], index: number): Cut[] {
  if (index < 0 || index >= cuts.length - 1) return cuts;
  return [
    ...cuts.slice(0, index),
    { start: cuts[index].start, end: cuts[index + 1].end },
    ...cuts.slice(index + 2),
  ];
}

/** Move one side of what was removed after cut `index`. */
export function moveGap(cuts: Cut[], index: number, side: 'start' | 'end', t: number): Cut[] {
  const before = cuts[index];
  const after = cuts[index + 1];
  if (!before || !after) return cuts;
  const out = cuts.map((c) => ({ ...c }));
  if (side === 'start') out[index].end = ms(clamp(t, before.start + MIN_CUT, after.start - MIN_GAP));
  else out[index + 1].start = ms(clamp(t, before.end + MIN_GAP, after.end - MIN_CUT));
  return out;
}

/** Warnings about moments that are still in the clip. */
export function openWarnings(plan: EditPlan): PlanWarning[] {
  return plan.warnings.filter((w) => plan.cuts.some((c) => w.end > c.start + 0.1 && w.start < c.end - 0.1));
}

export function trimStart(cuts: Cut[], t: number): Cut[] {
  const start = ms(clamp(t, 0, clipEnd(cuts) - MIN_CLIP));
  const kept = cuts.filter((c) => c.end - start >= MIN_CUT);
  if (!kept.length) return cuts;
  return [{ start: start < cuts[0].start ? start : Math.max(start, kept[0].start), end: kept[0].end }, ...kept.slice(1)];
}

export function trimEnd(cuts: Cut[], t: number, duration: number): Cut[] {
  const end = ms(clamp(t, clipStart(cuts) + MIN_CLIP, duration || Infinity));
  const kept = cuts.filter((c) => end - c.start >= MIN_CUT);
  if (!kept.length) return cuts;
  const last = kept[kept.length - 1];
  return [...kept.slice(0, -1), { start: last.start, end: end > clipEnd(cuts) ? end : Math.min(end, last.end) }];
}

/** Snap to the nearest target within `reach` seconds. */
export function snap(t: number, targets: number[], reach: number): number {
  let best = t;
  let distance = reach;
  for (const target of targets) {
    const d = Math.abs(target - t);
    if (d < distance) {
      distance = d;
      best = target;
    }
  }
  return best;
}

// --- Framing ----------------------------------------------------------------------------------

export function framePosition(framing: Framing, t: number): { x: number; y: number } {
  const kfs = framing.keyframes;
  if (framing.mode === 'fixed' || !kfs.length) return { x: framing.x, y: framing.y };
  if (t <= kfs[0].t) return { x: kfs[0].x, y: kfs[0].y };
  for (let i = 1; i < kfs.length; i++) {
    const a = kfs[i - 1];
    const b = kfs[i];
    if (t <= b.t) {
      const p = (t - a.t) / Math.max(1e-6, b.t - a.t);
      return { x: a.x + (b.x - a.x) * p, y: a.y + (b.y - a.y) * p };
    }
  }
  const last = kfs[kfs.length - 1];
  return { x: last.x, y: last.y };
}

/** Put the frame at (x, y) at time `t`: the whole clip when fixed, a manual keyframe when following. */
export function placeFrame(framing: Framing, t: number, x: number, y: number): Framing {
  const point = { x: clamp(x, 0, 1), y: clamp(y, 0, 1) };
  if (framing.mode === 'fixed') return { ...framing, ...point };
  const near = (k: Keyframe): boolean =>
    k.origin === 'manual' ? Math.abs(k.t - t) < 0.15 : Math.abs(k.t - t) < MANUAL_REACH;
  const keyframes: Keyframe[] = [
    ...framing.keyframes.filter((k) => !near(k)),
    { t: ms(t), ...point, origin: 'manual' as const },
  ].sort((a, b) => a.t - b.t);
  return { ...framing, keyframes };
}

/** New automatic framing that still respects the positions placed by hand. */
export function keepManual(auto: Framing, old: Framing): Framing {
  const manual = old.keyframes.filter((k) => k.origin === 'manual');
  const keyframes = [
    ...auto.keyframes.filter((k) => manual.every((m) => Math.abs(m.t - k.t) >= MANUAL_REACH)),
    ...manual,
  ].sort((a, b) => a.t - b.t);
  return { ...auto, keyframes, zoom: old.zoom, dynamic_zoom: old.dynamic_zoom };
}

/** The clip grew past the part of the video where the speaker was already located. */
export function outgrewFraming(framing: Framing, cuts: Cut[]): boolean {
  const kfs = framing.keyframes;
  if (framing.mode === 'fixed' || !kfs.length) return false;
  return clipStart(cuts) < kfs[0].t - 0.5 || clipEnd(cuts) > kfs[kfs.length - 1].t + 0.5;
}

export interface CropBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Region of the source shown at time `t`, in source pixels. Same math as the renderer. */
export function cropBox(
  framing: Framing,
  t: number,
  source: { width: number; height: number },
  target: { width: number; height: number }
): CropBox {
  const ratio = target.width / target.height;
  const wide = source.width / source.height > ratio;
  const baseW = wide ? source.height * ratio : source.width;
  const baseH = wide ? source.height : source.width / ratio;
  const zoom = Math.max(1, framing.zoom);
  const w = baseW / zoom;
  const h = baseH / zoom;
  const { x, y } = framePosition(framing, t);
  return {
    x: clamp(x * source.width - w / 2, 0, source.width - w),
    y: clamp(y * source.height - h / 2, 0, source.height - h),
    w,
    h,
  };
}

// --- Captions ---------------------------------------------------------------------------------

export const blockStart = (b: CaptionBlock): number => b.words[0].t0;
export const blockEnd = (b: CaptionBlock): number => b.words[b.words.length - 1].t1;
export const blockText = (b: CaptionBlock): string => b.words.map((w) => w.text).join(' ');

export function blocksInClip(blocks: CaptionBlock[], cuts: Cut[]): CaptionBlock[] {
  return blocks.filter((b) => cuts.some((c) => blockEnd(b) > c.start + 0.05 && blockStart(b) < c.end - 0.05));
}

const MIN_WORD = 0.08;
const minLength = (b: CaptionBlock): number => MIN_WORD * b.words.length;

/** Stretch or shrink a block, words included, to [start, end]. */
function fitBlock(b: CaptionBlock, start: number, end: number): CaptionBlock {
  const from = blockStart(b);
  const scale = (end - start) / Math.max(1e-6, blockEnd(b) - from);
  const map = (t: number): number => ms(start + (t - from) * scale);
  return { ...b, words: b.words.map((w) => ({ ...w, t0: map(w.t0), t1: map(w.t1) })) };
}

/** How far a block can reach on each side: its neighbours give way until they are too short to read. */
function reach(blocks: CaptionBlock[], i: number): { lo: number; hi: number } {
  const [prev, next] = [blocks[i - 1], blocks[i + 1]];
  return {
    lo: Math.min(blockStart(blocks[i]), prev ? blockStart(prev) + minLength(prev) : 0),
    hi: Math.max(blockEnd(blocks[i]), next ? blockEnd(next) - minLength(next) : Infinity),
  };
}

function placeBlock(blocks: CaptionBlock[], index: number, start: number, end: number): CaptionBlock[] {
  return blocks.map((b, i) => {
    if (i === index) return fitBlock(b, start, end);
    if (i === index - 1 && blockEnd(b) > start) return fitBlock(b, blockStart(b), start);
    if (i === index + 1 && blockStart(b) < end) return fitBlock(b, end, blockEnd(b));
    return b;
  });
}

export function moveBlock(blocks: CaptionBlock[], id: string, delta: number): CaptionBlock[] {
  const index = blocks.findIndex((b) => b.id === id);
  if (index < 0) return blocks;
  const { lo, hi } = reach(blocks, index);
  const [from, to] = [blockStart(blocks[index]), blockEnd(blocks[index])];
  const d = clamp(delta, lo - from, hi - to);
  return placeBlock(blocks, index, from + d, to + d);
}

/** Move one edge of a block, stretching its words proportionally. */
export function resizeBlock(blocks: CaptionBlock[], id: string, edge: 'start' | 'end', t: number): CaptionBlock[] {
  const index = blocks.findIndex((b) => b.id === id);
  if (index < 0) return blocks;
  const { lo, hi } = reach(blocks, index);
  const b = blocks[index];
  const [from, to] = [blockStart(b), blockEnd(b)];
  const min = Math.min(minLength(b), to - from);
  return edge === 'start'
    ? placeBlock(blocks, index, clamp(t, lo, to - min), to)
    : placeBlock(blocks, index, from, clamp(t, from + min, hi));
}

export function splitBlock(blocks: CaptionBlock[], id: string, newId: string, at?: number): CaptionBlock[] {
  return blocks.flatMap((b) => {
    if (b.id !== id || b.words.length < 2) return [b];
    const cut = clamp(at ?? Math.ceil(b.words.length / 2), 1, b.words.length - 1);
    return [
      { ...b, words: b.words.slice(0, cut) },
      { ...b, id: newId, words: b.words.slice(cut) },
    ];
  });
}

export function mergeWithNext(blocks: CaptionBlock[], id: string): CaptionBlock[] {
  const i = blocks.findIndex((b) => b.id === id);
  if (i < 0 || i === blocks.length - 1) return blocks;
  const merged = { ...blocks[i], words: [...blocks[i].words, ...blocks[i + 1].words] };
  return [...blocks.slice(0, i), merged, ...blocks.slice(i + 2)];
}

// --- Color preview ----------------------------------------------------------------------------

const HIGHLIGHT_CURVE: [number, number][] = [
  [0, 0],
  [0.25, 0.26],
  [0.55, 0.56],
  [0.8, 0.78],
  [1, 0.95],
];

function curve(v: number): number {
  for (let i = 1; i < HIGHLIGHT_CURVE.length; i++) {
    const [x0, y0] = HIGHLIGHT_CURVE[i - 1];
    const [x1, y1] = HIGHLIGHT_CURVE[i];
    if (v <= x1) return y0 + ((v - x0) / (x1 - x0)) * (y1 - y0);
  }
  return HIGHLIGHT_CURVE[HIGHLIGHT_CURVE.length - 1][1];
}

/** SVG filter values that approximate FFmpeg's grade (curves, eq and colorbalance). */
export function gradePreview(g: VideoGrade): { r: string; g: string; b: string; saturation: number } {
  const steps = 32;
  const table = (shift: number): string =>
    Array.from({ length: steps + 1 }, (_, i) => {
      let v = i / steps;
      if (g.protect_highlights) v = curve(v);
      v = clamp((v - 0.5) * g.contrast + 0.5 + g.brightness, 0, 1);
      v = Math.pow(v, 1 / Math.max(0.1, g.gamma));
      // colorbalance acts on shadows and midtones, fading out towards the highlights
      v += shift * (1 - v) * 0.75;
      return clamp(v, 0, 1).toFixed(4);
    }).join(' ');
  return { r: table(g.warmth), g: table(0), b: table(-g.warmth), saturation: g.saturation };
}

// --- Translation and dubbing ------------------------------------------------------------------

const sameBreaks = (a: Translation, b: Translation): boolean =>
  JSON.stringify(a.breaks ?? []) === JSON.stringify(b.breaks ?? []);
const audioOf = (s: Sentence): Pick<Sentence, 'audio' | 'duration' | 'words' | 'shortened'> => ({
  audio: s.audio,
  duration: s.duration,
  words: s.words,
  shortened: s.shortened,
});
const clearAudio = (s: Sentence): Sentence => ({ ...s, audio: '', duration: 0, words: [] });

export function emptyTranslation(language: string): Translation {
  return {
    language,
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
  };
}

/** Merge a finished translation from the engine into the current one, preserving local choices and edits. */
export function mergeTranslation(current: Translation, done: Translation): Translation {
  if (done.language !== current.language) return current;
  const engine = current.engine || done.engine;
  const voice = current.voice || done.voice;
  const wrongVoice = engine !== done.engine || voice !== done.voice;

  const currentById = new Map(current.sentences.map((s) => [s.id, s]));
  const doneIds = new Set(done.sentences.map((s) => s.id));
  // Split or joined while the engine worked: its sentences no longer match ours, except the untouched ones.
  const reshaped = !sameBreaks(current, done);
  const usable = reshaped ? done.sentences.filter((s) => currentById.has(s.id)) : done.sentences;
  const sentences: Sentence[] = usable.map((s) => {
    const local = currentById.get(s.id);
    // A blank text asked for this automatic translation.
    if (local?.edited && local.text.trim() && local.text !== s.text) return local;
    return wrongVoice ? clearAudio(s) : s;
  });
  for (const local of current.sentences) {
    if ((local.edited || reshaped) && !doneIds.has(local.id)) sentences.push(local);
  }
  sentences.sort((a, b) => a.start - b.start);

  const keepTitle = current.title.trim() !== '';
  return {
    language: current.language,
    captions: current.captions,
    audio: current.audio,
    engine,
    voice,
    original_db: current.original_db,
    sentences,
    breaks: current.breaks ?? [],
    timings: current.timings ?? [],
    title: keepTitle ? current.title : done.title,
    description: keepTitle ? current.description : done.description,
    hashtags: keepTitle ? current.hashtags : done.hashtags,
  };
}

/** Undo and redo go back to the user's choices, not to a time before the engine finished its work. */
export function keepFinished(target: Translation, now: Translation): Translation {
  if (target.language !== now.language) return target;
  const engine = target.engine || now.engine;
  const voice = target.voice || now.voice;
  const finished = new Map(
    now.sentences.map((s) => [s.id, engine === now.engine && voice === now.voice ? s : clearAudio(s)])
  );
  const sentences = target.sentences.length
    ? target.sentences.map((s) => {
        const done = finished.get(s.id);
        const waiting = !s.text.trim() || (done?.text === s.text && !s.audio);
        return done && waiting ? done : s;
      })
    : sameBreaks(target, now)
      ? [...finished.values()]
      : [];
  const post = target.title.trim() ? target : now;
  return { ...target, engine, voice, sentences, title: post.title, description: post.description, hashtags: post.hashtags };
}

/** The engine's sentence list, with texts changed in the plan since it was made. */
export function latestTexts(list: Sentence[], t: Translation): Sentence[] {
  const own = new Map(t.sentences.map((s) => [s.id, s]));
  return list.map((s) => {
    const now = own.get(s.id);
    return now && now.text !== s.text ? { ...s, text: now.text, translated_from: now.translated_from, edited: now.edited, ...audioOf(now) } : s;
  });
}

/** Mark only the matching sentence as edited and clear its audio. Same text returns the same list. */
export function editSentence(list: Sentence[], id: string, text: string): Sentence[] {
  const index = list.findIndex((s) => s.id === id);
  if (index < 0 || list[index].text === text) return list;
  return list.map((s, i) => (i === index ? { ...clearAudio(s), text, edited: true } : s));
}

const spoken = (s: Sentence): [number, number] =>
  s.spoken_end ? [s.spoken_start ?? 0, s.spoken_end] : [s.start, s.end];

/** Spoken words of a sentence that are still in the clip, in source time. */
export function sentenceWords(plan: Pick<EditPlan, 'cuts' | 'captions'>, s: Sentence): CaptionWord[] {
  const [from, to] = spoken(s);
  return plan.captions
    .flatMap((b) => b.words)
    .filter((w) => {
      const min = Math.min(0.06, (w.t1 - w.t0) / 2);
      const kept = plan.cuts
        .map((c) => [Math.max(w.t0, c.start), Math.min(w.t1, c.end)])
        .filter(([a, b]) => b > a && b - a >= min);
      if (!kept.length) return false;
      const middle = (kept[0][0] + kept[kept.length - 1][1]) / 2;
      return middle >= from && middle < to;
    })
    .sort((a, b) => a.t0 - b.t0 || a.t1 - b.t1);
}

/** Split a text at its line break or, without one, near `ratio`, preferring the end of a phrase. */
export function splitText(text: string, ratio: number): [string, string] {
  const tidy = (t: string): string => t.trim().split(/\s+/).join(' ');
  const lines = text.trim().split(/\n+/);
  if (lines.length > 1) return [tidy(lines[0]), tidy(lines.slice(1).join(' '))];
  const words = tidy(text).split(' ');
  if (words.length < 2) return [words[0], ''];
  const total = words.join(' ').length;
  let best = 1;
  let bestScore = Infinity;
  for (let k = 1; k < words.length; k++) {
    const score =
      Math.abs(words.slice(0, k).join(' ').length / total - ratio) - (/[.,;:!?…]["”»)]?$/.test(words[k - 1]) ? 0.15 : 0);
    if (score < bestScore) [best, bestScore] = [k, score];
  }
  return [words.slice(0, best).join(' '), words.slice(best).join(' ')];
}

function addBreak(t: Translation, at: number, split: boolean): SentenceBreak[] {
  return [...(t.breaks ?? []).filter((b) => Math.abs(b.at - at) > 0.001), { at, split }];
}

function addTiming(t: Translation, timing: SentenceTiming): SentenceTiming[] {
  return [...(t.timings ?? []).filter((x) => Math.abs(x.at - timing.at) > 0.001), timing];
}

/** Split a sentence before its word `index`. The new parts get new ids: their audio has to be made again. */
export function splitSentence(
  t: Translation,
  list: Sentence[],
  id: string,
  words: CaptionWord[],
  index: number,
  newId: () => string
): Translation {
  const s = list.find((x) => x.id === id);
  if (!s || index < 1 || index >= words.length) return t;
  const [a, b] = [words.slice(0, index), words.slice(index)].map((part) => part.map((w) => w.text).join(' '));
  const [textA, textB] = splitText(s.text, a.length / (a.length + b.length));
  const current = s.translated_from === s.source;
  // A sentence the user moved splits at the same proportion.
  const [from, to] = spoken(s);
  const moved = from !== s.start || to !== s.end;
  const shown = (time: number): number =>
    moved ? ms(s.start + ((time - from) * (s.end - s.start)) / Math.max(1e-6, to - from)) : time;
  const part = (source: string, text: string, start: number, end: number): Sentence => ({
    ...clearAudio(s), id: newId(), source, text, translated_from: current && text ? source : '', shortened: 0,
    start: shown(start), end: shown(end), spoken_start: start, spoken_end: end,
  });
  const at = words[index].t0;
  const parts = [part(a, textA, from, words[index - 1].t1), part(b, textB, at, to)];
  const next = { ...t, sentences: list.flatMap((x) => (x === s ? parts : [x])), breaks: addBreak(t, at, true) };
  return moved ? parts.reduce(withTiming, next) : next;
}

const withTiming = (t: Translation, s: Sentence): Translation => ({
  ...t,
  timings: addTiming(t, { at: spoken(s)[0], start: s.start, end: s.end }),
});

/** Join a sentence with the next one. If one of them has no translation yet, the whole is translated again. */
export function joinSentence(t: Translation, list: Sentence[], id: string, newId: () => string): Translation {
  const i = list.findIndex((s) => s.id === id);
  if (i < 0 || i === list.length - 1) return t;
  const [a, b] = [list[i], list[i + 1]];
  const whole = a.text.trim() !== '' && b.text.trim() !== '';
  const joined: Sentence = {
    ...clearAudio(a),
    id: newId(),
    end: b.end,
    source: `${a.source} ${b.source}`,
    text: whole ? `${a.text.trim()} ${b.text.trim()}` : '',
    translated_from: whole ? `${a.translated_from} ${b.translated_from}` : '',
    edited: whole && (a.edited || b.edited),
    shortened: 0,
    spoken_start: spoken(a)[0],
    spoken_end: spoken(b)[1],
  };
  const next = {
    ...t,
    sentences: [...list.slice(0, i), joined, ...list.slice(i + 2)],
    breaks: addBreak(t, spoken(b)[0], false),
  };
  const moved = [a, b].some((s) => spoken(s)[0] !== s.start || spoken(s)[1] !== s.end);
  return moved ? withTiming(next, joined) : next;
}

/** Translated sentences as timeline blocks. Until they are translated, they show the original. */
export function sentenceBlocks(list: Sentence[]): CaptionBlock[] {
  return list.map((s) => {
    const texts = (s.text.trim() || s.source).split(/\s+/);
    const step = (s.end - s.start) / texts.length;
    const words = texts.map((text, i) => ({
      text,
      t0: s.start + i * step,
      t1: i === texts.length - 1 ? s.end : s.start + (i + 1) * step,
    }));
    return { id: s.id, hidden: !s.text.trim(), words };
  });
}

/** Move a sentence by `value` seconds, or one of its edges to `value`. Neighbours give way, as with captions. */
export function moveSentence(
  t: Translation,
  list: Sentence[],
  id: string,
  part: 'move' | 'start' | 'end',
  value: number,
  cuts: Cut[]
): Translation {
  const s = list.find((x) => x.id === id);
  if (!s) return t;
  const [first, last] = [clipStart(cuts), clipEnd(cuts)];
  const blocks = sentenceBlocks(list);
  const after =
    part === 'move'
      ? moveBlock(blocks, id, clamp(value, Math.min(0, first - s.start), Math.max(0, last - s.end)))
      : resizeBlock(blocks, id, part, clamp(value, first, last));
  let next: Translation = t;
  const sentences = list.map((x, i) => {
    if (after[i] === blocks[i]) return x;
    const [from, to] = spoken(x);
    const moved = { ...x, start: blockStart(after[i]), end: blockEnd(after[i]), spoken_start: from, spoken_end: to };
    next = withTiming(next, moved);
    return moved;
  });
  return { ...next, sentences };
}

/** Change the dubbing engine and voice, clearing all sentence audio. Same pair returns the same object. */
export function withVoice(t: Translation, engine: string, voice: string): Translation {
  if (t.engine === engine && t.voice === voice) return t;
  return { ...t, engine, voice, sentences: t.sentences.map(clearAudio) };
}

/** Apply a partial translation change, resetting dependent text or voice fields as needed. */
export function patchTranslation(current: Translation, patch: Partial<Translation>): Translation {
  const languageChanged = patch.language !== undefined && patch.language !== current.language;
  const engine = patch.engine ?? current.engine;
  const engineChanged = engine !== current.engine;
  const voice = patch.voice !== undefined ? patch.voice : languageChanged || engineChanged ? '' : current.voice;
  const base: Translation = languageChanged
    ? { ...current, ...patch, engine: current.engine, voice: current.voice, sentences: [], title: '', description: '', hashtags: [] }
    : { ...current, ...patch, engine: current.engine, voice: current.voice };
  return withVoice(base, engine, voice);
}

/** Copy language, voice and mode choices to another clip without copying sentences. */
export function copyTranslation(source: Translation, target: Translation | null | undefined): Translation {
  const base = target ?? emptyTranslation(source.language);
  return patchTranslation(base, {
    language: source.language,
    engine: source.engine,
    voice: source.voice,
    original_db: source.original_db,
    captions: source.captions,
    audio: source.audio,
  });
}

/** Distance in seconds between the expected dub position and where wall-clock playback should be. */
export function dubDrift(playedFrom: number, startedAt: number, now: number, expected: number): number {
  return Math.abs(expected - (playedFrom + (now - startedAt)));
}

export interface SentenceStatus {
  label: string;
  problem: boolean;
  retranslate?: boolean;
}

/** Status text for one translated sentence, first match wins. Speed and flags apply only when dubbing is on. */
export function sentenceStatus(
  sentence: Pick<Sentence, 'text' | 'edited' | 'audio'>,
  info: { state: 'pending' | 'outdated' | 'ready'; speed: number; flag: string } | undefined,
  audioOn: boolean
): SentenceStatus {
  const st = info?.state ?? 'pending';
  if (st === 'outdated' && sentence.edited) {
    return { label: 'o original mudou', problem: true, retranslate: true };
  }
  if (!sentence.text.trim() || st === 'pending') {
    return { label: 'aguardando', problem: false };
  }
  if (audioOn && !sentence.audio) {
    return { label: 'aguardando', problem: false };
  }
  if (audioOn && info) {
    if (info.flag === 'overflow') {
      return { label: 'não cabe: encurte', problem: true };
    }
    if (info.flag === 'late') {
      return { label: 'atrasa a próxima', problem: false };
    }
    if (info.speed > 1.005) {
      return { label: `acelerada ${info.speed.toFixed(2).replace('.', ',')}x`, problem: false };
    }
  }
  return { label: 'ok', problem: false };
}

/** Whether the caption blocks no longer match the style. Blocks arranged by hand only follow the number of words. */
export function captionsOutdated(
  plan: Pick<EditPlan, 'captions_max_words' | 'captions_edited' | 'captions_fit'>,
  style: Pick<SubtitleStyle, 'max_words' | 'size' | 'font' | 'uppercase'>,
  video: { width: number; height: number }
): boolean {
  if (plan.captions_max_words !== style.max_words) return true;
  if (plan.captions_edited) return false;
  const fit = plan.captions_fit;
  return (
    !fit ||
    fit.size !== style.size ||
    (fit.font || '') !== (style.font || '') ||
    fit.uppercase !== style.uppercase ||
    fit.width !== video.width ||
    fit.height !== video.height
  );
}
