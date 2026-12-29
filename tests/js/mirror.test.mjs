import test from 'node:test';
import assert from 'node:assert/strict';
import { beside, sideRanges, tokenAt, followFor } from '../../cpinfo_viewer/web/js/mirror.js';

const blocks = [[3, 4, 3, 6], [10, 12, 12, 12]];      // one line became three; two lines were removed

test('beside keeps equal lines level, across changes and both ways', () => {
  assert.equal(beside(blocks, 2, 0), 2);
  assert.equal(beside(blocks, 5, 0), 7);
  assert.equal(beside(blocks, 7, 1), 5);
  assert.equal(beside(blocks, 12, 0), 12);
  assert.equal(beside(blocks, 20, 0), 20);
  assert.equal(beside([], 9, 1), 9);
});

test('beside stays inside the other part of a change', () => {
  assert.equal(beside(blocks, 5, 1), 3);
  assert.equal(beside(blocks, 11, 0), 12);
});

test('sideRanges gives each side its own changed lines', () => {
  assert.deepEqual(sideRanges(blocks, 0), [[3, 4], [10, 12]]);
  assert.deepEqual(sideRanges(blocks, 1), [[3, 6], [12, 12]]);
});

test('a double-click takes an address, id or path whole', () => {
  assert.equal(tokenAt('src: 192.0.2.10; dst', 8), '192.0.2.10');
  assert.equal(tokenAt('in vpc-0abc12, done', 5), 'vpc-0abc12');
  assert.equal(tokenAt('open /var/log/messages.', 10), '/var/log/messages');
  assert.equal(tokenAt('[cpd]@gw-1[9 Dec]', 8), 'gw-1');
  assert.equal(tokenAt('a  b', 2), '');
});

test('logs follow by time, the rest by line', () => {
  assert.equal(followFor('/opt/CPsuite-R82/fw1/log/fwd.elg'), 'time');
  assert.equal(followFor('/var/log/messages.1'), 'time');
  assert.equal(followFor('cphaprob stat'), 'line');
  assert.equal(followFor('/etc/hosts'), 'line');
});
