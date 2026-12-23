import assert from 'node:assert/strict';
import { checkMatches } from '../../cpinfo_viewer/web/js/perf.js';

const c = { test: 'Java Xmx Check', tool: 'cpm_doctor', group: 'Performance', summary: 'Checks heap', fix: '',
  details: [['NGM_CPM_MAX_HEAP is 3072m', '3072m']] };
assert.ok(checkMatches(c, ''));
assert.ok(checkMatches(c, 'java'));
assert.ok(checkMatches(c, 'cpm_doctor heap'));          // every word, anywhere
assert.ok(checkMatches(c, 'NGM_CPM'));                    // the details too
assert.ok(!checkMatches(c, 'java disk'));
console.log('perf ok');
