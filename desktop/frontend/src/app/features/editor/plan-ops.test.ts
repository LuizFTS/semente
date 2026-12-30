import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { CaptionBlock, Framing } from '../../core/models/plan.models';
import {
  blocksInClip,
  cropBox,
  cutsDuration,
  framePosition,
  gradePreview,
  keepManual,
  mergeWithNext,
  moveBlock,
  nextPlayable,
  outgrewFraming,
  placeFrame,
  removeRange,
  resizeBlock,
  restoreGap,
  snap,
  splitBlock,
  toOutput,
  trimEnd,
  trimStart,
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
