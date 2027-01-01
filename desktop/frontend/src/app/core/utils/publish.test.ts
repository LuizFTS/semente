import assert from 'node:assert/strict';
import { test } from 'node:test';
import { type PublishPost, clashes, distribute, parseTimes, problems } from './publish.ts';

const now = new Date(2027, 0, 1, 13, 0); // a Friday
const every = new Set([0, 1, 2, 3, 4, 5, 6]);
const post = (extra: Partial<PublishPost> = {}): PublishPost => ({
  id: 'a', file: 'a.mp4', available: true, title: 'Fé', description: '', hashtags: [], channel: 'c', when: '2027-01-20T18:00',
  dubbed: false, synthetic: false, paid: false, kids: false, state: 'draft', percent: 0, message: '', video: '', archive: '',
  archive_error: '', ...extra,
});

test('times are read the way people write them', () => {
  assert.deepEqual(parseTimes('18h, 12:30; 9 0930 18:00'), ['09:00', '09:30', '12:30', '18:00']);
  for (const bad of ['25h', '12:75', 'meio-dia']) assert.throws(() => parseTimes(bad), /inválido/);
});

test('videos fill the free slots, skipping the past and the taken ones', () => {
  const rule = { start: '2027-01-01', weekdays: every, times: ['12:00', '18:00'], now };
  assert.deepEqual(distribute({ ...rule, count: 3, taken: new Set(['2027-01-02T12:00']) }), [
    '2027-01-01T18:00', '2027-01-02T18:00', '2027-01-03T12:00',
  ]);
  const weekly = distribute({ ...rule, weekdays: new Set([1, 3]), times: ['09:00'], count: 20, taken: new Set() });
  assert.equal(weekly.length, 20);
  assert.deepEqual([...new Set(weekly.map((w) => new Date(w).getDay()))].sort(), [1, 3]);
  assert.deepEqual(distribute({ ...rule, start: '', count: 2, taken: new Set() }), []);
  assert.deepEqual(distribute({ ...rule, weekdays: new Set(), count: 2, taken: new Set() }), []);
});

test('month and year turn by themselves', () => {
  const found = distribute({ start: '2027-12-31', weekdays: every, times: ['08:00'], count: 2, taken: new Set(), now });
  assert.deepEqual(found, ['2027-12-31T08:00', '2028-01-01T08:00']);
});

test('what is missing is said before sending', () => {
  const channels = [{ id: 'c', title: 'Canal' }];
  assert.deepEqual(problems(post(), channels, now), []);
  assert.match(problems(post({ when: '' }), channels, now)[0], /data/);
  assert.match(problems(post({ when: '2027-01-01T13:02' }), channels, now)[0], /passou/);
  assert.match(problems(post({ synthetic: null }), channels, now)[0], /IA/);
  assert.match(problems(post({ title: 'x'.repeat(101) }), channels, now)[0], /100/);
  assert.match(problems(post(), [], now)[0], /Conecte/);
});

test('the same time only clashes inside one channel', () => {
  assert.equal(clashes(post(), [post(), post({ id: 'b' })]), true);
  assert.equal(clashes(post(), [post(), post({ id: 'b', channel: 'd' })]), false);
});
