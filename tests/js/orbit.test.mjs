import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { orbitLayout } from '../../cpinfo_viewer/web/js/orbit.js';

const load = (f) => JSON.parse(readFileSync(new URL(`./fixtures/${f}`, import.meta.url)));
const mgmt = load('topology_mgmt.json');
const mlm = load('topology_mlm.json');
const SIZE = { w: 1400, h: 900 };
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

// the management is the centre; the secondary sits beside it with one link, to the centre
{
  const { center, nodes, links } = orbitLayout(mgmt, SIZE);
  assert.equal(center, 'sandbox-lab-gaia');
  const N = (id) => nodes.get(id);
  assert.equal(N('sandbox-lab-gaia').ring, 'center');
  assert.equal(N('lab-secondary-mgmt').ring, 'beside');
  const sec = links.filter((l) => l.from === 'lab-secondary-mgmt' || l.to === 'lab-secondary-mgmt');
  assert.equal(sec.length, 1);
  assert.deepEqual([sec[0].from, sec[0].to].sort(), ['lab-secondary-mgmt', 'sandbox-lab-gaia']);
  // moons closer than every outer machine
  const c = N(center);
  const moons = [...nodes.values()].filter((n) => n.ring === 'moon');
  const outer = [...nodes.values()].filter((n) => n.ring === 'outer');
  assert.ok(moons.length >= 3 && outer.length >= 2);
  const far = Math.min(...outer.map((n) => dist(n, c)));
  for (const m of moons) assert.ok(dist(m, c) < far, 'moon inside the outer ring');
  assert.ok(dist(N('lab-secondary-mgmt'), c) < Math.min(...moons.map((m) => dist(m, c))), 'beside closer than the moons');
  // cluster members are satellites of their cluster
  for (const id of ['lab-gw', 'lab-gw2']) {
    assert.equal(N(id).ring, 'satellite');
    assert.ok(dist(N(id), N('lab-cluster')) <= 2 * 2 * N('lab-cluster').r + 1, `${id} near its cluster`);
  }
  // the cluster's three edges to the management become one link, labels in KINDS order
  const cl = links.filter((l) => [l.from, l.to].sort().join() === ['lab-cluster', 'sandbox-lab-gaia'].sort().join());
  assert.equal(cl.length, 1);
  assert.deepEqual(cl[0].kinds, ['policy', 'alerts', 'backup_logs']);
  assert.equal(cl[0].label, 'gets policy from, sends alerts to, sends backup logs to');
  for (const n of nodes.values()) assert.ok(Number.isFinite(n.x) && Number.isFinite(n.y) && n.r > 0);
  const all = [...nodes.values()];
  for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) assert.ok(dist(all[i], all[j]) >= all[i].r + all[j].r, `overlap ${i} ${j}`);
}

// policy from a gateway to the secondary is drawn to the primary
{
  const data = { kind: 'management', this: 'p', nodes: [
    { id: 'p', roles: ['primary_management'] }, { id: 's', roles: ['secondary_management'] }, { id: 'g', roles: ['gateway'] }],
  edges: [{ from: 'g', to: 'p', kind: 'policy' }, { from: 'g', to: 'p', kind: 'logs' }, { from: 'g', to: 's', kind: 'policy' },
    { from: 's', to: 'p', kind: 'managed_by' }] };
  const { links } = orbitLayout(data, SIZE);
  const gp = links.filter((l) => l.from === 'g' || l.to === 'g');
  assert.equal(gp.length, 1);
  assert.equal(gp[0].label, 'gets policy from, sends logs to (main)');
  assert.equal(links.filter((l) => l.from === 's' || l.to === 's').length, 1);
}

// MDS map: the MDS is the centre, the MLM and SmartEvent are moons, domains outer
{
  const { center, nodes } = orbitLayout(mlm, SIZE);
  assert.equal(center, 'lab-mds');
  assert.equal(nodes.get('lab-mlm').ring, 'moon');
  assert.equal(nodes.get('lab-sme').ring, 'moon');
  assert.equal(nodes.get('Domain_A_Server').ring, 'outer');
}

// 60 gateways: no two circles overlap
{
  const nodes = [{ id: 'm', roles: ['primary_management'] }, { id: 'l1', roles: ['log_server'] }, { id: 'l2', roles: ['log_server'] }];
  const edges = [];
  for (let i = 0; i < 60; i++) { nodes.push({ id: 'gw' + i, roles: ['gateway'] }); edges.push({ from: 'gw' + i, to: 'm', kind: 'policy' }); }
  const { nodes: P } = orbitLayout({ kind: 'management', this: 'm', nodes, edges }, SIZE);
  const all = [...P.values()];
  for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) {
    assert.ok(dist(all[i], all[j]) >= all[i].r + all[j].r, `overlap ${i} ${j}`);
  }
}

