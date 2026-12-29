import test from 'node:test';
import assert from 'node:assert/strict';
import { gid, split, offsetTree, machineLabels, prefixKeys, matchSection, shortDate } from '../../cpinfo_viewer/web/js/casefiles.js';

test('the first machine keeps its section ids; the others are offset and come back', () => {
  assert.equal(gid(0, 42), 42);
  assert.deepEqual(split(gid(3, 42)), [3, 42]);
  assert.deepEqual(split(42), [0, 42]);
});

test('offsetTree moves every id, and folders stay without one', () => {
  const t = [{ id: 1, name: 'a', children: [{ id: 2, name: 'b', children: [] }] }, { id: null, name: 'Files', children: [{ id: 3, name: 'c' }] }];
  const o = offsetTree(t, 2);
  assert.equal(o[0].id, gid(2, 1));
  assert.equal(o[0].children[0].id, gid(2, 2));
  assert.equal(o[1].id, null);
  assert.equal(o[1].children[0].id, gid(2, 3));
  assert.equal(t[0].id, 1);                  // the original is not changed
});

test('machine labels: the hostname, plus the date when two share it, plus a number when that is the same too', () => {
  const e = (hostname, date, name = 'f.info') => ({ hostname, date, name });
  assert.deepEqual(machineLabels([e('gw-a', '1 Jan'), e('gw-b', '1 Jan')]), ['gw-a', 'gw-b']);
  assert.deepEqual(machineLabels([e('gw-a', '1 Jan'), e('gw-a', '2 Jan'), e('gw-b', '')]), ['gw-a 1 Jan', 'gw-a 2 Jan', 'gw-b']);
  assert.deepEqual(machineLabels([e('gw-a', '1 Jan'), e('gw-a', '1 Jan')]), ['gw-a 1 Jan', 'gw-a 1 Jan (2)']);
  assert.deepEqual(machineLabels([e('', '', 'logs.tgz')]), ['logs.tgz']);
});

test('prefixKeys keeps two machines\' folders apart in the navigator', () => {
  const p = prefixKeys([{ label: 'x', key: 'k', children: [{ label: 'y', key: 'j' }] }], 'm1:');
  assert.equal(p[0].key, 'm1:k');
  assert.equal(p[0].children[0].key, 'm1:j');
});

test('matchSection finds the same file or command on the other machine', () => {
  const nodes = (list) => new Map(list.map(([id, n]) => [id, { parent: null, ...n }]));
  const a = nodes([[1, { path: '/var/log/messages', name: 'messages' }], [2, { name: 'cpstat os' }], [3, { name: 'Status', parent: 2 }], [9, { name: 'only here' }]]);
  const b = nodes([[5, { name: 'fw ver' }], [6, { name: 'Status', parent: 5 }], [7, { name: 'cpstat os' }], [8, { name: 'Status', parent: 7 }], [4, { path: '/var/log/messages', name: 'messages' }]]);
  assert.equal(matchSection(a, 1, b), 4);
  assert.equal(matchSection(a, 2, b), 7);
  assert.equal(matchSection(a, 3, b), 8);    // the one under the same command
  assert.equal(matchSection(a, 9, b), null);
});

test('matchSection can stay inside one machine of the merged case', () => {
  const m = new Map([[1, { path: '/a', parent: null }], [gid(1, 1), { path: '/a', parent: null }], [gid(2, 1), { path: '/a', parent: null }]]);
  assert.equal(matchSection(m, 1, m, 2), gid(2, 1));
});

test('shortDate reads the cpinfo date and an ISO date', () => {
  assert.equal(shortDate('Thu Dec  4 19:52:08 IST 2026'), 'Dec 4 19:52');
  assert.equal(shortDate('2026-12-24 20:32:40'), '2026-12-24 20:32');
  assert.equal(shortDate(undefined), '');
});
