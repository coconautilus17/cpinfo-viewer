import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { layout } from '../../cpinfo_viewer/web/js/topology.js';

const mgmt = JSON.parse(readFileSync(new URL('./fixtures/topology_mgmt.json', import.meta.url)));
const inside = (a, b) => a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h;
const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

// tiers top to bottom; "other" in a column right of every gateways-tier box
{
  const { boxes } = layout(mgmt, 1400);
  const B = (id) => boxes.get(id);
  // log servers and SmartEvent sit on the management's row, after the secondary; gateways below
  assert.equal(B('lab-logserver').y, B('sandbox-lab-gaia').y);
  assert.equal(B('lab-smartevent').y, B('sandbox-lab-gaia').y);
  assert.ok(B('lab-logserver').x > B('lab-secondary-mgmt').x && B('lab-smartevent').x > B('lab-secondary-mgmt').x);
  assert.ok(B('sandbox-lab-gaia').y < B('lab-cluster').y);
  for (const n of mgmt.nodes.filter((x) => x.tier === 'gateways')) assert.ok(B('Tufin_SecureTrack').x > B(n.id).x + B(n.id).w - 1);
  // members inside their cluster box
  assert.ok(inside(B('lab-gw'), B('lab-cluster')) && inside(B('lab-gw2'), B('lab-cluster')));
  // secondary management next to the primary
  assert.equal(B('lab-secondary-mgmt').y, B('sandbox-lab-gaia').y);
  assert.ok(B('lab-secondary-mgmt').x > B('sandbox-lab-gaia').x);
  // every node has a box
  for (const n of mgmt.nodes) assert.ok(boxes.has(n.id), n.id);
}

// layout wraps 300 gateways: inside the width, nothing overlaps, height grows
{
  const nodes = [{ id: 'm', tier: 'management', roles: ['primary_management'], members: [], cluster: null }];
  for (let i = 0; i < 300; i++) nodes.push({ id: 'gw' + i, tier: 'gateways', roles: ['gateway'], members: [], cluster: null });
  const { boxes, height } = layout({ nodes, edges: [] }, 1200);
  const all = [...boxes.values()];
  for (const b of all) assert.ok(b.x >= 0 && b.x + b.w <= 1200, JSON.stringify(b));
  for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) assert.ok(!overlap(all[i], all[j]), `${i} ${j}`);
  assert.ok(height > 1000);
}
// a cluster with many members next to an "other" column: members wrap inside the box, nothing leaves the map
{
  const nodes = [{ id: 'm', tier: 'management', roles: ['primary_management'], members: [], cluster: null },
    { id: 'c', tier: 'gateways', roles: ['cluster'], members: [], cluster: null },
    { id: 'tufin', tier: 'other', roles: ['other'], members: [], cluster: null }];
  for (let i = 0; i < 10; i++) { nodes[1].members.push('mem' + i); nodes.push({ id: 'mem' + i, tier: 'gateways', roles: ['cluster_member'], members: [], cluster: 'c' }); }
  const { boxes, width } = layout({ nodes, edges: [] }, 900);
  const c = boxes.get('c'), t = boxes.get('tufin');
  for (let i = 0; i < 10; i++) assert.ok(inside(boxes.get('mem' + i), c), 'mem' + i);
  assert.ok(c.x + c.w <= t.x, 'cluster runs under the other column');
  for (const b of boxes.values()) assert.ok(b.x + b.w <= width && width <= 900, JSON.stringify(b));
  const mem = [...Array(10).keys()].map((i) => boxes.get('mem' + i));
  for (let i = 0; i < mem.length; i++) for (let j = i + 1; j < mem.length; j++) assert.ok(!overlap(mem[i], mem[j]));
}
// without a management (a log server cpinfo that kept no management copy), servers keep their own row
{
  const nodes = [{ id: 'log', tier: 'servers', roles: ['log_server'], members: [], cluster: null },
    { id: 'gw', tier: 'gateways', roles: ['gateway'], members: [], cluster: null }];
  const { boxes } = layout({ nodes, edges: [] }, 900);
  assert.ok(boxes.get('log').y < boxes.get('gw').y);
}
// MLM map: MDS servers on top; each domain log server right after its domain server on the next row
{
  const mlm = JSON.parse(readFileSync(new URL('./fixtures/topology_mlm.json', import.meta.url)));
  const { boxes } = layout(mlm, 1400);
  const B = (id) => boxes.get(id);
  assert.equal(B('lab-mlm').y, B('lab-mds').y);
  const row = ['Domain_A_Server', 'Domain_A_LogServer', 'Domain_B_Server', 'Domain_B_LogServer'];
  for (const id of row) assert.equal(B(id).y, B('Domain_A_Server').y, id);
  const xs = row.map((id) => B(id).x);
  assert.deepEqual([...xs].sort((a, b) => a - b), xs);
  assert.ok(B('lab-mds').y < B('Domain_A_Server').y);
}
console.log('topology layout ok');
