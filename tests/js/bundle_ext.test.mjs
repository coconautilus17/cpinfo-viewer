import assert from 'node:assert/strict';
import { bundle, EXT_GROUP_MIN_FILES } from '../../cpinfo_viewer/web/js/folders.js';

const items = [];
let id = 1;
for (let i = 0; i < 30; i++) items.push({ id: id++, label: `/conf/obj${i}.C` });
for (let i = 0; i < 12; i++) items.push({ id: id++, label: `/conf/x${i}.def` });
items.push({ id: id++, label: '/conf/one.xml' }, { id: id++, label: '/conf/README' });
items.push({ id: id++, label: '/conf/sub/a.C' }, { id: id++, label: '/conf/sub/b.C' });
assert.equal(EXT_GROUP_MIN_FILES, 40);
const conf = bundle(items).folders[0];
assert.equal(conf.name, '/conf');
assert.equal(conf.count, 46);
// real subfolder first, then extension groups, then the loose files
assert.deepEqual(conf.folders.map((f) => [f.name, f.count]), [['sub', 2], ['*.C', 30], ['*.def', 12]]);
assert.equal(conf.folders[1].path, '/conf/*.C');
assert.deepEqual(conf.files.map((f) => f.name), ['one.xml', 'README']);
// small folders are not split by extension
const small = bundle(items.slice(0, 10)).folders[0];
assert.equal(small.folders.length, 0);
assert.equal(small.files.length, 10);
console.log('bundle_ext.test: ok');
