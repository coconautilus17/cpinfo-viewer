// The hidden dev page (#/dev, only when the server runs with CPV_DEV_PAGE=1): space, resources, uploads, speed
// and use, refreshed every 10 s while it is showing. Counts only: no addresses, names or ids.
import { h, clear, fmtBytes } from './util.js';

const REFRESH_MS = 10000;
let timer = null;

const ms = (v) => (v == null ? '-' : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`);
const pct = (v) => (v == null ? '-' : `${Math.round(v * 100)}%`);
const num = (v) => (v == null ? '-' : Number(v).toLocaleString());
const ago = (s) => (s < 3600 ? `${Math.round(s / 60)} min` : s < 86400 * 2 ? `${(s / 3600).toFixed(1)} h` : `${(s / 86400).toFixed(1)} days`);

function tile(label, value, sub) {
  return h('div', { class: 'dev-tile' }, h('div', { class: 'dev-tile-label' }, label),
    h('div', { class: 'dev-tile-value' }, value), sub ? h('div', { class: 'dev-tile-sub' }, sub) : null);
}

function table(cols, rows, empty = 'Nothing yet.') {
  if (!rows.length) return h('p', { class: 'muted' }, empty);
  return h('table', { class: 'grid dev-table' },
    h('thead', {}, h('tr', {}, ...cols.map(([label, , right]) => h('th', { class: right ? 'num' : '' }, label)))),
    h('tbody', {}, ...rows.map((r) => h('tr', {}, ...cols.map(([, get, right]) => h('td', { class: right ? 'num' : '' }, get(r)))))));
}

// A small bar chart (one bar per value), with the largest value and the first and last labels under it
function bars(values, labels, fmt = num) {
  const max = Math.max(1, ...values);
  const w = 100 / Math.max(values.length, 1);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 100 30');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('class', 'dev-bars');
  values.forEach((v, i) => {
    const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    const bh = (v / max) * 28;
    r.setAttribute('x', String(i * w + w * 0.12));
    r.setAttribute('width', String(w * 0.76));
    r.setAttribute('y', String(30 - bh));
    r.setAttribute('height', String(Math.max(bh, v ? 0.6 : 0)));
    const t = document.createElementNS('http://www.w3.org/2000/svg', 'title');
    t.textContent = `${labels[i]}: ${fmt(v)}`;
    r.append(t);
    svg.append(r);
  });
  return h('div', { class: 'dev-chart' }, svg,
    h('div', { class: 'dev-chart-axis muted' }, h('span', {}, labels[0] || ''), h('span', {}, `max ${fmt(max)}`), h('span', {}, labels[labels.length - 1] || '')));
}

function section(title, note, ...kids) {
  return h('section', { class: 'dev-sec' }, h('h2', {}, title), note ? h('p', { class: 'muted dev-note' }, note) : null, ...kids);
}

/** The shared text tile and the Space note: the section store is already the shared size, so the saving is said
 * once, on disk (compressed) and in text (raw). */
export function sharedText(st) {
  return {
    value: `${fmtBytes(st.stored_bytes_unshared - st.stored_bytes)} on disk`,
    note: `${fmtBytes(st.raw_bytes_unshared - st.raw_bytes)} of text · ${num(st.pieces)} stored pieces, ${num(st.uses)} uses`,
    storeNote: `the section store is ${fmtBytes(st.stored_bytes)}, would be ${fmtBytes(st.stored_bytes_unshared)} unshared`,
  };
}

function view(s) {
  const r = s.resources;
  const today = s.uploads.today;
  const sp = s.space;
  const shared = sharedText(sp.store);
  const kinds = (obj) => Object.entries(obj).sort((a, b) => b[1] - a[1]).map(([k, n]) => ({ k, n }));
  const days = s.uploads.days;
  const short = (d) => d.slice(5);
  const growth = days.filter((d) => d.disk_bytes != null);

  const tiles = h('div', { class: 'dev-tiles' },
    tile('Open browsers', num(s.browsers.open), `tabs seen in the last ${s.browsers.window_s} s`),
    tile('Added today', `${num(today.archives)} archives`, `${num(today.files)} single files, ${fmtBytes(today.bytes)}`),
    tile('Data on disk', fmtBytes(sp.total), `${fmtBytes(sp.disk.free)} free on the disk`),
    tile('Shared text saves', shared.value, shared.note),
    tile('Server process', `${r.cpu_percent}% CPU`, `${r.memory_bytes ? fmtBytes(r.memory_bytes) : '-'} memory, up ${ago(r.uptime_s)}`),
    tile('Text cache', pct(r.cache.hit_rate), `${fmtBytes(r.cache.bytes)} of ${fmtBytes(r.cache.max_bytes)} used`),
    tile('Index queue', `${num(r.queue.waiting)} waiting`, `${r.queue.indexing} indexing, ${r.queue.search_building} building search`));

  const partsTotal = sp.parts.reduce((a, p) => a + p.bytes, 0) || 1;
  const stack = h('div', { class: 'dev-stack', role: 'img', 'aria-label': 'Disk use by part' },
    ...sp.parts.filter((p) => p.bytes).map((p, i) => h('span', {
      class: `dev-stack-part p${i % 8}`, title: `${p.part}: ${fmtBytes(p.bytes)}`, style: { flexGrow: String(p.bytes / partsTotal) } })));
  const legendRows = sp.parts.map((p, i) => ({ ...p, i }));

  return [
    h('div', { class: 'dev-head' }, h('h1', {}, 'Dev page'),
      h('p', { class: 'muted' }, `cpinfo-owl v${r.version}. On because CPV_DEV_PAGE is set. Counts only: no addresses, names or ids. `
        + 'Refreshes every 10 seconds.')),
    tiles,
    section('Space', `Everything in the data folder: ${fmtBytes(sp.total)}. Each text is stored once: ${shared.storeNote}.`,
    stack,
    h('div', { class: 'dev-cols' },
      table([['Part', (p) => h('span', {}, h('i', { class: `dev-swatch p${p.i % 8}` }), p.part)], ['Size', (p) => fmtBytes(p.bytes), true],
        ['Share', (p) => pct(p.bytes / partsTotal), true]], legendRows),
      table([['Largest entries', (e) => e.name], ['Kind', (e) => e.kind], ['Size', (e) => fmtBytes(e.bytes), true]], sp.largest)),
    growth.length > 1 ? h('div', {}, h('h3', {}, 'Data folder size, last 30 days'),
      bars(growth.map((d) => d.disk_bytes), growth.map((d) => short(d.day)), fmtBytes)) : null),
    section('Uploads', today.generic ? `${today.generic} upload(s) today were not recognised and became a generic Log collection: `
      + 'formats worth supporting next.' : 'Archives and single files added, as uploads or as logs added to an entry.',
    h('div', { class: 'dev-cols' },
      h('div', {}, h('h3', {}, 'Added per day, last 30 days'), bars(days.map((d) => d.archives + d.files), days.map((d) => short(d.day)))),
      table([['Kind (today)', (x) => x.k], ['Count', (x) => num(x.n), true]], kinds(today.kinds), 'Nothing added today.'),
      table([['Kind (30 days)', (x) => x.k], ['Count', (x) => num(x.n), true]], kinds(s.uploads.kinds_30d))),
    h('h3', {}, `Failures today: ${num(today.failures)}`),
    table([['When', (f) => f.at], ['Step', (f) => f.action], ['Reason shown to the user', (f) => f.reason]],
      s.uploads.recent_failures, 'No failures since the server started.')),
    section('Speed', 'Since the server started. Index stages per MB of upload; searches per cpinfo searched.',
      h('div', { class: 'dev-cols' },
        table([['Index stage', (x) => x.k], ['Runs', (x) => num(x.v.n), true], ['Median', (x) => (x.v.p50_s == null ? '-' : `${x.v.p50_s} s`), true],
          ['Per MB', (x) => (x.v.secs_per_mb == null ? '-' : `${x.v.secs_per_mb} s`), true]],
        Object.entries(s.index.stages).map(([k, v]) => ({ k, v }))),
        table([['Search', (x) => x.k], ['Runs', (x) => num(x.v.n), true], ['Median', (x) => ms(x.v.p50_ms), true],
          ['95%', (x) => ms(x.v.p95_ms), true], ['Cut by the time limit', (x) => num(x.v.cut), true]],
        Object.entries(s.search.modes).map(([k, v]) => ({ k, v })))),
      h('h3', {}, 'Requests per minute, last hour'),
      bars(s.requests.per_minute.map((m) => m.n), s.requests.per_minute.map((m) => new Date(m.minute * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }))),
      h('div', { class: 'dev-cols' },
        table([['Slowest endpoints (95%)', (x) => h('span', { class: 'mono' }, x.route)], ['Calls', (x) => num(x.n), true], ['Median', (x) => ms(x.p50_ms), true],
          ['95%', (x) => ms(x.p95_ms), true]], s.requests.routes.slice(0, 10)),
        table([['Endpoints answering errors', (x) => h('span', { class: 'mono' }, x.route)], ['4xx', (x) => num(x['4xx']), true], ['5xx', (x) => num(x['5xx']), true]],
          s.requests.routes.filter((x) => x['4xx'] || x['5xx']).sort((a, b) => (b['5xx'] - a['5xx']) || (b['4xx'] - a['4xx'])), 'No error answers.'))),
    section('Use', 'How often each view was opened since the server started, counted from the requests it makes.',
      table([['View', (x) => x.k], ['Opened', (x) => num(x.n), true]], kinds(s.use))),
  ];
}

export async function render(root) {
  const page = h('div', { class: 'page dev' }, h('p', { class: 'muted' }, 'Loading...'));
  clear(root).append(page);
  const load = async () => {
    if (document.hidden) return;
    try {
      const s = await (await fetch('/api/dev/stats')).json();
      clear(page).append(...view(s).filter(Boolean));
    } catch (e) {
      clear(page).append(h('p', { class: 'muted' }, 'Could not load the dev numbers: ' + e.message));
    }
  };
  await load();
  timer = setInterval(load, REFRESH_MS);
}

export function destroy() {
  clearInterval(timer);
  timer = null;
}

// Each tab says it is open every 25 s, with a random id it keeps for itself (sessionStorage: one tab, one id).
export function startHeartbeat() {
  let tab = sessionStorage.getItem('cpv.tab');
  if (!tab) { tab = crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36); sessionStorage.setItem('cpv.tab', tab); }
  const beat = () => fetch('/api/dev/beat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tab }) }).catch(() => {});
  beat();
  setInterval(beat, 25000);
}
