// Topology tab: a tiered map of the Check Point machines a cpinfo knows (GET /api/entries/{eid}/topology).
// layout() is pure (tested in tests/js/topology.test.mjs); renderTopology() draws it as SVG.
import { h, clear, prefs } from './util.js';
import { drawOrbit } from './orbit.js';
import { TYPES, typeCounts, filterMap, focusOf } from './topofilter.js';

const W = 156, H = 48, GAP = 26, ROW = 74, M = 20, HEAD = 24, PAD = 10;
const TIERS = ['mds', 'management', 'servers', 'gateways'];
const ROLE_ORDER = ['mds', 'secondary_mds', 'mlm', 'mds_server', 'domain_server', 'domain_log_server', 'primary_management', 'secondary_management', 'smartevent', 'log_server',
  'vsx_box', 'virtual_switch', 'virtual_router', 'vs_bridge', 'virtual_system', 'cluster', 'cluster_member', 'gateway', 'copy', 'other'];

export const KINDS = [
  ['policy', 'gets policy from'], ['logs', 'sends logs to (main)'], ['alerts', 'sends alerts to'],
  ['backup_logs', 'sends backup logs to'], ['managed_by', 'managed by'], ['hosted_on', 'hosted on'],
  ['opsec_host', 'runs on host'], ['wrp', 'WRP link to'],
];
export const ROLE_LABEL = {
  mds: 'MDS', secondary_mds: 'Secondary MDS', mlm: 'MLM', mds_server: 'MDS server (MLM or secondary)',
  domain_server: 'Domain server', domain_log_server: 'Domain log server', primary_management: 'Management',
  secondary_management: 'Secondary management', smartevent: 'SmartEvent', log_server: 'Log server',
  cluster: 'Cluster', cluster_member: 'Cluster member', gateway: 'Gateway', copy: 'Check Point machine (copy)', other: 'Other with SIC',
  vsx_box: 'VSX box', virtual_switch: 'Virtual Switch', virtual_router: 'Virtual Router', vs_bridge: 'VS in bridge mode',
  virtual_system: 'Virtual System',
};

const rank = (n) => ROLE_ORDER.indexOf(n.roles[0]);

// Box sizes: a cluster holds its members under a header, side by side, wrapping to the width it has.
function size(members, maxW) {
  if (!members.length) return { w: W, h: H, cols: 0 };
  const cols = Math.max(1, Math.min(members.length, Math.floor((maxW - PAD) / (W + PAD))));
  return { w: Math.max(W, cols * (W + PAD) + PAD), h: HEAD + Math.ceil(members.length / cols) * (H + PAD), cols };
}

// Place items left to right, wrapping at maxW, rows centred. Returns the y below the last row.
function rows(items, x0, maxW, y, put) {
  let row = [], rowW = 0, rowH = 0;
  const flush = () => {
    let x = x0 + Math.max(0, (maxW - rowW) / 2);
    for (const it of row) { put(it, x, y); x += it.w + GAP; }
    y += rowH + ROW; row = []; rowW = 0; rowH = 0;
  };
  for (const it of items) {
    const need = (row.length ? GAP : 0) + it.w;
    if (row.length && rowW + need > maxW) flush();
    rowW += (row.length ? GAP : 0) + it.w; rowH = Math.max(rowH, it.h); row.push(it);
  }
  if (row.length) flush();
  return y;
}

