import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { QueueItem } from '../models/plan.models';
import { currentItem, opensByItself, queueNote } from './queue.ts';

const item = (state: QueueItem['state'], extra: Partial<QueueItem> = {}): QueueItem => ({
  id: state, project: state, title: state, state, status: '', stage: '', percent: 0, detail: '',
  indeterminate: false, message: '', ...extra,
});

test('the progress bar follows the transcription before the downloads', () => {
  assert.equal(currentItem([item('error'), item('fetching'), item('analyzing')])?.state, 'analyzing');
  assert.equal(currentItem([item('waiting'), item('fetching')])?.state, 'fetching');
  assert.equal(currentItem([item('error'), item('waiting')]), null);
});

test('each item says what it is doing or waiting for', () => {
  assert.equal(queueNote(item('analyzing', { status: 'Transcrevendo', detail: '3:00' })), 'Transcrevendo · 3:00');
  assert.match(queueNote(item('fetched')), /Aguardando/);
  assert.equal(queueNote(item('error', { message: 'sem rede' })), 'sem rede');
});

test('a finished analysis never interrupts', () => {
  const free = { busy: false, typing: false, editing: false, atSource: true, othersInQueue: true };
  assert.equal(opensByItself(free), true);
  assert.equal(opensByItself({ ...free, typing: true }), false);
  assert.equal(opensByItself({ ...free, busy: true }), false);
  assert.equal(opensByItself({ ...free, editing: true }), false);
  assert.equal(opensByItself({ ...free, editing: true, othersInQueue: false }), true);
  assert.equal(opensByItself({ ...free, editing: true, othersInQueue: false, atSource: false }), false);
});
