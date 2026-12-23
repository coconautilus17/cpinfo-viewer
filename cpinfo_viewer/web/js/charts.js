// Small SVG time-series charts for CPView history. No libraries; colours come from CSS variables.
import { wallParts, offsetAt } from './timewin.js';
const NS = 'http://www.w3.org/2000/svg';
// 20 colours far enough apart to tell lines apart; past 20 the same colours come back dashed
const PALETTE = ['var(--acc)', 'var(--ink)', '#2f7fd1', '#2f8f4e', '#b4540a', '#8a3ffc', '#d12771', '#0f9b9b', '#7a6447', '#5f6168',
  '#e6a800', '#6cc04a', '#c2185b', '#00838f', '#9e7cf0', '#ef6c00', '#1565c0', '#8d6e63', '#43a047', '#d81b60'];
const DASHES = [null, '6 3', '2 3', '8 3 2 3'];

// plot area inside each chart's SVG: the wheel zoom maps the pointer to a time with the same margins
export const CHART_MARGIN = { l: 70, r: 14, t: 10, b: 24 };

export function seriesColor(i, first = null) {
  return i === 0 && first ? first : PALETTE[i % PALETTE.length];
}

export function seriesDash(i) {
  return DASHES[Math.floor(i / PALETTE.length) % DASHES.length];
}

// Tooltip rows: numbers largest first (the busy core is never cut off), text in its own order; at most max shown,
// the rest counted.
export function tooltipRows(rows, max = 12) {
  const num = rows.every(([, v]) => typeof v === 'number');
  const sorted = num ? [...rows].sort((a, b) => b[1] - a[1]) : rows;
  return { shown: sorted.slice(0, max), more: Math.max(0, sorted.length - max) };
}

// Split a series where no sample came for more than twice its usual interval: no sample, no line.
export function splitGaps(points, factor = 2) {
  if (points.length < 3) return points.length ? [points] : [];
  const gaps = [];
  for (let i = 1; i < points.length; i++) gaps.push(points[i][0] - points[i - 1][0]);
  const usual = [...gaps].sort((a, b) => a - b)[gaps.length >> 1] || 1;
  const out = [[points[0]]];
  for (let i = 1; i < points.length; i++) {
    if (points[i][0] - points[i - 1][0] > factor * usual) out.push([]);
    out[out.length - 1].push(points[i]);
  }
  return out;
}

// Draw a dot on every sample when a series has few in view, so sparse data does not look continuous.
export function showDots(inView) { return inView <= 100; }

// Time-axis ticks on whole time steps, aligned to the display zone (offset: its UTC offset in seconds).
const TIME_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 3 * 3600, 6 * 3600, 12 * 3600,
  86400, 2 * 86400, 7 * 86400, 14 * 86400, 30 * 86400];
export function timeTicks(lo, hi, n, offset = 0) {
  if (hi <= lo) return [lo];
  const step = TIME_STEPS.find((s) => (hi - lo) / s <= n) || TIME_STEPS[TIME_STEPS.length - 1];
  const out = [];
  for (let v = Math.ceil((lo + offset) / step) * step - offset; v <= hi; v += step) out.push(v);
  return out;
}

const zoneOffset = (t, tz) => (tz ? offsetAt(t, tz) : -new Date(t * 1000).getTimezoneOffset() * 60);

function el(tag, attrs = {}, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
}

export function unitOf(column, table = '') {
  const c = column.toLowerCase();
  if (/bits/.test(c)) return 'bits';
  if (/bytes|_mem$|mem_|^real_|^swap_|^disk_(total|used|free)|kernel_mem|virt_mem|ram/.test(c) || /MEMORY/.test(table)) return 'bytes';
  if (/usage|percent|utilization|_pct|idl_time|usr_time|sys_time|io_wait/.test(c)) return '%';
  return '';
}

export function fmtValue(v, unit) {
  if (typeof v !== 'number' || !isFinite(v)) return String(v);
  const abs = Math.abs(v);
  if (unit === 'bytes' || unit === 'bits') {
    const k = 1024, u = unit === 'bytes' ? ['B', 'KB', 'MB', 'GB', 'TB'] : ['b', 'Kb', 'Mb', 'Gb', 'Tb'];
    let i = 0, x = abs;
    while (x >= k && i < u.length - 1) { x /= k; i++; }
    return (v < 0 ? '-' : '') + (i ? x.toFixed(x < 10 ? 1 : 0) : x) + ' ' + u[i];
  }
  if (unit === '%') return (Math.round(v * 10) / 10) + '%';
  if (abs >= 1e9) return (v / 1e9).toFixed(1) + 'G';
  if (abs >= 1e6) return (v / 1e6).toFixed(1) + 'M';
  if (abs >= 1e4) return (v / 1e3).toFixed(1) + 'K';
  return String(Math.round(v * 100) / 100);
}

