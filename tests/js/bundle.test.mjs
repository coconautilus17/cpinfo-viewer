import assert from 'node:assert/strict';
import { bundle } from '../../cpinfo_viewer/web/js/folders.js';

const items = [
  { id: 1, label: 'api status' },
  { id: 2, label: '/opt/CPsuite-R82/fw1/conf/objects.C' },
  { id: 3, label: '/opt/CPsuite-R82/fw1/conf/rulebases.fws' },
  { id: 4, label: '/opt/CPsuite-R82/fw1/log/cpm.elg' },
  { id: 5, label: '/opt/CPsuite-R82/fw1/log/fwm.elg' },
  { id: 6, label: '/opt/CPsuite-R82/fw1/lib/xml/a.xsd' },
  { id: 7, label: '/opt/CPshrd-R82/conf/cpd.conf' },
  { id: 8, label: 'JAR versions' },
];
const b = bundle(items);
assert.deepEqual(b.plain.map((x) => x.id), [1, 8]);
// folders that hold no files of their own get no level: the first level already shows folders with files
// (/opt and /opt/CPsuite-R82/fw1 hold only folders, so their branches come up with the joined path)
assert.deepEqual(b.folders.map((f) => [f.name, f.count]),
  [['/opt/CPshrd-R82/conf', 1], ['/opt/CPsuite-R82/fw1/conf', 2], ['/opt/CPsuite-R82/fw1/lib/xml', 1], ['/opt/CPsuite-R82/fw1/log', 2]]);
assert.deepEqual(b.folders[1].files.map((f) => f.name), ['objects.C', 'rulebases.fws']);
assert.equal(b.folders[1].path, '/opt/CPsuite-R82/fw1/conf');
// a folder with files keeps its subfolders under it, and they are lifted the same way
const nested = bundle([
  { id: 20, label: '/fw1/conf/objects.C' },
  { id: 21, label: '/fw1/conf/SMC_Files/asm/a.xml' },
  { id: 22, label: '/fw1/conf/SMC_Files/vpn/b.xml' },
  { id: 23, label: '/fw1/conf/sdwan/c.json' },
]);
assert.deepEqual(nested.folders.map((f) => f.name), ['/fw1/conf']);
assert.deepEqual(nested.folders[0].files.map((f) => f.name), ['objects.C']);
assert.deepEqual(nested.folders[0].folders.map((f) => [f.name, f.count]), [['sdwan', 1], ['SMC_Files/asm', 1], ['SMC_Files/vpn', 1]]);
assert.equal(nested.folders[0].count, 4);
// a single file stays a file under its folder chain
const one = bundle([{ id: 9, label: '/var/log/messages' }]);
assert.deepEqual(one.folders.map((f) => [f.name, f.files.map((x) => x.name)]), [['/var/log', ['messages']]]);
console.log('bundle.test: ok');
