import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { ProjectSummary } from '../models/plan.models';
import { exportName, formatSize, projectNote } from './projects.ts';

const base: ProjectSummary = {
  id: 'a', title: 'Culto', original: '', duration: 10, updated: 0, clips: 3, rendered: 0,
  available: true, size: 1_348_000_000, stage: 'ready', request: null, returns_to: '',
};

test('sizes are short and readable', () => {
  assert.equal(formatSize(1_348_000_000), '1,3 GB');
  assert.equal(formatSize(349_400_000), '349 MB');
  assert.equal(formatSize(0), '');
});

test('each project says what it has or what is missing', () => {
  assert.equal(projectNote(base), '3 corte(s) · 1,3 GB');
  assert.equal(projectNote({ ...base, rendered: 2, size: 0 }), '3 corte(s) · 2 renderizado(s)');
  assert.equal(projectNote({ ...base, available: false }), '3 corte(s) · o vídeo não está mais no computador');
  assert.match(projectNote({ ...base, stage: 'download', available: false, size: 0 }), /^parou ao obter o vídeo$/);
  assert.equal(projectNote({ ...base, stage: 'clips' }, true), '1,3 GB');
  assert.match(projectNote({ ...base, stage: 'clips' }), /^parou ao escolher os trechos · 1,3 GB$/);
});

test('the exported file has a name every system accepts', () => {
  assert.equal(exportName('Culto: "Fé?" 1/2'), 'Culto Fé 1 2.semente');
  assert.equal(exportName('???'), 'projeto.semente');
});