export function fmtTime(t, span, tz) {
  const w = wallParts(t, tz);
  const p = (x) => String(x).padStart(2, '0');
  const hm = `${p(w.h)}:${p(w.mi)}`;
  return span >= 86400 ? `${p(w.d)}/${p(w.mo)} ${hm}` : (span < 60 ? `${hm}:${p(w.s)}` : hm);
}

/** Series ordered by their highest number inside [start, end], largest first, each with .peak (null when it has
 * none there); series with no numbers (text) keep their order, after the others. */
export function byPeak(series, start, end) {
  const withPeak = series.map((s, i) => {
    let peak = null;
    for (const [t, v] of s.points) if (t >= start && t <= end && typeof v === 'number' && (peak === null || v > peak)) peak = v;
    return { s, i, peak };
  });
  return withPeak.sort((a, b) => (a.peak === null) - (b.peak === null) || (b.peak ?? 0) - (a.peak ?? 0) || a.i - b.i)
    .map(({ s, peak }) => Object.assign(s, { peak }));
}

// The point closest in time to t; points are sorted by time.
export function nearest(points, t) {
  if (!points.length) return null;
  let lo = 0, hi = points.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (points[mid][0] < t) lo = mid; else hi = mid; }
  return Math.abs(points[lo][0] - t) <= Math.abs(points[hi][0] - t) ? points[lo] : points[hi];
}

function niceTicks(lo, hi, n) {
  if (hi === lo) return [lo];
  const step0 = (hi - lo) / n;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0) || step0;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(v);
  return out;
}