// a single node
{
  const { center, nodes, links } = orbitLayout({ kind: 'gateway', this: 'g', nodes: [{ id: 'g', roles: ['gateway'] }], edges: [] }, SIZE);
  assert.equal(center, 'g');
  assert.ok(Number.isFinite(nodes.get('g').x) && Number.isFinite(nodes.get('g').y));
  assert.deepEqual(links, []);
}

// many machines: the outer ring becomes layered rings with lanes between them, staggered so lines pass through
{
  const nodes = [{ id: 'm', roles: ['primary_management'] }, { id: 'l1', roles: ['log_server'] }];
  const edges = [];
  for (let i = 0; i < 300; i++) { nodes.push({ id: 'gw' + i, roles: ['gateway'] }); edges.push({ from: 'gw' + i, to: 'm', kind: 'policy' }); }
  const { nodes: P } = orbitLayout({ kind: 'management', this: 'm', nodes, edges }, SIZE);
  const c = P.get('m');
  const outer = [...P.values()].filter((n) => n.ring === 'outer');
  const radii = [...new Set(outer.map((n) => Math.round(dist(n, c))))].sort((a, b) => a - b);
  assert.ok(radii.length >= 3, `layered: ${radii.length} rings`);
  for (let i = 1; i < radii.length; i++) assert.ok(radii[i] - radii[i - 1] >= 2 * 22 + 30, 'a lane between rings');
  // far tighter than one ring of 300 (about 300 * 134 / 2pi = 6400)
  assert.ok(radii.at(-1) < 2500, `outermost ring ${radii.at(-1)}`);
  // each node knows its layer, inner first
  assert.equal(Math.min(...outer.map((n) => n.layer)), 0);
  const all = [...P.values()];
  for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) assert.ok(dist(all[i], all[j]) >= all[i].r + all[j].r, `overlap ${i} ${j}`);
  // a line from a machine on the second ring to the centre does not run through a machine of the first
  const ring = (k) => outer.filter((n) => n.layer === k);
  const hits = ring(1).filter((a) => ring(0).some((b) => {
    const t = ((b.x - c.x) * (a.x - c.x) + (b.y - c.y) * (a.y - c.y)) / dist(a, c) ** 2;
    const px = c.x + t * (a.x - c.x), py = c.y + t * (a.y - c.y);
    return t > 0 && t < 1 && Math.hypot(b.x - px, b.y - py) < b.r;
  }));
  assert.equal(hits.length, 0, `${hits.length} lines through first-ring machines`);
}

// a small map keeps one ring
{
  const nodes = [{ id: 'm', roles: ['primary_management'] }];
  for (let i = 0; i < 8; i++) nodes.push({ id: 'gw' + i, roles: ['gateway'] });
  const { nodes: P } = orbitLayout({ kind: 'management', this: 'm', nodes, edges: [] }, SIZE);
  assert.equal(new Set([...P.values()].filter((n) => n.ring === 'outer').map((n) => Math.round(dist(n, P.get('m'))))).size, 1);
}

// clusters sit on a gateway layer and their members share it
{
  const nodes = [{ id: 'm', roles: ['primary_management'] }];
  for (let i = 0; i < 80; i++) nodes.push({ id: 'gw' + i, roles: ['gateway'] });
  for (let c = 0; c < 10; c++) {
    nodes.push({ id: 'cl' + c, roles: ['cluster'], members: ['a' + c, 'b' + c] });
    nodes.push({ id: 'a' + c, roles: ['cluster_member'], cluster: 'cl' + c }, { id: 'b' + c, roles: ['cluster_member'], cluster: 'cl' + c });
  }
  const { nodes: P } = orbitLayout({ kind: 'management', this: 'm', nodes, edges: [] }, SIZE);
  for (let c = 0; c < 10; c++) {
    const cl = P.get('cl' + c);
    assert.equal(cl.ring, 'outer');
    assert.ok(Number.isInteger(cl.layer));
    for (const m of ['a' + c, 'b' + c]) assert.equal(P.get(m).layer, cl.layer, `${m} on its cluster's layer`);
  }
  // a member is nearer its own layer's radius than any other layer's
  const c0 = P.get('m');
  const radius = new Map();
  for (const p of P.values()) if (p.ring === 'outer') radius.set(p.layer, dist(p, c0));
  for (let c = 0; c < 10; c++) for (const m of ['a' + c, 'b' + c]) {
    const d = dist(P.get(m), c0), own = radius.get(P.get(m).layer);
    for (const [k, r] of radius) if (k !== P.get(m).layer) assert.ok(Math.abs(d - own) < Math.abs(d - r), `${m} closer to its layer`);
  }
}

// VSX: the box in the centre, switches and routers as moons, virtual systems outside
{
  const vsx = load('topology_vsx.json');
  const { center, nodes } = orbitLayout(vsx, SIZE);
  assert.equal(center, 'lab-vsx-cluster');
  assert.equal(nodes.get('vsw-ext').ring, 'moon');
  assert.equal(nodes.get('vr-core').ring, 'moon');
  assert.equal(nodes.get('vs-b').ring, 'outer');
  assert.equal(nodes.get('vsbm-a').ring, 'outer');
}
