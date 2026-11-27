import assert from 'node:assert/strict';
import { folderLayout } from '../../cpinfo_viewer/web/js/folders.js';

const customs = ['A', 'B', 'C', 'D', 'E', 'F', 'G'];
// nothing ticked: first 5 customs in profile order, 2 overflow
let r = folderLayout(customs, [], 5);
assert.deepEqual(r.folders, ['A', 'B', 'C', 'D', 'E']);
assert.deepEqual(r.overflow, ['F', 'G']);
// ticking an overflow item promotes it and bumps the last unticked folder
r = folderLayout(customs, ['G'], 5);
assert.deepEqual(r.folders, ['G', 'A', 'B', 'C', 'D']);
assert.deepEqual(r.overflow, ['E', 'F']);
// ticked ones keep tick order
r = folderLayout(customs, ['F', 'B'], 5);
assert.deepEqual(r.folders, ['F', 'B', 'A', 'C', 'D']);
// more than 5 ticked: extras stay in the overflow, still ticked
r = folderLayout(customs, ['A', 'B', 'C', 'D', 'E', 'F'], 5);
assert.deepEqual(r.folders, ['A', 'B', 'C', 'D', 'E']);
assert.deepEqual(r.overflow, ['F', 'G']);
// ticked names that aren't custom categories are ignored
r = folderLayout(['A'], ['Memory'], 5);
assert.deepEqual(r.folders, ['A']);
assert.deepEqual(r.overflow, []);
console.log('folders.test: ok');
