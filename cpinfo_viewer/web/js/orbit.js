// Orbit layout for the Topology tab: the management (or MDS) in the centre, its secondary right beside it, log
// servers and SmartEvent as close moons, every other machine on an outer ring, cluster members as small satellites
// of their cluster. Edges between the same two machines merge into one labelled link. Pure: no DOM, tested in
// tests/js/orbit.test.mjs.
import { KINDS, ROLE_LABEL, s, worst, domainSummary } from './topology.js';
import { h } from './util.js';

const R = { center: 34, beside: 26, moon: 24, outer: 22, satellite: 13 };
const GAP = 14;
const LABEL_W = 120;    // room for a machine's name under its circle
const BESIDE = new Set(['secondary_management', 'secondary_mds']);
const MOON = new Set(['log_server', 'smartevent', 'mlm', 'mds_server', 'domain_log_server', 'virtual_switch', 'virtual_router']);
// read when called: topology.js imports this module too, so KINDS is not ready while this one loads
const kindOrder = () => KINDS.map(([k]) => k);
const kindText = (k) => (KINDS.find(([x]) => x === k) || [, k])[1];

function pickCenter(data) {
  const by = (role) => data.nodes.find((n) => n.roles.includes(role));
  const dom = data.nodes.find((n) => n.id === data.this && n.roles.includes('domain_server'));
  const n = by('primary_management') || by('mds') || by('vsx_box') || dom || data.nodes.find((x) => x.id === data.this) || data.nodes[0];
  return n ? n.id : null;
}

const ringOf = (n, center) => (n.id === center ? 'center' : n.cluster && n.roles.includes('cluster_member') ? 'satellite'
  : n.roles.some((r) => BESIDE.has(r)) ? 'beside' : n.roles.some((r) => MOON.has(r)) ? 'moon' : 'outer');

// Members of each cluster, in the data's order
function membersOf(data, ring) {
  const m = new Map();
  for (const n of data.nodes) if (ring.get(n.id) === 'satellite') {
    if (!m.has(n.cluster)) m.set(n.cluster, []);
    m.get(n.cluster).push(n.id);
  }
  return m;
}

// Place the nodes of one ring around (cx, cy): the radius fits them all (each takes its width plus a gap of arc),
// spare arc is shared out evenly, and machines of one role sit next to each other. avoid: angles of machines further
// in (and of the secondary); the ring turns to keep its machines as far from those as it can, so lines to the
// centre do not run through them.
function placeRing(list, minRadius, cx, cy, start, eff, out, ringName, avoid = []) {
  if (!list.length) return minRadius;
  const arcs = list.map((n) => Math.max(2 * eff(n), LABEL_W) + GAP);
  const need = arcs.reduce((a, b) => a + b, 0);
  const radius = Math.max(minRadius, need / (2 * Math.PI));
  const spare = (2 * Math.PI * radius - need) / list.length;
  const anglesFrom = (a0) => {
    let a = a0;
    return arcs.map((arc) => { const half = (arc + spare) / 2 / radius; a += half; const mid = a; a += half; return mid; });
  };
  const gap = (x, y) => Math.abs(Math.atan2(Math.sin(x - y), Math.cos(x - y)));
  const slot = 2 * Math.PI / list.length;
  let best = anglesFrom(start);
  if (avoid.length) {
    let bestScore = -1;
    for (let k = 0; k < 24; k++) {
      const as = anglesFrom(start + (k / 24) * slot);
      const score = Math.min(...as.flatMap((a) => avoid.map((b) => gap(a, b))));
      if (score > bestScore + 1e-9) { bestScore = score; best = as; }
    }
  }
  list.forEach((n, i) => out.set(n.id, { x: cx + radius * Math.cos(best[i]), y: cy + radius * Math.sin(best[i]), r: R[ringName], ring: ringName }));
  return radius;
}