export function layout(data, width) {
  const nodes = data.nodes || [];
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const boxes = new Map();
  const others = nodes.filter((n) => n.tier === 'other');
  const colW = others.length ? W + 2 * M : 0;
  const mainW = Math.max(W + 2 * M, width - colW);
  const inCluster = (n) => n.cluster && byId.has(n.cluster);
  // with a management on the map, log servers and SmartEvent sit on its row (after the secondary), so a gateway's
  // policy line never runs past a log server on its way up
  const hasMgmt = nodes.some((n) => n.tier === 'management');
  const rowOf = (n) => (hasMgmt && n.tier === 'servers' ? 'management' : n.tier);
  // a server managed by a domain server sits right after it (a domain log server next to its domain)
  const anchor = new Map();
  for (const e of data.edges || []) {
    const to = byId.get(e.to);
    if (e.kind === 'managed_by' && to && to.roles[0] === 'domain_server' && byId.has(e.from)) anchor.set(e.from, e.to);
  }
  const order = (list) => {
    const base = list.filter((n) => !anchor.has(n.id) || !list.some((x) => x.id === anchor.get(n.id)))
      .sort((a, b) => rank(a) - rank(b));
    const out = [];
    for (const n of base) {
      out.push(n);
      for (const m of list) if (anchor.get(m.id) === n.id) out.push(m);
    }
    return out;
  };
  let y = M;
  for (const tier of TIERS) {
    const items = order(nodes.filter((n) => rowOf(n) === tier && !inCluster(n)))
      .map((n) => { const mem = (n.members || []).filter((m) => byId.has(m)); return { n, mem, ...size(mem, mainW - 2 * M) }; });
    if (!items.length) continue;
    y = rows(items, M, mainW - 2 * M, y, (it, x, yy) => {
      boxes.set(it.n.id, { x, y: yy, w: it.w, h: it.h });
      it.mem.forEach((m, i) => boxes.set(m, { x: x + PAD + (i % it.cols) * (W + PAD), y: yy + HEAD + Math.floor(i / it.cols) * (H + PAD), w: W, h: H }));
    });
  }
  let oy = M;
  for (const n of others) { boxes.set(n.id, { x: mainW + M, y: oy, w: W, h: H }); oy += H + GAP; }
  for (const n of nodes) if (!boxes.has(n.id)) { boxes.set(n.id, { x: M, y, w: W, h: H }); y += H + ROW; }   // cluster member of a missing cluster etc.
  const right = Math.max(0, ...[...boxes.values()].map((b) => b.x + b.w + M));
  return { boxes, height: Math.max(y - ROW + M + H, oy + M), width: Math.max(mainW + colW, right) };
}

const SVGNS = 'http://www.w3.org/2000/svg';
export function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) el.setAttribute(k, v);
  for (const k of kids) if (k !== null && k !== undefined) el.append(typeof k === 'string' ? document.createTextNode(k) : k);
  return el;
}

// "1 gateway, 2 findings" for a collected domain on an MDS map (its own map's counts); '' otherwise
export function domainSummary(n) {
  const hasVs = n.vsid !== null && n.vsid !== undefined && n.vsid > 0;
  if (n.foreign && n.domain) return hasVs ? `VS ${n.vsid}, managed by ${n.domain}` : `VSX box in ${n.domain}`;   // VSX, another domain's
  if (hasVs) return `${ROLE_LABEL[n.roles[0]]}, VS ${n.vsid}`;
  const m = n.summary;
  if (!m) return '';
  const parts = [m.gateways && plural(m.gateways, 'gateway'), m.clusters && plural(m.clusters, 'cluster'), m.findings && plural(m.findings, 'finding')].filter(Boolean);
  return parts.join(', ') || 'no gateways';
}

export function worst(n) {
  for (const lvl of ['error', 'warn', 'note']) if ((n.findings || []).some((f) => f.level === lvl)) return lvl;
  return '';
}

// Line from a's edge to b's edge: vertical curves between rows, horizontal within a row.
function path(a, b) {
  const ac = { x: a.x + a.w / 2, y: a.y + a.h / 2 }, bc = { x: b.x + b.w / 2, y: b.y + b.h / 2 };
  if (Math.abs(ac.y - bc.y) < Math.max(a.h, b.h) / 2) {
    const [l, r] = ac.x < bc.x ? [a, b] : [b, a];
    const y1 = l.y + l.h / 2, y2 = r.y + r.h / 2, x1 = l.x + l.w, x2 = r.x;
    const p = `M${x1},${y1} C${x1 + 30},${y1} ${x2 - 30},${y2} ${x2},${y2}`;
    return ac.x < bc.x ? p : `M${x2},${y2} C${x2 - 30},${y2} ${x1 + 30},${y1} ${x1},${y1}`;
  }
  const down = ac.y < bc.y;
  const y1 = down ? a.y + a.h : a.y, y2 = down ? b.y : b.y + b.h, dy = (y2 - y1) / 2;
  return `M${ac.x},${y1} C${ac.x},${y1 + dy} ${bc.x},${y2 - dy} ${bc.x},${y2}`;
}

