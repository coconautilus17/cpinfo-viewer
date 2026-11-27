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
// top level: /opt splits into two branches, so it stays; CPsuite-R82/fw1 chain is merged
const opt = b.folders;
assert.equal(opt.length, 1);
assert.equal(opt[0].name, '/opt');
assert.equal(opt[0].count, 6);
const kids = opt[0].folders.map((f) => f.name);
assert.deepEqual(kids, ['CPshrd-R82/conf', 'CPsuite-R82/fw1']);
const fw1 = opt[0].folders[1];
assert.deepEqual(fw1.folders.map((f) => [f.name, f.count]), [['conf', 2], ['lib/xml', 1], ['log', 2]]);
assert.deepEqual(fw1.folders[0].files.map((f) => f.name), ['objects.C', 'rulebases.fws']);
assert.equal(fw1.path, '/opt/CPsuite-R82/fw1');
// a single file stays a file under its folder chain
const one = bundle([{ id: 9, label: '/var/log/messages' }]);
assert.deepEqual(one.folders.map((f) => [f.name, f.files.map((x) => x.name)]), [['/var/log', ['messages']]]);
console.log('bundle.test: ok');
