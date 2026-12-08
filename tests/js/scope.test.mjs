import assert from 'node:assert/strict';
import { inScope, pruneTree } from '../../cpinfo_viewer/web/js/scope.js';

const MDS_OBJ = '/opt/CPmds-R82/conf/objects_5_0.C';
const D1 = '/opt/CPmds-R82/customers/D1/CPsuite-R82/fw1/log/fwm.elg';
const D2 = '/opt/CPmds-R82/customers/D2/CPshrd-R82/log/cpd.elg';
const SME = '/SmartEventCollectLogs/opt/CPmds-R82/customers/D1/CPsuite-R82/fw1/log/fwm.elg';
const CMD = 'FWDIR directory listing';

// null: everything, as before
for (const n of [MDS_OBJ, D1, D2, SME, CMD]) assert.equal(inScope(n, null), true);
// '': the MDS level, every section that is not a domain's own file (SmartEvent attachments stay)
assert.deepEqual([MDS_OBJ, D1, D2, SME, CMD].filter((n) => inScope(n, '')), [MDS_OBJ, SME, CMD]);
// a domain: its own files only
assert.deepEqual([MDS_OBJ, D1, D2, SME, CMD].filter((n) => inScope(n, 'D1')), [D1]);

// pruneTree keeps the folders that still hold something
const tree = [
  { id: null, kind: 'folder', name: 'opt', children: [
    { id: 1, name: 'objects_5_0.C', path: MDS_OBJ, children: [] },
    { id: null, kind: 'folder', name: 'customers', children: [{ id: 2, name: 'fwm.elg', path: D1, children: [] }] },
  ] },
  { id: 3, name: CMD, children: [{ id: 4, name: 'sub', children: [] }] },
];
const names = new Map([[1, MDS_OBJ], [2, D1], [3, CMD], [4, CMD]]);
const keep = (want) => (id) => inScope(names.get(id), want);
assert.deepEqual(JSON.parse(JSON.stringify(pruneTree(tree, keep('D1')))),
  [{ id: null, kind: 'folder', name: 'opt', children: [{ id: null, kind: 'folder', name: 'customers', children: [{ id: 2, name: 'fwm.elg', path: D1, children: [] }] }] }]);
assert.equal(pruneTree(tree, keep('')).length, 2);
assert.equal(pruneTree(tree, null), tree);   // no scope: the same tree, untouched

// section id lists go to the server as ranges, so a long scope fits the request line
{
  const { idRanges } = await import('../../cpinfo_viewer/web/js/scope.js');
  assert.equal(idRanges([5, 1, 2, 3, 9, 10, 4, 12]), '1-5,9-10,12');
  assert.equal(idRanges([7]), '7');
  assert.equal(idRanges([]), '');
  const many = Array.from({ length: 5000 }, (_, i) => i < 2000 ? i : i + 100);
  assert.equal(idRanges(many), '0-1999,2100-5099');
}

// ---------- VSX parts: null everything, 0 the box (VS0), n one virtual system's capture ----------
import { inPart } from '../../cpinfo_viewer/web/js/scope.js';
const P = ['General Info', '[VS 4 vs-b] General Info', '/opt/x', '/vs/4/opt/x', '[VS 1 vsw-ext] VSX stat', '/vs/1/opt/y'];
assert.deepEqual(P.filter((n) => inPart(n, null)), P);
assert.deepEqual(P.filter((n) => inPart(n, 0)), ['General Info', '/opt/x']);
assert.deepEqual(P.filter((n) => inPart(n, 4)), ['[VS 4 vs-b] General Info', '/vs/4/opt/x']);
assert.deepEqual(P.filter((n) => inPart(n, 1)), ['[VS 1 vsw-ext] VSX stat', '/vs/1/opt/y']);
assert.equal(inPart('[VS 14 x] General Info', 1), false);     // VS 14 is not VS 1
assert.equal(inPart('/vs/14/opt/x', 1), false);
