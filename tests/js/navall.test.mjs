import test from 'node:test';
import assert from 'node:assert/strict';
import { allSections, shortLabel } from '../../cpinfo_viewer/web/js/navall.js';

const sec = (id, name, children) => ({ id, name, kind: 'section', children: children || [] });
const file = (id, path) => ({ id, name: path.split('/').pop(), kind: 'file', path, children: [] });
const tree = [
  sec(0, 'General Info'),
  sec(1, 'VPN-1 Version Information'), sec(2, 'FireWall-1 Version Information'),
  sec(3, 'IP Interfaces', [{ id: 4, name: 'ifconfig -a', kind: 'subsection', children: [] }]), sec(5, 'ifconfig -a'),
  sec(6, 'Check azure connectivity'), sec(7, 'cpstat vsec'), sec(8, 'CP License'), sec(9, ''),
  sec(10, 'SmartEventCollectLogs --system_stats -d /tmp//var/log/tmp/cpi/x.info -o AllSmartEvent.out'),
  sec(11, 'Source 1: Management API data a.tgz (lab)'),
  { id: null, name: 'Files', kind: 'folder', children: [
    { id: null, name: 'opt', kind: 'folder', children: [{ id: null, name: 'CPsuite-R82', kind: 'folder', children: [
      { id: null, name: 'fw1', kind: 'folder', children: [
        { id: null, name: 'conf', kind: 'folder', children: [file(20, '/opt/CPsuite-R82/fw1/conf/objects.C')] },
        { id: null, name: 'log', kind: 'folder', children: [file(21, '/opt/CPsuite-R82/fw1/log/cpm.elg')] }] }] }] }] },
];

test('long command lines keep the command and its first argument', () => {
  assert.equal(shortLabel(tree[9].name), 'SmartEventCollectLogs --system_stats …');
  assert.equal(shortLabel('FireWall-1 Management (fwm) Version Information'), 'FireWall-1 Management (fwm) Version Information');
  assert.equal(shortLabel('ifconfig -a'), 'ifconfig -a');
  assert.equal(shortLabel(''), '(untitled section)');
});

test('topics: General Info on top, topic folders, Other, the added logs, then files that open onto files', () => {
  const m = allSections(tree, 'topics');
  assert.deepEqual(m.map((n) => n.label), ['General Info', 'Interfaces', 'Versions and hotfixes', 'Cloud and CloudGuard', 'Other', 'Logs added', 'Files']);
  assert.equal(m[0].sid, 0);
  const ifs = m[1];
  assert.equal(ifs.count, 3);                                              // IP Interfaces and its subsection, ifconfig -a
  assert.deepEqual(ifs.children.map((n) => n.label), ['IP Interfaces', 'ifconfig -a']);
  assert.deepEqual(ifs.children[0].children.map((n) => n.sid), [4]);       // a section keeps its subsections
  assert.deepEqual(m[4].children.map((n) => n.label), ['CP License', '(untitled section)', 'SmartEventCollectLogs --system_stats …']);
  assert.equal(m[4].children[2].title, tree[9].name);                     // the full line on hover
  assert.deepEqual(m[5].children.map((n) => n.sid), [11]);
  // Files: the first level already holds files (opt, CPsuite-R82 and fw1 hold only folders)
  // (each of these folders holds one file, so the file itself is the row)
  assert.deepEqual(m[6].children.map((n) => [n.label, n.sid]), [['/opt/CPsuite-R82/fw1/conf/objects.C', 20], ['/opt/CPsuite-R82/fw1/log/cpm.elg', 21]]);
  assert.equal(m[6].count, 2);
});

test('cpinfo order: the sections as the cpinfo has them, files still opening onto files', () => {
  const m = allSections(tree, 'cpinfo');
  assert.deepEqual(m.slice(0, 3).map((n) => n.sid), [0, 1, 2]);
  assert.equal(m.at(-2).sid, 11);
  assert.equal(m.at(-1).label, 'Files');
  assert.deepEqual(m.at(-1).children.map((n) => n.sid), [20, 21]);
});

test('keys are stable, so what is open stays open', () => {
  const a = allSections(tree, 'topics'); const b = allSections(tree, 'topics');
  const keys = (ns) => ns.flatMap((n) => [n.key, ...keys(n.children || [])]);
  assert.deepEqual(keys(a), keys(b));
  assert.equal(new Set(keys(a)).size, keys(a).length);
});

test('a folder with one file is the file itself, with its path', () => {
  const t2 = [{ id: null, name: 'Files', kind: 'folder', children: [
    { id: null, name: 'opt', kind: 'folder', children: [
      { id: null, name: 'CPcme', kind: 'folder', children: [{ id: null, name: 'conf', kind: 'folder', children: [file(30, '/opt/CPcme/conf/cme.conf')] }] },
      { id: null, name: 'fw1', kind: 'folder', children: [file(31, '/opt/fw1/a.elg'), file(32, '/opt/fw1/b.elg'),
        { id: null, name: 'state', kind: 'folder', children: [file(33, '/opt/fw1/state/local.set')] }] }] }] }];
  const f = allSections(t2, 'topics').at(-1);
  assert.deepEqual(f.children.map((n) => [n.label, n.sid]), [['/opt/CPcme/conf/cme.conf', 30], ['/opt/fw1/', undefined]]);
  assert.deepEqual(f.children[1].children.map((n) => [n.label, n.sid]), [['state/local.set', 33], ['a.elg', 31], ['b.elg', 32]]);
});

test('the usual cpinfo top-level sections land in a topic, not in Other', () => {
  const names = ['CP components', 'CP Status', 'System Information', 'Checksum report', 'SAM Information', 'DLP Information',
    'FloodGate-1 Information', 'Java parameters', 'SDWAN info', 'IoT info', 'AFW info', 'Deployment Agent (DA) info',
    '/bin/dmesg', 'cpinfo statistics', 'CPview - Skyline Data', 'HCP performence tests', 'CPD_SCHED_CONFIG', 'api status'];
  const m = allSections(names.map((n, i) => sec(100 + i, n)), 'topics');
  const loose = m.filter((n) => n.sid !== undefined || n.label === 'Other').flatMap((n) => (n.sid !== undefined ? [n.label] : n.children.map((c) => c.label)));
  assert.deepEqual(loose, []);
});