// Draw one chart. data = {kind, series:[{id, points:[[t,v]]}]}; opts = {start, end, unit, type, color, onZoom}
export function drawChart(container, data, opts) {
  const W = Math.max(320, container.clientWidth), H = opts.height || 170;
  const M = CHART_MARGIN;
  const iw = W - M.l - M.r, ih = H - M.t - M.b;
  const svg = el('svg', { width: W, height: H, class: 'chart', role: 'img', 'aria-label': opts.title || 'chart' });
  const { start, end } = opts;
  const span = Math.max(1, end - start);
  const X = (t) => M.l + ((t - start) / span) * iw;
  const isText = data.kind === 'text' || opts.type === 'Marker';
  const scatter = opts.type === 'Scatter';
  // time axis: whole time steps; seconds only when the step is under a minute
  const xt = timeTicks(start, end, Math.max(2, Math.floor(iw / 110)), zoneOffset(start, opts.tz));
  const tickSpan = xt.length > 1 ? xt[1] - xt[0] : span;
  for (const t of xt) {
    svg.append(el('line', { x1: X(t), x2: X(t), y1: M.t, y2: M.t + ih, class: 'grid' }));
    svg.append(el('text', { x: X(t), y: H - 6, class: 'tick', 'text-anchor': 'middle' }, fmtTime(t, span >= 86400 ? span : tickSpan, opts.tz)));
  }
  svg.append(el('line', { x1: M.l, x2: M.l + iw, y1: M.t + ih, y2: M.t + ih, class: 'axis' }));
  let Y = null;
  if (!isText) {
    let lo = Infinity, hi = -Infinity;
    for (const s of data.series) for (const [t, v] of s.points) if (t >= start && t <= end && typeof v === 'number') { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    if (!isFinite(lo)) { lo = 0; hi = 1; }
    if (lo > 0 && lo < hi * 0.5) lo = 0;
    if (opts.unit === '%') { lo = Math.min(lo, 0); hi = Math.max(hi, 1); }
    if (hi === lo) hi = lo + 1;
    Y = (v) => M.t + ih - ((v - lo) / (hi - lo)) * ih;
    for (const v of niceTicks(lo, hi, 4)) {
      svg.append(el('line', { x1: M.l, x2: M.l + iw, y1: Y(v), y2: Y(v), class: 'grid' }));
      svg.append(el('text', { x: M.l - 6, y: Y(v) + 4, class: 'tick', 'text-anchor': 'end' }, fmtValue(v, opts.unit)));
    }
  }
  const clip = el('clipPath', { id: 'c' + Math.random().toString(36).slice(2) });
  clip.append(el('rect', { x: M.l, y: M.t - 4, width: iw, height: ih + 8 }));
  svg.append(clip);
  const plot = el('g', { 'clip-path': `url(#${clip.id})` });
  svg.append(plot);
  const lines = new Map();      // series id -> its drawn elements, for the hover highlight
  data.series.forEach((s, i) => {
    const color = s.color || seriesColor(i, opts.color);   // a colour set by the caller (stable across filters) wins
    s.color = color;
    const dash = s.dash !== undefined ? s.dash : seriesDash(i);
    if (isText) {
      const laneY = M.t + 10 + (i % Math.max(1, Math.floor(ih / 22))) * 22;
      for (const [t, v] of s.points) {
        if (t < start || t > end) continue;
        plot.append(el('line', { x1: X(t), x2: X(t), y1: M.t, y2: M.t + ih, stroke: color, 'stroke-dasharray': '2 3', class: 'mark' }));
        plot.append(el('circle', { cx: X(t), cy: laneY, r: 4, fill: color }));
        plot.append(el('text', { x: X(t) + 6, y: laneY + 4, class: 'lbl' }, String(v)));
      }
    } else {
      const pts = s.points.filter(([t, v]) => t >= start - span && t <= end + span && typeof v === 'number');
      if (!pts.length) return;
      const g = el('g', { class: 'series' });
      if (!scatter) {
        for (const seg of splitGaps(pts)) {
          if (seg.length > 1) g.append(el('polyline', { points: seg.map(([t, v]) => `${X(t).toFixed(1)},${Y(v).toFixed(1)}`).join(' '), fill: 'none', stroke: color, 'stroke-width': 1.6, 'stroke-dasharray': dash }));
        }
      }
      const inView = pts.filter(([t]) => t >= start && t <= end).length;
      if (scatter || showDots(inView)) for (const [t, v] of pts) g.append(el('circle', { cx: X(t), cy: Y(v), r: scatter ? 3.5 : 2, fill: color }));
      plot.append(g);
      lines.set(s, g);
    }
  });
  // hover + drag-to-zoom
  const hair = el('line', { y1: M.t, y2: M.t + ih, class: 'hair', visibility: 'hidden' });
  const sel = el('rect', { y: M.t, height: ih, class: 'zoomsel', visibility: 'hidden' });
  svg.append(hair, sel);
  const tip = document.createElement('div');
  tip.className = 'chart-tip hidden';
  container.replaceChildren(svg, tip);
  const tAt = (px) => start + ((px - M.l) / iw) * span;
  let dragFrom = null;
  svg.addEventListener('pointerdown', (e) => {
    const x = e.offsetX;
    if (x < M.l || x > M.l + iw) return;
    dragFrom = x; svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener('pointermove', (e) => {
    const x = Math.max(M.l, Math.min(M.l + iw, e.offsetX));
    hair.setAttribute('x1', x); hair.setAttribute('x2', x); hair.setAttribute('visibility', 'visible');
    if (dragFrom !== null) {
      sel.setAttribute('x', Math.min(dragFrom, x)); sel.setAttribute('width', Math.abs(x - dragFrom)); sel.setAttribute('visibility', 'visible');
    }
    const t = tAt(x);
    const rows = [];
    let near = null, nearDist = 12;      // the line under the pointer (within 12 px) is highlighted
    for (const s of data.series) {
      const best = nearest(s.points, t);
      if (best && Math.abs(best[0] - t) <= span / 20) {
        rows.push([s.id, best[1], s.color]);
        if (Y && typeof best[1] === 'number' && Math.abs(Y(best[1]) - e.offsetY) < nearDist) { near = s; nearDist = Math.abs(Y(best[1]) - e.offsetY); }
      }
    }
    for (const [s, g] of lines) g.setAttribute('class', near ? (s === near ? 'series hl' : 'series dim') : 'series');
    tip.replaceChildren();
    const head = document.createElement('b'); head.textContent = fmtTime(Math.round(t), 0, opts.tz); tip.append(head);
    const { shown, more } = tooltipRows(rows, 12);
    for (const [id, v, color] of shown) {
      const r = document.createElement('div');
      const sw = document.createElement('i'); sw.style.background = color;
      r.append(sw, document.createTextNode(`${id ? id + ': ' : ''}${typeof v === 'number' ? fmtValue(v, opts.unit) : v}`));
      if (near && id === near.id) r.className = 'hl';
      tip.append(r);
    }
    if (more) { const r = document.createElement('div'); r.className = 'muted'; r.textContent = `+${more} more`; tip.append(r); }
    tip.classList.toggle('hidden', !rows.length);
    tip.style.left = Math.min(W - 180, x + 12) + 'px';
  });
  svg.addEventListener('pointerleave', () => {
    hair.setAttribute('visibility', 'hidden'); tip.classList.add('hidden');
    for (const g of lines.values()) g.setAttribute('class', 'series');
  });
  svg.addEventListener('pointerup', (e) => {
    if (dragFrom === null) return;
    const x = Math.max(M.l, Math.min(M.l + iw, e.offsetX));
    const a = Math.min(dragFrom, x), b = Math.max(dragFrom, x);
    dragFrom = null; sel.setAttribute('visibility', 'hidden');
    if (b - a > 6 && opts.onZoom) opts.onZoom(Math.round(tAt(a)), Math.round(tAt(b)));
  });
  svg.addEventListener('dblclick', () => opts.onZoom && opts.onZoom(null, null));
  return data.series.map((s) => ({ id: s.id, color: s.color }));
}
