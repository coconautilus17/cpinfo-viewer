import assert from 'node:assert/strict';
import { colPathAfterTick } from '../../cpinfo_viewer/web/js/folders.js';

// ticking shows ALL ticked categories together (the combined view), whatever was browsed before
assert.deepEqual(colPathAfterTick(['c:Performance', 't:Performance:Memory'], ['Performance', 'Memory'], 'Memory'), ['ticked']);
assert.deepEqual(colPathAfterTick([], ['Upgrade'], 'Upgrade'), ['ticked']);
// the combined view's contents changed, so drill-down inside it starts again from the top
assert.deepEqual(colPathAfterTick(['ticked', 't:x:CPU', 's4'], ['Performance', 'Upgrade'], 'Memory'), ['ticked']);
// unticking the last one clears the combined view
assert.deepEqual(colPathAfterTick(['ticked', 's12'], [], 'Memory'), []);
// unticking while browsing one category or All sections keeps that browse path
assert.deepEqual(colPathAfterTick(['c:Health', 't:Health:Interfaces'], ['Health'], 'Memory'), ['c:Health', 't:Health:Interfaces']);
assert.deepEqual(colPathAfterTick(['all', 'x'], [], 'Memory'), ['all', 'x']);
console.log('columns ok');
