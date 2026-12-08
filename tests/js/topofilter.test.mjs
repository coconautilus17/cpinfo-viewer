import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { typeOf, typeCounts, filterMap, focusOf } from '../../cpinfo_viewer/web/js/topofilter.js';

const mgmt = JSON.parse(readFileSync(new URL('./fixtures/topology_mgmt.json', import.meta.url)));
const ids = (d) => d.nodes.map((n) => n.id).sort();
const byId = (id) => mgmt.nodes.find((n) => n.id === id);

// what each checkbox covers; management machines are never hidden
assert.equal(typeOf(byId('lab-cluster')), 'cluster');
assert.equal(typeOf(byId('lab-gw')), 'cluster');
assert.equal(typeOf(byId('lab-logserver')), 'log');
assert.equal(typeOf(byId('lab-smartevent')), 'sme');
assert.equal(typeOf(byId('sandbox-lab-gaia')), null);
assert.equal(typeOf(byId('lab-secondary-mgmt')), null);
assert.equal(typeOf({ id: 'g', roles: ['gateway'] }), 'gateway');
assert.equal(typeOf({ id: 'v', roles: ['gateway'], vsx: true }), 'vsx');
assert.equal(typeOf({ id: 'v', roles: ['cluster'], vsx: true }), 'vsx');
assert.deepEqual(typeCounts(mgmt), { gateway: 0, cluster: 1, vsx: 0, log: 2, sme: 1 });

// hiding a type drops its machines and their lines
{
  const d = filterMap(mgmt, ['cluster']);
  assert.ok(!ids(d).some((i) => ['lab-cluster', 'lab-gw', 'lab-gw2'].includes(i)));
  assert.ok(!d.edges.some((e) => e.from === 'lab-cluster' || e.to === 'lab-cluster'));
  assert.equal(d.title, mgmt.title);
  const logs = ids(filterMap(mgmt, ['log']));
  assert.ok(!logs.includes('lab-logserver') && !logs.includes('lab-logserver2'));
  assert.ok(logs.includes('lab-smartevent') && logs.includes('sandbox-lab-gaia') && logs.includes('lab-secondary-mgmt'));
  assert.deepEqual(ids(filterMap(mgmt, ['sme'])), ids(mgmt).filter((i) => i !== 'lab-smartevent'));
  assert.equal(filterMap(mgmt, []), mgmt);
}

// nothing chosen: no focus
assert.equal(focusOf(mgmt, {}), null);
assert.equal(focusOf(mgmt, { q: '  ' }), null);

// selecting a cluster: it, its members, the machines it connects to, and those lines
{
  const f = focusOf(mgmt, { selected: 'lab-cluster' });
  for (const id of ['lab-cluster', 'lab-gw', 'lab-gw2', 'sandbox-lab-gaia', 'lab-logserver']) assert.ok(f.nodes.has(id), id);
  assert.ok(!f.nodes.has('Tufin_SecureTrack') && !f.nodes.has('lab-smartevent'));
  assert.ok(f.edge('lab-cluster', 'lab-logserver') && f.edge('lab-logserver', 'lab-cluster'));
  assert.ok(!f.edge('lab-logserver', 'sandbox-lab-gaia'), 'a line between two neighbours is not the selection\'s');
  assert.deepEqual([...f.seeds], ['lab-cluster']);
}
// the management alone: everything connects to it, so only it stays
{
  const f = focusOf(mgmt, { selected: 'sandbox-lab-gaia' });
  assert.deepEqual([...f.nodes], ['sandbox-lab-gaia']);
  assert.ok(!f.edge('lab-cluster', 'sandbox-lab-gaia'));
}
// search: every machine whose name or IP contains the text, case ignored, with its connections
{
  const f = focusOf(mgmt, { q: 'LOGSERVER' });
  assert.deepEqual([...f.seeds].sort(), ['lab-logserver', 'lab-logserver2']);
  assert.ok(f.nodes.has('lab-cluster') && f.nodes.has('sandbox-lab-gaia'));
  const ip = focusOf(mgmt, { q: '192.168.138.30' });
  assert.ok(ip.seeds.has('lab-gw'));
  assert.equal(focusOf(mgmt, { q: 'no-such-machine' }).nodes.size, 0);
  // a selection wins over the search
  assert.deepEqual([...focusOf(mgmt, { q: 'logserver', selected: 'lab-gw' }).seeds], ['lab-gw']);
}
// problems: the machines with an error or a warning
{
  const f = focusOf(mgmt, { problems: true });
  const want = mgmt.nodes.filter((n) => (n.findings || []).some((x) => x.level === 'error' || x.level === 'warn')).map((n) => n.id).sort();
  assert.ok(want.length > 0);
  assert.deepEqual([...f.nodes].sort(), want);
  assert.deepEqual([...f.seeds].sort(), want);
}

// VSX: every virtual device and the box fall under the VSX checkbox
{
  const vsx = JSON.parse(readFileSync(new URL('./fixtures/topology_vsx.json', import.meta.url)));
  for (const n of vsx.nodes) assert.equal(typeOf(n), 'vsx', n.id);
  assert.equal(typeCounts(vsx).vsx, 5);
}
