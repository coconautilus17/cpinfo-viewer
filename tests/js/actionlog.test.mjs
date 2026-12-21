import test from 'node:test';
import assert from 'node:assert/strict';
import { records } from '../../cpinfo_viewer/web/js/actionlog.js';

test('a traceback stays with the failed line above it', () => {
  const rs = records([
    '2026-12-21 10:00:00 INFO    upload    abc type=.info bytes=10',
    '2026-12-21 10:00:01 WARNING index     abc FAILED secs=0.1: bad file',
    'Traceback (most recent call last):',
    '  File "x.py", line 1',
    '2026-12-21 10:00:02 INFO    delete    abc ',
  ]);
  assert.equal(rs.length, 3);
  assert.deepEqual(rs.map((r) => r.failed), [false, true, false]);
  assert.equal(rs[1].more.length, 2);
});