// The outer machines, on as many rings as they need: ring k at radius r0 + k * step, with a lane between rings. A
// machine only sits at an angle where its line to the centre clears the moons, the secondary and the ring just
// inside it, so rings interleave and lines run in the gaps (clearing every inner ring would leave almost no room). Each ring takes what
// fits; the last one spreads its machines evenly.
const LANE_R = 40;      // radial lane between rings
const LANE_T = 40;      // extra arc per machine, so lines from further out can pass between machines
function placeLayers(list, r0, cx, cy, eff, out) {
  if (!list.length) return;
  const TAU = 2 * Math.PI;
  const start = -Math.PI / 2;
  const step = 2 * Math.max(...list.map(eff)) + LANE_R;
  // a map that fits on one ring up to twice its minimum radius stays on one ring (room left for the blocked angles)
  const need = 1.25 * list.reduce((a, n) => a + Math.max(2 * eff(n), LABEL_W) + GAP + LANE_T, 0) / TAU;
  if (need <= 2 * r0) r0 = Math.max(r0, need);
  const norm = (a) => ((a - start) % TAU + TAU) % TAU;       // 0..2pi from the start angle
  let rest = list;
  for (let k = 0; rest.length; k++) {
    const rad = r0 + k * step;
    // blocked angles: every placed machine inside this ring, widened by its size (a cluster's includes its members)
    const blocks = [];
    for (const p of out.values()) {
      const d = Math.hypot(p.x - cx, p.y - cy);
      if (d < 1 || d >= rad || (p.ring === 'outer' && p.layer !== k - 1)) continue;    // the moons, secondary and the ring just inside
      const w = Math.asin(Math.min(1, ((p.eff || p.r) + 6) / d));
      const a = norm(Math.atan2(p.y - cy, p.x - cx));
      for (const [lo, hi] of [[a - w, a + w], [a - w + TAU, a + w + TAU], [a - w - TAU, a + w - TAU]]) {
        if (hi > 0 && lo < TAU) blocks.push([Math.max(0, lo), Math.min(TAU, hi)]);
      }
    }
    blocks.sort((x, y) => x[0] - y[0]);
    const free = (c) => { for (const [lo, hi] of blocks) { if (c < lo) return c; if (c <= hi) c = hi + 1e-6; } return c; };
    const half = rest.map((n) => (Math.max(2 * eff(n), LABEL_W) + GAP + LANE_T) / 2 / rad);
    // place as many as fit, spread by factor f; returns the angles (shorter than rest when they did not all fit)
    const tryPlace = (f) => {
      const as = [];
      let cur = 0;
      for (let i = 0; i < rest.length; i++) {
        const c = free(cur + half[i] * f);
        if (c + half[i] * f > TAU + 1e-9) break;
        as.push(c);
        cur = c + half[i] * f;
      }
      return as;
    };
    const total = half.reduce((a, b) => a + 2 * b, 0);
    let angles = null;
    for (let f = Math.max(1, TAU / total); f > 1.0001; f *= 0.92) {
      const as = tryPlace(f);
      if (as.length === rest.length) { angles = as; break; }
    }
    if (!angles) angles = tryPlace(1);
    if (!angles.length) angles = [free(half[0])];          // never loop forever: one machine per ring at least
    angles.forEach((a, i) => {
      const n = rest[i];
      const th = a + start;
      out.set(n.id, { x: cx + rad * Math.cos(th), y: cy + rad * Math.sin(th), r: R.outer, ring: 'outer', layer: k, eff: eff(n) });
    });
    rest = rest.slice(angles.length);
  }
}

const roleSort = (a, b) => a.roles[0].localeCompare(b.roles[0]) || a.id.localeCompare(b.id);

