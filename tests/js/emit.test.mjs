import assert from 'node:assert/strict';
import { emit } from '../../cpinfo_viewer/web/js/util.js';

// A listener that adds a listener while it runs (a page re-rendering itself on a profile change) must not be
// called again in the same emit: iterating the live Set looped forever and froze the browser.
const set = new Set();
let calls = 0;
const grow = () => { calls++; if (calls > 50) throw new Error('runaway'); set.add(() => grow()); };
set.add(grow);
emit(set, 'global');
assert.equal(calls, 1);
// arguments reach every listener that was registered before the emit
const got = [];
const s2 = new Set([(p) => got.push('a' + p), (p) => got.push('b' + p)]);
emit(s2, 'x');
assert.deepEqual(got, ['ax', 'bx']);
