// The hidden dev page (#/dev, only when the server runs with CPV_DEV_PAGE=1), for whoever runs the server: what it is
// doing now, what went wrong, where the disk goes, the last 30 days, and how much disk an upload or a team needs.
import { h, clear, fmtBytes } from './util.js';

const REFRESH_MS = 10000;
const MB = 1024 ** 2, GB = 1024 ** 3;
let timer = null;

const ms = (v) => (v == null ? '-' : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`);
const num = (v) => (v == null ? '-' : Number(v).toLocaleString());
const some = (n, one, many = one + 's') => `${num(n)} ${n === 1 ? one : many}`;
const ago = (s) => (s < 3600 ? `${Math.round(s / 60)} min` : s < 86400 * 2 ? `${(s / 3600).toFixed(1)} h` : `${(s / 86400).toFixed(1)} days`);
const sum = (rows, f) => rows.reduce((a, r) => a + (r[f] || 0), 0);

// ---------- capacity: pure arithmetic, tested in tests/js/dev.test.mjs ----------
/** What `count` uploads of `bytes` each take: ready when all are indexed; free: the disk to have free beforehand, as
 * the last ones index (jobs at a time) while the rest are ready. kind: a row of the server's capacity.kinds. */
export function uploadCost({ bytes, count, kind, jobs }) {
  const ready = bytes * kind.ready * count;
  return { ready, free: ready + bytes * (kind.peak - kind.ready) * Math.min(count, jobs) };
}

/** The partition a team needs: users x live entries each, plus the kept ones, room for the largest entries to index,
 * a share given a full index (counted as doubling it), 20% spare and the 1 GB the server keeps free. */
export function partition({ users, each, entry, kept, peak, jobs, full }) {
  const entries = users * each + kept;
  return { entries, bytes: (entries * entry + jobs * peak) * (1 + full / 100) * 1.2 + GB };
}

/** What sharing repeated text saves, in one line. */
export const sharedText = (st) => `Each text is stored once: ${fmtBytes(st.stored_bytes)} instead of ${fmtBytes(st.stored_bytes_unshared)}.`;

// ---------- drawing ----------
function tile(label, value, sub) {
  return h('div', { class: 'dev-tile' }, h('div', { class: 'dev-tile-label' }, label),
    h('div', { class: 'dev-tile-value' }, value), h('div', { class: 'dev-tile-sub' }, sub || ''));
}

function table(cols, rows, empty) {
  if (!rows.length) return h('p', { class: 'muted' }, empty);
  return h('table', { class: 'grid dev-table' },
    h('thead', {}, h('tr', {}, ...cols.map(([label, , right]) => h('th', { class: right ? 'num' : '' }, label)))),
    h('tbody', {}, ...rows.map((r) => h('tr', {}, ...cols.map(([, get, right]) => h('td', { class: right ? 'num' : '' }, get(r)))))));
}

// One bar per day; days with no value stay empty
function bars(title, days, get, fmt, say = (d) => fmt(get(d))) {
  const values = days.map((d) => get(d) || 0);
  const max = Math.max(1, ...values);
  const w = 100 / days.length;
  const svgEl = (tag, attrs) => { const e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
  const svg = svgEl('svg', { viewBox: '0 0 100 30', preserveAspectRatio: 'none', class: 'dev-bars', role: 'img', 'aria-label': title });
  days.forEach((d, i) => {
    const bh = (values[i] / max) * 28;
    const r = svgEl('rect', { x: i * w + w * 0.12, width: w * 0.76, y: 30 - bh, height: Math.max(bh, values[i] ? 0.6 : 0) });
    const t = svgEl('title', {});
    t.textContent = `${d.day}: ${get(d) == null ? 'not measured' : say(d)}`;
    r.append(t);
    svg.append(r);
  });
  return h('div', { class: 'dev-chart' }, h('h3', {}, title), svg,
    h('div', { class: 'dev-chart-axis muted' }, h('span', {}, days[0].day.slice(5)), h('span', {}, `most: ${fmt(max)}`), h('span', {}, 'today')));
}

const section = (title, note, ...kids) => h('section', { class: 'dev-sec' }, h('h2', {}, title), h('p', { class: 'muted dev-note' }, note), ...kids);

/** Bring `old` to what `now` shows, changing only what differs: a tooltip, a selection or a field being typed in stays. */
export function morph(old, now) {
  if (old.nodeType !== now.nodeType || old.nodeName !== now.nodeName) { old.replaceWith(now); return; }
  if (old.nodeType === 3) { if (old.data !== now.data) old.data = now.data; return; }
  for (const a of [...old.attributes]) if (!now.hasAttribute(a.name)) old.removeAttribute(a.name);
  for (const a of now.attributes) if (old.getAttribute(a.name) !== a.value) old.setAttribute(a.name, a.value);
  const a = [...old.childNodes], b = [...now.childNodes];
  b.forEach((n, i) => (a[i] ? morph(a[i], n) : old.append(n)));
  a.slice(b.length).forEach((n) => n.remove());
}

function monitor(s) {
  const q = s.queue;
  const sp = s.space;
  const partsTotal = sum(sp.parts, 'bytes') || 1;
  const parts = sp.parts.filter((p) => p.bytes).map((p, i) => ({ ...p, i }));
  const generic = sum(s.days, 'generic');
  return [
    h('div', { class: 'dev-tiles' },
      tile('Open browsers', num(s.browsers), 'tabs open now'),
      tile('Index queue', q.waiting ? `${num(q.waiting)} waiting` : q.indexing ? 'Working' : 'Idle', `${num(q.indexing)} indexing, ${num(q.searching)} building search`),
      tile('CPU', `${Math.round(s.cpu_percent)}%`, `100% is one of ${s.cpus} cores${s.workers ? `; with ${some(s.workers, 'index worker')}` : ''}`),
      tile('Memory', fmtBytes(s.memory_bytes), `server${s.workers ? ' and workers' : ''}, up ${ago(s.uptime_s)}`),
      tile('Free disk', fmtBytes(s.disk.free), `of ${fmtBytes(s.disk.total)}`),
      tile('Search', s.search.n ? ms(s.search.p50_ms) : '-', s.search.n ? `slowest 5% over ${ms(s.search.p95_ms)}; ${num(s.search.cut)} of ${num(s.search.n)} hit the time limit` : 'no searches since the start')),
    section('Problems', 'Uploads and indexing that failed, and requests the server could not answer. The last 20 are kept.',
      table([['When', (p) => p.at], ['What', (p) => p.what], ['Reason', (p) => p.reason]], s.problems, 'None.'),
      generic ? h('p', { class: 'muted' }, `${some(generic, 'upload')} in 30 days came in as a plain log collection because the format was not recognised.`) : null),
    section('Space', `The data folder holds ${fmtBytes(sp.total)}. ${sharedText(sp.store)}`,
      h('div', { class: 'dev-stack', role: 'img', 'aria-label': 'Disk use by part' }, ...parts.map((p) => h('span', {
        class: `dev-stack-part p${p.i % 8}`, title: `${p.part}: ${fmtBytes(p.bytes)}`, style: { flexGrow: String(p.bytes / partsTotal) } }))),
      h('div', { class: 'dev-cols' },
        table([['Part', (p) => h('span', {}, h('i', { class: `dev-swatch p${p.i % 8}` }), p.part)], ['Size', (p) => fmtBytes(p.bytes), true],
          ['Share', (p) => `${Math.round(100 * p.bytes / partsTotal)}%`, true]], parts, 'Nothing stored yet.'),
        table([['Largest entries', (e) => e.name], ['Size', (e) => fmtBytes(e.bytes), true]], sp.largest, 'No entries yet.'))),
    section('Last 30 days', `${some(sum(s.days, 'archives'), 'archive')} and ${some(sum(s.days, 'files'), 'single file')} received (${fmtBytes(sum(s.days, 'bytes'))}): `
      + `${num(sum(s.days, 'added'))} added, ${num(sum(s.days, 'failed'))} failed.`,
    h('div', { class: 'dev-cols' }, bars('Data folder size', s.days, (d) => d.disk_bytes, fmtBytes),
      bars('Uploads received', s.days, (d) => d.received, num, (d) => `${num(d.received)} received, ${num(d.failed)} failed, ${fmtBytes(d.bytes)}`))),
  ];
}

// The calculator is drawn once: its inputs are the person's, its ratios and defaults follow the server's
function capacity(first) {
  let s = first;
  const cap = () => s.space.capacity;
  const field = (label, value, unit, attrs = {}) => {
    const input = h('input', { class: 'field', type: 'number', min: '0', step: 'any', value: String(value), ...attrs });
    return { input, get: () => Math.max(0, Number(input.value) || 0), el: h('label', { class: 'dev-field' }, h('span', {}, label), h('span', { class: 'row' }, input, unit ? h('span', { class: 'muted' }, unit) : null)) };
  };
  const size = field('Upload size', Math.max(1, Math.round((cap().upload_bytes || 250 * MB) / MB)), 'MB');
  const count = field('How many', 1, '', { step: '1', min: '1' });
  const kind = h('select', { class: 'field' }, cap().kinds.map((k) => h('option', { value: k.key }, k.label)));
  const users = field('People', 10, '', { step: '1' });
  const each = field('Live entries each', 3, '', { step: '1' });
  const entry = field('Average entry', ((cap().entry_bytes || 1.4 * GB) / GB).toFixed(2), 'GB');
  const peak = field('Largest while indexing', 7.5, 'GB');
  const full = field('With a full index', 10, '%');
  const out1 = h('p', { class: 'dev-answer', role: 'status' }), out2 = h('p', { class: 'dev-answer', role: 'status' });
  const rows = h('div', {});
  const picked = () => cap().kinds.find((k) => k.key === kind.value);
  const draw = () => {
    const c = uploadCost({ bytes: size.get() * MB, count: count.get(), kind: picked(), jobs: cap().jobs });
    const fits = c.free <= s.disk.free - GB;
    clear(out1).append(h('strong', {}, fmtBytes(Math.round(c.ready))), ' once ready, ', h('strong', {}, fmtBytes(Math.round(c.free))), ' free needed while indexing. ',
      h('span', { class: fits ? 'muted' : 'bad' }, fits ? `Fits: ${fmtBytes(s.disk.free)} is free.` : `Does not fit: ${fmtBytes(s.disk.free)} is free.`));
    const p = partition({ users: users.get(), each: each.get(), entry: entry.get() * GB, kept: cap().kept, peak: peak.get() * GB, jobs: cap().jobs, full: full.get() });
    clear(out2).append('A partition of ', h('strong', {}, fmtBytes(Math.round(p.bytes))), ` for ${num(p.entries)} entries. `,
      h('span', { class: 'muted' }, `Includes the ${some(cap().kept, 'entry', 'entries')} marked Keep, ${cap().jobs} indexing at once and 20% spare.`));
  };
  const from = (n, measured, word) => (measured ? some(n, word) : 'estimate');
  const ratios = () => table([['Kind of upload', (k) => k.label], ['Once ready', (k) => `${k.ready.toFixed(1)} x`, true], ['From', (k) => from(k.n, k.ready_measured, 'upload')],
    ['While indexing', (k) => `${k.peak.toFixed(1)} x`, true], ['From', (k) => from(k.peak_n, k.peak_measured, 'index run')]], cap().kinds, '');
  for (const x of [size, count, users, each, entry, peak, full]) x.input.addEventListener('input', draw);
  kind.addEventListener('change', draw);
  const use = h('button', { class: 'btn small', type: 'button', onclick: () => {
    entry.input.value = (size.get() * MB * picked().ready / GB).toFixed(2);
    peak.input.value = (size.get() * MB * picked().peak / GB).toFixed(2);
    draw();
  } }, 'Use the upload above');
  const el = section('Capacity', 'How much disk uploads take. Change the numbers to try other cases.',
    h('h3', {}, 'An upload'), h('div', { class: 'dev-form' }, size.el, h('label', { class: 'dev-field' }, h('span', {}, 'Kind'), kind), count.el), out1,
    h('h3', {}, 'A team'), h('div', { class: 'dev-form' }, users.el, each.el, entry.el, peak.el, full.el, use), out2,
    h('details', { class: 'dev-ratios' }, h('summary', {}, 'Sizes behind this, as times the upload'), rows,
      h('p', { class: 'muted' }, 'Measured here once a kind has 3 uploads of 5 MB or more; until then an estimate from a busier server. Once ready is the median, with charts opened; while indexing is the most seen.')));
  const update = (next) => { s = next; clear(rows).append(ratios()); draw(); };
  update(s);
  return { el, update };
}

export async function render(root) {
  const live = h('div', { class: 'dev-live' }, h('p', { class: 'muted' }, 'Loading...'));
  const head = h('div', { class: 'dev-head' }, h('h1', {}, 'Server'), h('p', { class: 'muted' }, 'Counts only: no addresses or names of people. Refreshes every 10 seconds.'));
  const note = h('p', { class: 'bad', role: 'status', hidden: true });
  const page = h('div', { class: 'page dev' }, head, note, live);
  clear(root).append(page);
  let cap = null;
  const load = async () => {
    if (document.hidden) return;
    let s;
    try {
      const r = await fetch('/api/dev/stats');
      if (!r.ok) throw new Error(`the server answered ${r.status}`);
      s = await r.json();
    } catch (e) {
      note.hidden = false;
      note.textContent = `The numbers below are not updating: ${e.message}`;
      return;
    }
    note.hidden = true;
    morph(live, h('div', { class: 'dev-live' }, ...monitor(s)));
    if (cap) cap.update(s); else { cap = capacity(s); page.append(cap.el); }
  };
  await load();
  clearInterval(timer);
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