export function orbitLayout(data, { w, h }) {
  const nodes = new Map();
  const center = pickCenter(data);
  if (center === null) return { center, nodes, links: [] };
  const cx = w / 2;
  const cy = h / 2;
  const ring = new Map(data.nodes.map((n) => [n.id, ringOf(n, center)]));
  const members = membersOf(data, ring);
  // a cluster's room on its ring includes its satellites
  const eff = (n) => R[ring.get(n.id)] + (members.has(n.id) ? 2 * R.satellite + 4 : 0);

  nodes.set(center, { x: cx, y: cy, r: R.center, ring: 'center' });
  // secondaries: right of the centre, stacked downwards if there are several
  const beside = data.nodes.filter((n) => ring.get(n.id) === 'beside');
  const bd = Math.max(R.center + R.beside + GAP, LABEL_W);
  const step = 2 * R.beside + 2 * GAP + 24;     // circle plus its name
  beside.forEach((n, i) => nodes.set(n.id, { x: cx + bd, y: cy + i * step, r: R.beside, ring: 'beside' }));
  const besideReach = beside.length ? Math.hypot(bd, (beside.length - 1) * step) + R.beside : R.center;

  const moons = data.nodes.filter((n) => ring.get(n.id) === 'moon').sort(roleSort);
  const moonMin = besideReach + R.moon + 3 * GAP + 24;
  const besideAngles = beside.map((n) => Math.atan2(nodes.get(n.id).y - cy, nodes.get(n.id).x - cx));
  const moonR = placeRing(moons, moonMin, cx, cy, -Math.PI / 2, eff, nodes, 'moon', besideAngles);
  const moonAngles = moons.map((n) => Math.atan2(nodes.get(n.id).y - cy, nodes.get(n.id).x - cx));

  const outer = data.nodes.filter((n) => ring.get(n.id) === 'outer').sort(roleSort);
  const outerEff = outer.length ? Math.max(...outer.map(eff)) : R.outer;
  const outerMin = (moons.length ? moonR + R.moon : besideReach) + outerEff + 4 * R.outer;
  placeLayers(outer, outerMin, cx, cy, eff, nodes);

  // satellites: fanned out from their cluster, away from the centre
  for (const [cl, ids] of members) {
    const c = nodes.get(cl);
    if (!c) { ids.forEach((id) => ring.set(id, 'outer')); continue; }
    const out = Math.atan2(c.y - cy, c.x - cx);
    const d = c.r + R.satellite + 4;
    const step = (2 * R.satellite + 4) / d;
    ids.forEach((id, i) => {
      const a = out + (i - (ids.length - 1) / 2) * step;
      nodes.set(id, { x: c.x + d * Math.cos(a), y: c.y + d * Math.sin(a), r: R.satellite, ring: 'satellite', layer: c.layer });
    });
  }
  // members whose cluster is not on the map are ordinary outer machines (rare); give them a spot
  const lost = data.nodes.filter((n) => !nodes.has(n.id));
  if (lost.length) {
    const far = Math.max(...[...nodes.values()].map((p) => Math.hypot(p.x - cx, p.y - cy) + p.r));
    placeRing(lost, far + 2 * R.outer + GAP, cx, cy, 0, () => R.outer, nodes, 'outer');
  }
  for (const p of nodes.values()) delete p.eff;
  return { center, nodes, links: mergeLinks(data, nodes, center) };
}

// One link per pair of machines. Policy and "managed by" towards a secondary are drawn to the centre instead
// (the secondary already has its one line to the centre), unless they come from the centre itself.
function mergeLinks(data, nodes, center) {
  const pairs = new Map();
  for (const e of data.edges) {
    if (!nodes.has(e.from) || !nodes.has(e.to) || e.from === e.to) continue;
    let to = e.to;
    if ((e.kind === 'policy' || e.kind === 'managed_by') && nodes.get(to).ring === 'beside' && e.from !== center) to = center;
    if (to === e.from) continue;
    const key = [e.from, to].sort().join('\u0000');
    if (!pairs.has(key)) pairs.set(key, { from: e.from, to, kinds: [] });
    const l = pairs.get(key);
    if (!l.kinds.includes(e.kind)) l.kinds.push(e.kind);
  }
  const order = kindOrder();
  const rank = (k) => (order.includes(k) ? order.indexOf(k) : order.length);
  return [...pairs.values()].map((l) => {
    l.kinds.sort((a, b) => rank(a) - rank(b));
    return { ...l, label: l.kinds.map(kindText).join(', ') };
  });
}

// ---------- drawing ----------
const LABELS_ALWAYS = 15;     // up to this many machines every line is labelled; above, only around the hovered/selected one
const load = (key) => { try { return JSON.parse(localStorage.getItem(key) || '{}'); } catch { return {}; } };
const save = (key, pos) => { try { localStorage.setItem(key, JSON.stringify(pos)); } catch {} };

