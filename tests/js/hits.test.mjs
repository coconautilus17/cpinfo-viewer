import assert from 'node:assert/strict';
import { nameMatches, contentGroups } from '../../cpinfo_viewer/web/js/folders.js';

const names = [
  [1, '/opt/CPsuite-R82/fw1/conf/cpm.conf'], [2, 'cpmstatus'], [3, '/var/log/cpm/cpm.elg'],
  [4, '/opt/CPshrd-R82/conf/cpmi_server.xml'], [5, 'ifconfig -a'], [6, '/etc/fw.boot/modules/CPM_LOG'],
];
// word mode: whole word only, case-insensitive; "cpmstatus" and "cpmi_server" are not the word "cpm"
assert.deepEqual(nameMatches(names, 'cpm', 'word'), [1, 3, 6]);
// contains: any substring
assert.deepEqual(nameMatches(names, 'cpm', 'contains'), [1, 2, 3, 4, 6]);
// several terms: all must be in the name; a quoted phrase stays one term; operators are ignored
assert.deepEqual(nameMatches(names, 'cpm log', 'word'), [3, 6]);
assert.deepEqual(nameMatches(names, 'conf AND cpm', 'word'), [1]);
assert.deepEqual(nameMatches(names, '"ifconfig -a"', 'contains'), [5]);
// a trailing * in word mode is a prefix
assert.deepEqual(nameMatches(names, 'cpm*', 'word'), [1, 2, 3, 4, 6]);
// scope limits it (ticked categories only)
assert.deepEqual(nameMatches(names, 'cpm', 'word', new Set([3, 5])), [3]);
assert.deepEqual(nameMatches(names, '  ', 'word'), []);

// content hits grouped per file, in ranked order of first appearance
const hits = [{ section_id: 3, line: 9 }, { section_id: 1, line: 2 }, { section_id: 3, line: 12 }];
assert.deepEqual(contentGroups(hits).map(([sid, l]) => [sid, l.map((x) => x.line)]), [[3, [9, 12]], [1, [2]]]);
console.log('hits ok');

// regex: one pattern on the name as it is; case-sensitive unless (?i); an unreadable pattern matches nothing
{
  const n = [[1, '/var/log/messages.1'], [2, '/var/log/Fwk.elg'], [3, '/var/log/messages'], [4, 'fwk_crash']];
  assert.deepEqual(nameMatches(n, 'messages\\.\\d$', 'regex'), [1]);
  assert.deepEqual(nameMatches(n, 'fwk', 'regex'), [4]);
  assert.deepEqual(nameMatches(n, '(?i)fwk', 'regex'), [2, 4]);
  assert.deepEqual(nameMatches(n, '(?i)fwk', 'regex', new Set([4])), [4]);
  assert.deepEqual(nameMatches(n, '(unclosed', 'regex'), []);
  assert.deepEqual(nameMatches(n, '  ', 'regex'), []);
}
