// Topology tab: which machines the "Show" checkboxes hide, and what stays lit when a machine is searched for,
// selected, or the problems view is on (everything else dims). Pure, shared by Tiers and Orbit, tested in
// tests/js/topofilter.test.mjs.
export const TYPES = [['gateway', 'Single gateways'], ['cluster', 'Clusters'], ['vsx', 'VSX and virtual devices'],
  ['log', 'Log servers'], ['sme', 'SmartEvent']];
const VSX = ['vsx_box', 'virtual_switch', 'virtual_router', 'virtual_system', 'vs_bridge'];
const MANAGEMENT = ['mds', 'secondary_mds', 'mlm', 'mds_server', 'domain_server', 'primary_management', 'secondary_management'];

// The checkbox a machine falls under, or null for machines that are always shown (management servers, others)
export function typeOf(n) {
  const r = n.roles || [];
  if (r.some((x) => MANAGEMENT.includes(x))) return null;
  if (r.some((x) => VSX.includes(x))) return 'vsx';
  if (n.vsx && (r.includes('gateway') || r.includes('cluster') || r.includes('cluster_member'))) return 'vsx';
  if (r[0] === 'cluster' || r[0] === 'cluster_member') return 'cluster';
  if (r[0] === 'gateway') return 'gateway';
  if (r.includes('smartevent')) return 'sme';
  if (r.includes('log_server') || r.includes('domain_log_server')) return 'log';
  return null;
}

export function typeCounts(data) {
  const c = Object.fromEntries(TYPES.map(([k]) => [k, 0]));
  for (const n of data.nodes) { const t = typeOf(n); if (t && !(t === 'cluster' && n.roles[0] === 'cluster_member')) c[t]++; }
  return c;
}

// The map without the hidden types' machines and their lines (the same object when nothing is hidden)
export function filterMap(data, hide) {
  if (!hide || !hide.length) return data;
  const gone = new Set(data.nodes.filter((n) => hide.includes(typeOf(n))).map((n) => n.id));
  if (!gone.size) return data;
  return { ...data, nodes: data.nodes.filter((n) => !gone.has(n.id)), edges: data.edges.filter((e) => !gone.has(e.from) && !gone.has(e.to)) };
}

const pair = (a, b) => (a < b ? `${a}\u0000${b}` : `${b}\u0000${a}`);
const isCentre = (n) => (n.roles || []).some((r) => r === 'primary_management' || r === 'mds');

// What stays lit: null (nothing chosen), or {seeds: the chosen machines, nodes: what stays lit, edge(a, b): whether
// the line between a and b stays lit}. A selection wins over the search. A chosen management server stays alone
// (everything connects to it). A cluster brings its members, a member its cluster. problems: machines with an
// error or a warning.
export function focusOf(data, { selected = null, q = '', problems = false } = {}) {
  const byId = new Map(data.nodes.map((n) => [n.id, n]));
  const text = (q || '').trim().toLowerCase();
  let seeds;
  if (selected && byId.has(selected)) seeds = [selected];
  else if (text) seeds = data.nodes.filter((n) => (n.name || n.id).toLowerCase().includes(text) || (n.ip || '').includes(text)).map((n) => n.id);
  else if (problems) {
    const ids = data.nodes.filter((n) => (n.findings || []).some((f) => f.level === 'error' || f.level === 'warn')).map((n) => n.id);
    return { seeds: new Set(ids), nodes: new Set(ids), edge: () => false };
  } else return null;
  const nodes = new Set();
  const lit = new Set();
  const group = (id) => {
    const n = byId.get(id);
    const out = [id, ...(n.members || []).filter((m) => byId.has(m))];
    if (n.cluster && byId.has(n.cluster)) out.push(n.cluster);
    return out;
  };
  for (const s of seeds) {
    if (isCentre(byId.get(s))) { nodes.add(s); continue; }
    const mine = new Set(group(s));
    mine.forEach((id) => nodes.add(id));
    for (const e of data.edges) {
      const [a, b] = mine.has(e.from) ? [e.from, e.to] : mine.has(e.to) ? [e.to, e.from] : [null, null];
      if (a === null || !byId.has(b)) continue;
      nodes.add(b);
      lit.add(pair(a, b));
    }
  }
  return { seeds: new Set(seeds), nodes, edge: (a, b) => lit.has(pair(a, b)) };
}