// Draws the orbit map into el. ctx: {key (localStorage key for dragged positions), select(id), onDomain(name),
// vb (kept between redraws)}. state: {hidden: [edge kinds], selected: id}.
export function drawOrbit(el, data, state, ctx) {
  const byId = new Map(data.nodes.map((n) => [n.id, n]));
  const base = orbitLayout(data, { w: 1000, h: 700 });
  const pos = new Map([...base.nodes].map(([id, p]) => [id, { ...p }]));
  for (const [id, xy] of Object.entries(load(ctx.key))) if (pos.has(id) && Array.isArray(xy)) Object.assign(pos.get(id), { x: xy[0], y: xy[1] });
  const many = data.nodes.length > LABELS_ALWAYS;

  const svg = s('svg', { class: 'tp-svg' },
    s('defs', {}, s('marker', { id: 'tp-arrow', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' },
      s('path', { d: 'M0,0 L10,5 L0,10 z', class: 'tp-arrowhead' }))));
  const fit = () => {
    const ps = [...pos.values()];
    const x0 = Math.min(...ps.map((p) => p.x - p.r)) - 90, x1 = Math.max(...ps.map((p) => p.x + p.r)) + 90;
    const y0 = Math.min(...ps.map((p) => p.y - p.r)) - 30, y1 = Math.max(...ps.map((p) => p.y + p.r)) + 40;
    // never zoom a small map in past the size the layout was made for
    const w = Math.max(x1 - x0, 720), hh = Math.max(y1 - y0, 480);
    ctx.vb = [(x0 + x1 - w) / 2, (y0 + y1 - hh) / 2, w, hh];
  };
  if (!ctx.vb) fit();
  const setVb = () => svg.setAttribute('viewBox', ctx.vb.map((v) => v.toFixed(1)).join(' '));
  setVb();

  // guide orbits around the centre
  const c0 = base.nodes.get(base.center);
  // one dashed guide per ring: the moons', then each layer of the outer rings
  const guideRadii = [...new Set([...base.nodes.values()].filter((p) => p.ring === 'moon' || p.ring === 'outer')
    .map((p) => Math.round(Math.hypot(p.x - c0.x, p.y - c0.y))))].sort((a, b) => a - b);
  // the outer layers: radius of each, for hover (pointer distance from the centre picks the layer under it)
  const layerR = new Map();
  for (const p of base.nodes.values()) if (p.ring === 'outer' && !layerR.has(p.layer)) layerR.set(p.layer, Math.hypot(p.x - c0.x, p.y - c0.y));
  const guides = s('g', { class: 'tp-orbits' }, ...guideRadii.map((r) => {
    const k = [...layerR].find(([, lr]) => Math.round(lr) === r)?.[0];
    return s('circle', { r, 'data-layer': k ?? null });
  }));
  let focus = null;           // the hovered gateway layer, or null

  const linksG = s('g');
  const labelsG = s('g');
  const lines = [];
  for (const l of base.links) {
    const kinds = l.kinds.filter((k) => !state.hidden.includes(k));
    if (!kinds.length) continue;
    const text = kinds.map(kindText).join(', ');
    const path = s('path', { class: 'tp-edge tp-link ' + kinds[0], 'data-from': l.from, 'data-to': l.to, 'data-kind': kinds[0], 'marker-end': 'url(#tp-arrow)' },
      s('title', {}, `${l.from} ${text} ${l.to}`));
    const label = s('text', { class: 'tp-ol-label', 'text-anchor': 'middle', 'data-from': l.from, 'data-to': l.to }, text);
    linksG.append(path); labelsG.append(label);
    const layers = new Set([pos.get(l.from).layer, pos.get(l.to).layer].filter((k) => k !== undefined));
    lines.push({ l, path, label, layers });
  }

  const nodesG = s('g');
  const dots = new Map();
  for (const n of data.nodes) {
    const p = pos.get(n.id);
    const cls = ['tp-node', 'ring-' + p.ring, n.roles[0], worst(n) && 'f-' + worst(n), n.this && 'this', n.missing && 'missing', n.foreign && 'foreign',
      n.collected === false && 'uncollected', state.selected === n.id && 'selected'].filter(Boolean).join(' ');
    const name = n.name.length > 22 ? n.name.slice(0, 21) + '…' : n.name;
    const g = s('g', { class: cls, 'data-id': n.id, tabindex: 0, role: 'button' },
      s('circle', { class: 'tp-dot', r: p.r }),
      s('text', { class: 'tp-name', 'text-anchor': 'middle' }, name),
      p.ring === 'satellite' ? null : s('text', { class: 'tp-sub', 'text-anchor': 'middle' }, domainSummary(n) || ROLE_LABEL[n.roles[0]] || n.roles[0]),
      worst(n) ? s('circle', { r: 5, class: 'tp-badge ' + worst(n) }) : null,
      s('title', {}, [n.name, ROLE_LABEL[n.roles[0]], domainSummary(n), n.label, n.roles.includes('domain_server') && n.collected ? 'Double-click to open this domain' : '',
        n.collected === false ? 'Domain files not collected' : '', ...(n.findings || []).map((f) => `${f.level}: ${f.text}`)].filter(Boolean).join('\n')));
    dots.set(n.id, g);
    nodesG.append(g);
    g.onkeydown = (e) => { if (e.key === 'Enter') ctx.select(n.id); };
    g.ondblclick = (e) => { e.stopPropagation(); if (n.roles.includes('domain_server') && n.collected && ctx.onDomain) ctx.onDomain(n.id); };
    g.onpointerenter = () => highlight(n.id);
    g.onpointerleave = () => highlight(state.selected);
    dragNode(g, n.id);
  }

  function place() {
    for (const [id, g] of dots) {
      const p = pos.get(id);
      const [dot, name, sub, badge] = [g.querySelector('.tp-dot'), g.querySelector('.tp-name'), g.querySelector('.tp-sub'), g.querySelector('.tp-badge')];
      dot.setAttribute('cx', p.x); dot.setAttribute('cy', p.y);
      name.setAttribute('x', p.x); name.setAttribute('y', p.y + p.r + 13);
      if (sub) { sub.setAttribute('x', p.x); sub.setAttribute('y', p.y + p.r + 25); }
      if (badge) { badge.setAttribute('cx', p.x + p.r * 0.72); badge.setAttribute('cy', p.y - p.r * 0.72); }
    }
    guides.setAttribute('transform', `translate(${pos.get(base.center).x},${pos.get(base.center).y})`);
    for (const { l, path, label } of lines) {
      const a = pos.get(l.from), b = pos.get(l.to);
      const d = Math.hypot(b.x - a.x, b.y - a.y) || 1, ux = (b.x - a.x) / d, uy = (b.y - a.y) / d;
      const x1 = a.x + ux * a.r, y1 = a.y + uy * a.r, x2 = b.x - ux * (b.r + 2), y2 = b.y - uy * (b.r + 2);
      path.setAttribute('d', `M${x1.toFixed(1)},${y1.toFixed(1)} L${x2.toFixed(1)},${y2.toFixed(1)}`);
      label.setAttribute('x', ((x1 + x2) / 2).toFixed(1)); label.setAttribute('y', ((y1 + y2) / 2 - 4).toFixed(1));
    }
  }
  let hoverId = null;
  function highlight(id) {
    hoverId = id;
    for (const { l, path, label, layers } of lines) {
      const on = !!id && (l.from === id || l.to === id);
      const inLayer = focus !== null && layers.has(focus);
      label.classList.toggle('on', !many || on || inLayer);
      path.classList.toggle('hot', on || inLayer);
      path.classList.toggle('out-layer', focus !== null && layers.size > 0 && !inLayer);
    }
  }
  // Hovering a gateway layer: its machines, cluster members and lines stand out, the other layers dim.
  function focusLayer(k) {
    if (k === focus) return;
    focus = k;
    svg.classList.toggle('layer-focus', k !== null);
    for (const [id, g] of dots) {
      const lk = pos.get(id).layer;
      g.classList.toggle('in-layer', k !== null && lk === k);
      g.classList.toggle('out-layer', k !== null && lk !== undefined && lk !== k);
    }
    for (const c of guides.children) c.classList.toggle('on', k !== null && c.dataset.layer === String(k));
    highlight(hoverId);
  }
  if (layerR.size > 1) {
    const gaps = [...layerR.values()].sort((a, b) => a - b);
    const half = gaps.length > 1 ? Math.min(...gaps.slice(1).map((r, i) => r - gaps[i])) / 2 : 40;
    // a layer reacts only on its ring: within its machines' circles of the guide line, never the empty space between rings
    const dotR = Math.max(...[...base.nodes.values()].filter((p) => p.ring === 'outer').map((p) => p.r));
    const tol = Math.min(half, dotR + 4);
    svg.addEventListener('pointermove', (e) => {
      if (e.buttons) return;                          // dragging or panning
      const p = toSvg(e), c = pos.get(base.center);
      const d = Math.hypot(p.x - c.x, p.y - c.y);
      let k = null;
      for (const [lk, r] of layerR) if (Math.abs(d - r) <= tol) k = lk;
      focusLayer(k);
    });
    svg.addEventListener('pointerleave', () => focusLayer(null));
  }

  // ---- pointer: drag a machine (a cluster brings its members), pan the background, wheel to zoom ----
  const toSvg = (e) => { const m = svg.getScreenCTM(); return m ? new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse()) : { x: e.clientX, y: e.clientY }; };
  function dragNode(g, id) {
    g.onpointerdown = (e) => {
      if (e.button !== 0) return;
      e.stopPropagation();
      g.setPointerCapture(e.pointerId);
      const start = toSvg(e);
      const moving = [id, ...data.nodes.filter((n) => n.cluster === id && pos.get(n.id).ring === 'satellite').map((n) => n.id)];
      const from = moving.map((m) => ({ ...pos.get(m) }));
      let moved = false;
      g.onpointermove = (ev) => {
        const p = toSvg(ev);
        const dx = p.x - start.x, dy = p.y - start.y;
        if (!moved && Math.hypot(dx, dy) < 3) return;
        moved = true;
        moving.forEach((m, i) => Object.assign(pos.get(m), { x: from[i].x + dx, y: from[i].y + dy }));
        place();
      };
      g.onpointerup = () => {
        g.onpointermove = g.onpointerup = null;
        if (!moved) { ctx.select(id); return; }
        const keep = load(ctx.key);
        for (const m of moving) keep[m] = [pos.get(m).x, pos.get(m).y];
        save(ctx.key, keep);
      };
    };
  }
  svg.onpointerdown = (e) => {
    if (e.button !== 0) return;
    svg.setPointerCapture(e.pointerId);
    const sx = e.clientX, sy = e.clientY, v0 = [...ctx.vb];
    const scale = ctx.vb[2] / (svg.clientWidth || 1);
    let moved = false;
    svg.onpointermove = (ev) => {
      if (!moved && Math.hypot(ev.clientX - sx, ev.clientY - sy) < 3) return;
      moved = true;
      ctx.vb = [v0[0] - (ev.clientX - sx) * scale, v0[1] - (ev.clientY - sy) * scale, v0[2], v0[3]];
      setVb();
    };
    svg.onpointerup = () => { svg.onpointermove = svg.onpointerup = null; if (!moved) ctx.select(null); };
  };
  svg.addEventListener('wheel', (e) => {
    e.preventDefault();
    const p = toSvg(e);
    const k = Math.min(4, Math.max(0.25, Math.exp(e.deltaY * 0.0015)));
    const [x, y, w, hh] = ctx.vb;
    if ((w * k > 20000 && k > 1) || (w * k < 80 && k < 1)) return;
    ctx.vb = [p.x - (p.x - x) * k, p.y - (p.y - y) * k, w * k, hh * k];
    setVb();
  }, { passive: false });

  const tools = h('div', { class: 'tp-orbit-tools' },
    h('button', { class: 'btn small', type: 'button', title: 'Fit the whole map in view', onclick: () => { fit(); setVb(); } }, 'Fit'),
    h('button', { class: 'btn small', type: 'button', title: 'Put every machine back where the layout placed it (forgets your dragging, in this browser)',
      onclick: () => { save(ctx.key, {}); for (const [id, p] of base.nodes) Object.assign(pos.get(id), { x: p.x, y: p.y }); place(); fit(); setVb(); } }, 'Reset layout'),
    h('span', { class: 'muted small' }, 'Drag machines, drag the background to pan, wheel to zoom'));
  svg.append(guides, linksG, labelsG, nodesG);
  el.append(h('div', { class: 'tp-orbit' + (many ? ' many' : '') }, tools, svg));
  place();
  highlight(state.selected);
}