const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

// state: {hidden: [edge kinds], selected: node id, view: 'tiers' | 'orbit', hideTypes: [machine types], q: search text,
// problems: bool}; onState(state) saves it; openPath(path) opens a section. opts: {key: localStorage key for dragged orbit positions, onDomain(name): open a collected domain}.
export function renderTopology(el, data, state, onState, openPath, opts = {}) {
  clear(el);
  if (!state.view) state.view = prefs.get().topoView || 'tiers';
  state.hideTypes = state.hideTypes || [];
  // clicking the selected machine again unselects it; clicking the background clears
  const select = (id) => { state.selected = id && state.selected !== id ? id : null; onState(state); draw(); };
  const orbitCtx = { key: opts.key || 'cpv.orbit.-', onDomain: opts.onDomain, vb: null, select };
  let shown = data;            // the map minus the hidden machine types
  const byId = new Map(data.nodes.map((n) => [n.id, n]));
  const fc = data.findings_count || {};
  const summary = [fc.error && plural(fc.error, 'error'), fc.warn && plural(fc.warn, 'warning'), fc.note && plural(fc.note, 'note')]
    .filter(Boolean).join(', ') || 'No SIC findings';
  const hasProblems = !!(fc.error || fc.warn);
  const problemsBtn = h('button', { class: 'btn small tp-summary ' + (fc.error ? 'error' : fc.warn ? 'warn' : '') + (state.problems ? ' on' : ''), type: 'button',
    disabled: !hasProblems, 'aria-pressed': String(!!state.problems),
    title: hasProblems ? 'Show only the machines with SIC errors or warnings (the list is in the side panel)' : '',
    onclick: () => { state.problems = !state.problems; problemsBtn.classList.toggle('on', state.problems); problemsBtn.setAttribute('aria-pressed', String(state.problems)); onState(state); applyFocus(); drawPanel(); } }, summary);
  const search = h('input', { class: 'field tp-search', type: 'search', placeholder: 'Find a machine (name or IP)', 'aria-label': 'Find a machine on the map', value: state.q || '' });
  search.oninput = () => { state.q = search.value; if (state.selected) { state.selected = null; draw(); } else applyFocus(); onState(state); };
  const counts = typeCounts(data);
  const types = h('div', { class: 'tp-types' }, h('span', { class: 'muted' }, 'Show'), ...TYPES.map(([k, label]) => {
    const box = h('input', { type: 'checkbox', disabled: !counts[k] });
    box.checked = !state.hideTypes.includes(k);
    box.onchange = () => { state.hideTypes = box.checked ? state.hideTypes.filter((x) => x !== k) : [...state.hideTypes, k]; onState(state); draw(); };
    return h('label', { class: 'check' + (counts[k] ? '' : ' muted'), title: counts[k] ? '' : 'None on this map' }, box, `${label} (${counts[k]})`);
  }));
  const legend = h('div', { class: 'tp-legend' }, ...KINDS.filter(([k]) => data.edges.some((e) => e.kind === k)).map(([k, label]) => {
    const box = h('input', { type: 'checkbox' });
    box.checked = !state.hidden.includes(k);
    box.onchange = () => { state.hidden = box.checked ? state.hidden.filter((x) => x !== k) : [...state.hidden, k]; onState(state); draw(); };
    return h('label', { class: 'check' }, box, s('svg', { width: 34, height: 10 }, s('line', { x1: 2, y1: 5, x2: 32, y2: 5, class: 'tp-edge ' + k })), label);
  }));
  const views = h('div', { class: 'row tp-views', role: 'group', 'aria-label': 'Map style' }, ...[['tiers', 'Tiers'], ['orbit', 'Orbit']].map(([v, label]) =>
    h('button', { class: 'btn small' + (state.view === v ? ' on' : ''), type: 'button', 'data-view': v, 'aria-pressed': String(state.view === v), onclick: () => setView(v) }, label)));
  function setView(v) {
    state.view = v;
    prefs.set({ topoView: v });
    onState(state);
    for (const b of views.children) { b.classList.toggle('on', b.dataset.view === v); b.setAttribute('aria-pressed', String(b.dataset.view === v)); }
    draw();
  }
  const map = h('div', { class: 'tp-map' });
  const panel = h('div', { class: 'tp-panel' });
  el.append(h('div', { class: 'tp' },
    h('div', { class: 'tp-top' }, h('b', {}, data.title), problemsBtn, views, search, legend, types),
    ...(data.notes || []).map((t) => h('div', { class: 'muted tp-note' }, t)),
    h('div', { class: 'tp-body' }, map, panel)));

  function draw() {
    map.classList.toggle('orbit', state.view === 'orbit');
    shown = filterMap(data, state.hideTypes);
    if (state.view === 'orbit') { drawOrbit(clear(map), shown, state, orbitCtx); applyFocus(); drawPanel(); return; }
    const width = Math.max(600, map.clientWidth || 900);
    const { boxes, height, width: w } = layout(shown, width);
    const svg = s('svg', { class: 'tp-svg', width: w, height, viewBox: `0 0 ${w} ${height}` },
      s('defs', {}, s('marker', { id: 'tp-arrow', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' },
        s('path', { d: 'M0,0 L10,5 L0,10 z', class: 'tp-arrowhead' }))));
    const nodesG = s('g');
    for (const n of shown.nodes) {
      const b = boxes.get(n.id);
      const isCluster = n.roles[0] === 'cluster' && (n.members || []).some((m) => byId.has(m));
      const cls = ['tp-node', 'tier-' + n.tier, n.roles[0], worst(n) && 'f-' + worst(n), n.this && 'this', n.missing && 'missing', n.foreign && 'foreign',
        state.selected === n.id && 'selected'].filter(Boolean).join(' ');
      const sub = n.missing && !n.foreign ? 'not in this cpinfo' : domainSummary(n) || [ROLE_LABEL[n.roles[0]], n.state, n.ip].filter(Boolean).join('  ');
      const g = s('g', { class: cls, 'data-id': n.id, tabindex: 0, role: 'button' },
        s('rect', { x: b.x, y: b.y, width: b.w, height: b.h, rx: 6 }),
        s('text', { x: b.x + 8, y: b.y + 17, class: 'tp-name' }, n.name.length > 21 ? n.name.slice(0, 20) + '…' : n.name),
        isCluster ? null : s('text', { x: b.x + 8, y: b.y + 35, class: 'tp-sub' }, sub.length > 25 ? sub.slice(0, 24) + '…' : sub),
        worst(n) ? s('circle', { cx: b.x + b.w - 10, cy: b.y + 10, r: 5, class: 'tp-badge ' + worst(n) }) : null,
        s('title', {}, [n.name, ROLE_LABEL[n.roles[0]], domainSummary(n), n.label, ...(n.findings || []).map((f) => `${f.level}: ${f.text}`)].filter(Boolean).join('\n')));
      g.onclick = (e) => { e.stopPropagation(); select(n.id); };
      g.onkeydown = (e) => { if (e.key === 'Enter') g.onclick(e); };
      if (isCluster) nodesG.prepend(g); else nodesG.append(g);    // members draw on top of their cluster box
    }
    const edgesG = s('g');
    for (const e of shown.edges) {
      if (state.hidden.includes(e.kind) || !boxes.has(e.from) || !boxes.has(e.to)) continue;
      const label = (KINDS.find(([k]) => k === e.kind) || [, e.kind])[1];
      edgesG.append(s('path', { d: path(boxes.get(e.from), boxes.get(e.to)), class: 'tp-edge ' + e.kind, 'marker-end': 'url(#tp-arrow)',
        'data-kind': e.kind, 'data-from': e.from, 'data-to': e.to }, s('title', {}, `${e.from} ${label} ${e.to}${e.label ? ' (' + e.label + ')' : ''}\n(${e.source})`)));
    }
    svg.append(edgesG, nodesG);
    svg.onclick = () => select(null);
    clear(map).append(svg);
    applyFocus();
    drawPanel();
  }

  // Dim everything but the searched or selected machines and their connections (or the machines with problems)
  function applyFocus() {
    const svg = map.querySelector('svg.tp-svg');
    if (!svg) return;
    const f = focusOf(shown, state);
    svg.classList.toggle('focusing', !!f);
    for (const g of svg.querySelectorAll('.tp-node')) {
      g.classList.toggle('dim', !!f && !f.nodes.has(g.dataset.id));
      g.classList.toggle('seed', !!f && f.seeds.has(g.dataset.id));
    }
    for (const p of svg.querySelectorAll('[data-from]')) {
      const on = !!f && f.edge(p.dataset.from, p.dataset.to);
      p.classList.toggle('dim', !!f && !on);
      p.classList.toggle('lit', on);
    }
    const found = f && !state.selected && (state.q || '').trim() ? f.seeds.size : null;
    search.classList.toggle('none', found === 0);
    search.title = found === null ? '' : found === 0 ? 'No machine matches' : `${found} found`;
  }

  // With nothing selected the panel lists every machine with a SIC error or warning, errors first; click one to select it.
  function drawProblems() {
    const rank = { error: 0, warn: 1 };
    const probs = data.nodes.filter((x) => rank[worst(x)] !== undefined).sort((a, b) => rank[worst(a)] - rank[worst(b)] || a.name.localeCompare(b.name));
    clear(panel).append(
      h('h3', {}, 'Problems', h('span', { class: 'muted' }, `  ${probs.length}`)),
      probs.length ? h('ul', { class: 'tp-problems' }, ...probs.map((x) => h('li', { class: worst(x) },
        h('button', { class: 'btn link', type: 'button', title: 'Select it on the map', onclick: () => select(x.id) }, x.name),
        shown.nodes.some((m) => m.id === x.id) ? null : h('span', { class: 'muted' }, ' (hidden by Show)'),
        h('div', { class: 'muted' }, ...(x.findings || []).filter((f) => f.level !== 'note').map((f) => h('div', {}, h('b', {}, f.level), ' ', f.text))))))
        : h('div', { class: 'muted' }, 'No SIC errors or warnings.'),
      h('p', { class: 'muted' }, 'Click a machine for its details and SIC checks; click it again to unselect.'));
  }

  // A VSX device: its VS ID, managing domain, policy, interfaces, WRPs and routes (from local.vsall), and its own capture
  function vsxFacts(n) {
    const list = (title, rows, fmt) => [h('h4', {}, title), rows.length ? h('ul', { class: 'tp-links mono' }, ...rows.map((r) => h('li', {}, fmt(r))))
      : h('div', { class: 'muted' }, 'None')];
    const name = (v) => (data.nodes.find((x) => x.vsid === v) || {}).name || `VS ${v}`;
    return h('div', {},
      h('table', { class: 'tp-facts' },
        h('tr', {}, h('th', {}, 'VS ID'), h('td', {}, String(n.vsid))),
        h('tr', {}, h('th', {}, 'Managed by'), h('td', {}, n.domain || h('span', { class: 'muted' }, 'not in this cpinfo'), n.foreign ? ' (another domain)' : '')),
        h('tr', {}, h('th', {}, 'Policy'), h('td', {}, n.policy || h('span', { class: 'muted' }, 'none'))),
        n.members && n.members.length ? h('tr', {}, h('th', {}, 'Members'), h('td', {}, n.members.join(', '))) : null),
      n.vsid === 0 || data.kind !== 'vsx' ? null : n.collected
        ? (opts.onPart ? h('button', { class: 'btn small', type: 'button', onclick: () => opts.onPart(n.vsid) }, `Show the VS ${n.vsid} capture`) : null)
        : h('div', { class: 'muted' }, `Nothing of VS ${n.vsid} in this entry (cpinfo_collect.sh takes every virtual device's commands and logs).`),
      ...(data.kind !== 'vsx' ? [] : [
      ...list('Interfaces', n.interfaces || [], (i) => [i.dev, i.ip && `${i.ip}/${i.mask}`, i.vlan && '(VLAN)'].filter(Boolean).join('  ')),
      ...list('WRP links', n.wrps || [], (w) => `${w.dev} ${w.ip || ''} to ${w.to === null || w.to === undefined ? '?' : name(w.to)}`),
      ...list('Routes', n.routes || [], (r) => `${r.dest}/${r.mask} via ${r.dev}`)]));
  }

  function drawPanel() {
    const n = byId.get(state.selected);
    if (!n) { drawProblems(); return; }
    const src = (p) => p ? h('button', { class: 'btn link mono tp-src', type: 'button', title: 'Open this file', onclick: () => openPath(p) }, p) : h('span', { class: 'muted' }, 'not in this cpinfo');
    const sicRow = (label, v, where) => h('tr', {}, h('th', {}, label), h('td', { class: 'mono' }, v || h('span', { class: 'muted' }, where)));
    const links = data.edges.filter((e) => e.from === n.id || e.to === n.id);
    clear(panel).append(...[
      h('h3', {}, n.name, n.this ? h('span', { class: 'muted' }, '  (this machine)') : null),
      h('div', {}, n.roles.map((r) => ROLE_LABEL[r] || r).join(', ')),
      n.label ? h('div', { class: 'muted' }, n.label) : null,
      h('table', { class: 'tp-facts' },
        h('tr', {}, h('th', {}, 'IP'), h('td', { class: 'mono' }, n.ip || '')),
        h('tr', {}, h('th', {}, 'Version'), h('td', {}, n.version || '')),
        n.state ? h('tr', {}, h('th', {}, 'Cluster state'), h('td', {}, n.state)) : null,
        n.is_global ? h('tr', {}, h('th', {}, 'Global'), h('td', {}, 'Object from the Global domain')) : null,
        h('tr', {}, h('th', {}, 'Class'), h('td', { class: 'mono' }, n.cls || ''))),
      n.vsid !== null && n.vsid !== undefined ? vsxFacts(n) : null,
      h('h4', {}, 'SIC'),
      h('table', { class: 'tp-facts' },
        sicRow('Object (sic_name)', n.sic && n.sic.name, n.missing ? 'not in this cpinfo' : 'empty'),
        sicRow('Registry (MySICname)', n.sic && n.sic.registry, n.this ? 'not found' : 'only on the machine itself'),
        sicRow('Certificate (SIC session cache)', n.sic && n.sic.session_cert, 'not in this cpinfo'),
        sicRow('Connection state (object, as of the last SIC setup)', n.sic && n.sic.state, ''),
        sicRow('Error code (object, last SIC operation)', n.sic && n.sic.error_code, ''),
        n.sic && n.sic.last_modified ? sicRow('Object last changed', n.sic.last_modified, '') : null,
        sicRow('Logged since then', n.sic && n.sic.evidence && n.sic.evidence.text,
          n.third_party ? 'not a Check Point machine: no SIC' : 'nothing about SIC')),
      h('h4', {}, 'Findings'),
      (n.findings || []).length ? h('ul', { class: 'tp-findings' }, ...n.findings.map((f) => h('li', { class: f.level },
        h('b', {}, f.level), ` (check ${f.check}) `, f.text, h('div', {}, src(f.source))))) : h('div', { class: 'muted' }, 'None'),
      h('h4', {}, 'Links'),
      links.length ? h('ul', { class: 'tp-links' }, ...links.map((e) => h('li', {},
        `${e.from} ${(KINDS.find(([k]) => k === e.kind) || [, e.kind])[1]} ${e.to}${e.label ? ' (' + e.label + ')' : ''}`, h('div', {}, src(e.source))))) : h('div', { class: 'muted' }, 'None'),
      h('h4', {}, 'Source'), src(n.source)].filter(Boolean));
  }

  draw();
  let lastW = map.clientWidth;
  const ro = new ResizeObserver(() => { if (state.view !== 'orbit' && Math.abs(map.clientWidth - lastW) > 24) { lastW = map.clientWidth; draw(); } });
  ro.observe(map);
  return () => ro.disconnect();
}
