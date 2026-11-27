import assert from 'node:assert/strict';
import { groupHits } from '../../cpinfo_viewer/web/js/folders.js';

const kinds = { 1: 'section', 2: 'subsection', 3: 'file', 4: 'file' };
const hits = [
  { section_id: 3, line: 9 }, { section_id: 1, line: 2 }, { section_id: 3, line: 12 },
  { section_id: 2, line: 5 }, { section_id: 4, line: 1 }, { section_id: 1, line: 7 },
];
const g = groupHits(hits, (sid) => kinds[sid]);
// order of first appearance is kept (search ranks them); each entry is [sid, its hits]
assert.deepEqual(g.sections.map(([sid, l]) => [sid, l.map((x) => x.line)]), [[1, [2, 7]], [2, [5]]]);
assert.deepEqual(g.files.map(([sid, l]) => [sid, l.map((x) => x.line)]), [[3, [9, 12]], [4, [1]]]);
assert.equal(g.sectionHits, 3);
assert.equal(g.fileHits, 3);
// unknown kind counts as a section
assert.equal(groupHits([{ section_id: 9, line: 1 }], () => undefined).sections.length, 1);
console.log('hits ok');
