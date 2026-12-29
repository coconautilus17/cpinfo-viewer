import test from 'node:test';
import assert from 'node:assert/strict';
import { sharedText, uploadCost, partition } from '../../cpinfo_viewer/web/js/dev.js';

const GB = 1024 ** 3;

test('the shared text line says what it takes and what it would take', () => {
  assert.equal(sharedText({ stored_bytes: 1e9, stored_bytes_unshared: 2.5e9 }), 'Each text is stored once: 954 MB instead of 2.3 GB.');
});

test('one upload: ready by its kind, and free space for its own indexing', () => {
  assert.deepEqual(uploadCost({ bytes: 100, count: 1, kind: { ready: 5, peak: 18 }, jobs: 2 }), { ready: 500, free: 1800 });
});

test('many uploads index two at a time, so only two need the extra room', () => {
  assert.deepEqual(uploadCost({ bytes: 100, count: 10, kind: { ready: 5, peak: 18 }, jobs: 2 }), { ready: 5000, free: 7600 });
  assert.deepEqual(uploadCost({ bytes: 100, count: 0, kind: { ready: 5, peak: 18 }, jobs: 2 }), { ready: 0, free: 0 });
});

test('80 people with 3 entries each need about 500 GB', () => {
  const p = partition({ users: 80, each: 3, entry: 1.39 * GB, kept: 0, peak: 7.4 * GB, jobs: 2, full: 10 });
  assert.equal(p.entries, 240);
  assert.ok(Math.abs(p.bytes / GB - 461) < 2);
});
