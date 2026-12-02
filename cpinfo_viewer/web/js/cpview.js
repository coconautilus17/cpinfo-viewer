// CPView history workspace: presets + explorer on the left, one chart per selected series on a shared time axis.
import { api } from './api.js';
import { h, clear, debounce, toast } from './util.js';
import { drawChart, unitOf, fmtTime, seriesColor, CHART_MARGIN } from './charts.js';
import { clampWin, zoomAt, panBy, toInput, fromInput } from './timewin.js';
import { idFilter } from './idfilter.js';
import { splitPane } from './split.js';

const SPLIT_HINT = /(^name$|_name$|name_of|^if_name|disk_path|device|^id$|_id$|cpu$|instance|vs_?id)/i;

// state: { source, start, end, selected: [{key, name, table, axis_x, axis_y, identifier, type, color, only, hidden}] }
export async function cpviewView(container, entryId, profile, state, onChange) {
  const root = h('div', { class: 'cpv' });
  container.append(root);
  root.append(h('div', { class: 'empty' }, 'Loading CPView history...'));
  let ov;
  try { ov = await api.cpview(entryId, state.source, profile); } catch (e) { clear(root).append(h('div', { class: 'empty' }, e.message)); return; }
  if (!ov.sources.length) { clear(root).append(h('div', { class: 'empty' }, 'No CPView history database came with this cpinfo.')); return; }
  state.source = ov.source;
  state.selected = state.selected || [];
  if (!state.selected.length) {   // start with the first preset of each of the first categories
    for (const c of ov.presets.slice(0, 2)) if (c.series[0]) state.selected.push({ key: `${c.name}/${c.series[0].name}`, cat: c.name, ...c.series[0] });
  }
  const full = ov.range;
  let schema = null;
  const side = h('div', { class: 'cpv-side' });
  const main = h('div', { class: 'cpv-main' });
  const rangeLbl = h('span', { class: 'mono muted', style: { fontSize: '12px' } });
  const charts = h('div', { class: 'cpv-charts' });
  const handle = h('div', { class: 'splitter', 'aria-label': 'Resize series list' });
  clear(root).append(side, handle, main);
  splitPane(root, handle, side, { key: 'cpview', cssVar: '--cpvw', min: 180, restMin: 360 });
  const win = () => clampWin([state.start ?? full[0], state.end ?? full[1]], full);
  main.append(h('div', { class: 'row cpv-bar' },
    ov.sources.length > 1 ? (() => {
      const sel = h('select', { class: 'field', 'aria-label': 'CPView database' }, ov.sources.map((s) => new Option(s, s, false, s === ov.source)));
      sel.onchange = () => { state.source = sel.value; state.selected = []; onChange(); cleanup(); clear(container); cpviewView(container, entryId, profile, state, onChange); };
      return sel;
    })() : h('span', { class: 'mono muted', style: { fontSize: '12px' } }, ov.source),
    h('span', { style: { flex: 1 } }), rangeLbl), charts);

  // ---------- left: presets + explorer ----------
  function drawSide() {
    clear(side);
    side.append(h('div', { class: 'group' }, 'Predefined', h('span', { class: 'muted' }, `${ov.samples} samples`)));
    for (const c of ov.presets) {
      side.append(h('div', { class: 'cpv-cat' }, c.name));
      for (const s of c.series) {
        const key = `${c.name}/${s.name}`;
        const box = h('input', { type: 'checkbox' }); box.checked = state.selected.some((x) => x.key === key);
        box.onchange = () => {
          if (box.checked) state.selected.push({ key, cat: c.name, ...s }); else state.selected = state.selected.filter((x) => x.key !== key);
          onChange(); drawCharts();
        };
        side.append(h('label', { class: 'trow' }, box, h('span', { class: 'lbl' }, s.name), h('span', { class: 'cnt' }, s.type)));
      }
    }
    if (!ov.presets.length) side.append(h('div', { class: 'muted', style: { padding: '6px 12px' } }, 'No preset matches this database. Use the explorer.'));
    side.append(h('div', { class: 'group' }, 'Explorer'));
    const q = h('input', { class: 'field', placeholder: 'Filter tables', 'aria-label': 'Filter tables', style: { margin: '6px 10px', width: 'calc(100% - 20px)' } });
    const list = h('div', {});
    side.append(q, list);
    const drawTables = async () => {
      if (!schema) { list.append(h('div', { class: 'muted', style: { padding: '4px 12px' } }, 'Loading tables...')); schema = await api.cpviewSchema(entryId, state.source); }
      clear(list);
      const f = q.value.toLowerCase();
      const tables = schema.tables.filter((t) => !f || t.name.toLowerCase().includes(f) || t.columns.some((c) => c.name.toLowerCase().includes(f)));
      for (const t of tables.slice(0, 300)) {
        const open = state.openTable === t.name;
        list.append(h('div', { class: 'trow' + (open ? ' sel' : ''), onclick: () => { state.openTable = open ? null : t.name; drawTables(); }, title: t.name },
          h('span', { class: 'tw' }, open ? '▾' : '▸'), h('span', { class: 'lbl' }, t.name), h('span', { class: 'cnt' }, String(t.rows))));
        if (!open) continue;
        const splitCols = t.columns.filter((c) => c.enum || SPLIT_HINT.test(c.name));
        const split = h('select', { class: 'field', 'aria-label': 'Split by', style: { margin: '2px 10px 4px 30px', minHeight: '26px' } },
          new Option('no split', ''), splitCols.map((c) => new Option('split by ' + c.name, c.name)));
        if (splitCols[0]) split.value = splitCols[0].name;
        list.append(split);
        for (const c of t.columns) {
          if (c.name === split.value) continue;
          list.append(h('div', { class: 'trow', style: { paddingLeft: '30px' }, title: 'Add as a chart', onclick: () => {
            const key = `x/${t.name}/${c.name}/${split.value}`;
            if (!state.selected.some((x) => x.key === key)) {
              state.selected.push({ key, cat: t.name, name: c.name, table: t.name, axis_x: 'Timestamp', axis_y: c.name, identifier: split.value || null,
                type: c.enum || c.type === 'TEXT' ? 'Marker' : 'Line' });
              onChange(); drawCharts();
            }
          } }, h('span', { class: 'lbl' }, c.name), h('span', { class: 'cnt' }, c.enum ? 'enum' : c.type.toLowerCase())));
        }
      }
      if (tables.length > 300) list.append(h('div', { class: 'muted', style: { padding: '4px 12px' } }, `${tables.length - 300} more; filter to narrow.`));
    };
    q.oninput = debounce(drawTables, 200);
    drawTables();
  }

  // ---------- right: charts ----------
  // Every chart, the close-up and the controls share one window. Changing it redraws what is cached at once
  // (instant feedback while zooming or dragging), then fetches the exact window shortly after it settles.
  // A chart is only fetched once it scrolls near the view, so 60 per-core charts do not all load up front.
  const cards = new Map();   // key -> card
  let closeup = null;        // the close-up card, if open
  const syncs = new Set();   // control bars to refresh when the window changes
  const io = new IntersectionObserver((es) => {
    for (const en of es) { const c = en.target._card; if (c) { c.visible = en.isIntersecting; if (c.visible) fetchCard(c); } }
  }, { root: charts, rootMargin: '600px 0px' });

  function setWin(w) {
    const [a, b] = clampWin(w, full);
    const whole = a <= full[0] && b >= full[1];
    state.start = whole ? null : a; state.end = whole ? null : b;
    onChange();
    for (const f of syncs) f();
    for (const c of allCards()) drawCard(c);
    fetchSoon();
  }
  const allCards = () => [...cards.values(), ...(closeup ? [closeup] : [])];
  const fetchSoon = debounce(() => { for (const c of allCards()) fetchCard(c); }, 300);

  // controls: time picker, quick spans, arrows, scrollbar (one bar on the page, another in the close-up)
  function controls() {
    const from = h('input', { type: 'datetime-local', class: 'field mono', 'aria-label': 'From', step: 60 });
    const to = h('input', { type: 'datetime-local', class: 'field mono', 'aria-label': 'To', step: 60 });
    for (const x of [from, to]) { x.min = toInput(full[0]); x.max = toInput(full[1] + 59); }
    const apply = () => {
      const a = fromInput(from.value), b = fromInput(to.value);
      if (a === null || b === null) return;
      if (b <= a) { toast('"To" must be later than "From".'); sync(); return; }
      setWin([a, b]);
    };
    from.onchange = apply; to.onchange = apply;
    const span = h('select', { class: 'field', 'aria-label': 'Window length' },
      [['', 'Span'], [900, '15 min'], [3600, '1 hour'], [6 * 3600, '6 hours'], [86400, '1 day'], [7 * 86400, '7 days'], ['all', 'Whole range']]
        .map(([v, l]) => new Option(l, v)));
    span.onchange = () => {
      const [s, e] = win(); const mid = (s + e) / 2;
      if (span.value === 'all') setWin(full); else if (span.value) setWin([mid - span.value / 2, mid + span.value / 2]);
      span.value = '';
    };
    const thumb = h('div', { class: 'cpv-thumb', title: 'Drag to move the time window' });
    const track = h('div', { class: 'cpv-scroll', role: 'scrollbar', 'aria-label': 'Time window', tabindex: '0' }, thumb);
    let drag = null;
    thumb.addEventListener('pointerdown', (e) => { e.preventDefault(); e.stopPropagation(); thumb.setPointerCapture(e.pointerId); drag = { x: e.clientX, w: win() }; });
    thumb.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dt = ((e.clientX - drag.x) / track.clientWidth) * (full[1] - full[0]);
      setWin([drag.w[0] + dt, drag.w[1] + dt]);
    });
    thumb.addEventListener('pointerup', () => { drag = null; });
    track.addEventListener('pointerdown', (e) => {   // click beside the thumb: centre the window there
      if (e.target !== track) return;
      const r = track.getBoundingClientRect();
      const t = full[0] + ((e.clientX - r.left) / r.width) * (full[1] - full[0]);
      const [s, en] = win(); setWin([t - (en - s) / 2, t + (en - s) / 2]);
    });
    track.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); setWin(panBy(win(), full, e.key === 'ArrowLeft' ? -0.25 : 0.25)); }
    });
    const sync = () => {
      const [s, e] = win();
      from.value = toInput(s); to.value = toInput(e);
      const W = full[1] - full[0] || 1;
      const wp = Math.max(1.5, ((e - s) / W) * 100);
      thumb.style.width = wp + '%';
      thumb.style.left = Math.min(100 - wp, ((s - full[0]) / W) * 100) + '%';
      track.classList.toggle('whole', e - s >= W);
    };
    syncs.add(sync); sync();
    const btn = (label, title, fn) => h('button', { class: 'btn small', type: 'button', title, 'aria-label': title, onclick: fn }, label);
    const el = h('div', { class: 'cpv-time' },
      h('div', { class: 'row cpv-picker' }, h('label', { class: 'small muted' }, 'From'), from, h('label', { class: 'small muted' }, 'to'), to, span,
        btn('←', 'Earlier', () => setWin(panBy(win(), full, -0.5))), btn('→', 'Later', () => setWin(panBy(win(), full, 0.5))),
        btn('−', 'Zoom out', () => { const [s, e] = win(); setWin(zoomAt([s, e], full, (s + e) / 2, 2)); }),
        btn('+', 'Zoom in', () => { const [s, e] = win(); setWin(zoomAt([s, e], full, (s + e) / 2, 0.5)); }),
        h('button', { class: 'btn small', type: 'button', onclick: () => setWin(full) }, 'Whole range')),
      track);
    return { el, drop: () => syncs.delete(sync) };
  }

  // wheel on a chart: Shift+wheel or a sideways swipe moves in time; Ctrl/Cmd+wheel zooms at the pointer
  // (plain wheel zooms in the close-up, where nothing needs vertical scrolling)
  function onWheel(card, e) {
    const [s, en] = win();
    const r = card.box.getBoundingClientRect();
    const iw = Math.max(1, r.width - CHART_MARGIN.l - CHART_MARGIN.r);
    const sideways = Math.abs(e.deltaX) > Math.abs(e.deltaY);
    if (e.shiftKey || sideways) {
      e.preventDefault();
      setWin(panBy([s, en], full, (sideways ? e.deltaX : e.deltaY) / iw));
    } else if (e.ctrlKey || e.metaKey || card.big) {
      e.preventDefault();
      const tAt = s + ((e.clientX - r.left - CHART_MARGIN.l) / iw) * (en - s);
      setWin(zoomAt([s, en], full, Math.max(s, Math.min(en, tAt)), Math.exp(Math.max(-4, Math.min(4, e.deltaY * 0.01)))));
    }
  }

  function makeCard(s, big = false) {
    const box = h('div', { class: 'chart-box' });
    const legend = h('div', { class: 'chart-legend' });
    const filterBox = h('div', { class: 'row cpv-filter hidden' });
    const count = h('span', { class: 'muted small' });
    const card = { s, big, box, legend, filterBox, count, data: null, dataKey: null, gen: 0, visible: big, filterReady: false };
    const head = h('div', { class: 'row between' }, h('b', {}, `${s.cat} / ${s.name}`), h('span', { class: 'row' },
      h('span', { class: 'mono muted', style: { fontSize: '11px' } }, `${s.table}.${s.axis_y}${s.identifier ? ' by ' + s.identifier : ''}`),
      big ? null : h('button', { class: 'btn small', type: 'button', title: 'Close-up: a large view of this chart', 'aria-label': 'Close-up', onclick: () => openCloseup(s) }, '⤢'),
      big ? null : h('button', { class: 'btn small', type: 'button', 'aria-label': 'Remove chart', onclick: () => {
        state.selected = state.selected.filter((x) => x.key !== s.key); onChange(); renderCards(); drawSide();
      } }, '×')));
    card.el = h('div', { class: 'chart-card' + (big ? ' big' : '') }, head, filterBox, box, legend);
    card.el._card = card;
    box.replaceChildren(h('div', { class: 'muted', style: { padding: '10px' } }, 'Loading...'));
    box.addEventListener('wheel', (e) => onWheel(card, e), { passive: false });
    return card;
  }

  function fetchCard(c) {
    if (!c.visible) return;
    const [start, end] = win();
    const points = Math.max(200, c.box.clientWidth || 800);
    const key = `${state.source}|${start}|${end}|${points}`;
    if (c.dataKey === key) return;
    c.dataKey = key;
    const gen = ++c.gen;
    const s = c.s;
    api.cpviewSeries(entryId, { source: state.source, table: s.table, y: s.axis_y, x: s.axis_x, identifier: s.identifier, start, end, points })
      .then((data) => {
        if (gen !== c.gen) return;   // the window moved on while this was loading
        const color = s.color ? `rgb(${s.color.join(',')})` : null;
        data.series.forEach((x, i) => { x.color = seriesColor(i, color); });   // colours follow the full list, not the filter
        c.data = data; drawCard(c);
      })
      .catch((e) => { if (gen === c.gen) { c.dataKey = null; c.box.replaceChildren(h('div', { class: 'muted', style: { padding: '10px' } }, e.message)); } });
  }

  function drawCard(c) {
    const { s, box, legend, data } = c;
    if (!data) return;
    const [start, end] = win();
    if (!data.series.length || !data.series.some((x) => x.points.length)) { box.replaceChildren(h('div', { class: 'muted', style: { padding: '10px' } }, 'No values in this time range.')); return; }
    const all = data.series;
    const color = s.color ? `rgb(${s.color.join(',')})` : null;
    if (all.length > 1 && !c.filterReady) {
      c.filterReady = true;
      const label = /cpu|core/i.test(s.identifier || '') ? 'Cores' : (s.identifier || 'Series');
      const f = h('input', { class: 'field mono', value: s.only || '', 'aria-label': `Filter ${label}`, style: { width: '14rem' },
        placeholder: /cpu|core/i.test(s.identifier || '') ? '0-3, 7   or   !0' : 'eth*, !lo' });
      f.oninput = debounce(() => { s.only = f.value; s.hidden = []; onChange(); redrawKey(s.key); }, 250);
      c.filterBox.append(h('label', { class: 'small' }, label), f, c.count,
        h('button', { class: 'btn small', type: 'button', onclick: () => { s.only = ''; s.hidden = []; f.value = ''; onChange(); redrawKey(s.key); } }, 'Show all'));
      c.filterBox.classList.remove('hidden');
    }
    const keep = idFilter(s.only);
    const hidden = new Set(s.hidden || []);
    const shown = all.filter((x) => keep(x.id) && !hidden.has(String(x.id)));
    const height = c.big ? Math.max(280, Math.round(window.innerHeight * 0.85) - 230) : 170;
    if (!shown.length) box.replaceChildren(h('div', { class: 'muted', style: { padding: '10px' } }, 'Every series is filtered out.'));
    else drawChart(box, { ...data, series: shown }, { start, end, height, unit: unitOf(s.axis_y, s.table), type: s.type, color, title: s.name, onZoom: (a, b) => setWin(a === null ? full : [a, b]) });
    if (all.length > 1 || all[0]?.id) {   // legend: every series; click one to hide or show it
      legend.replaceChildren(...all.slice(0, c.big ? 256 : 64).map((x) => {
        const off = !keep(x.id) || hidden.has(String(x.id));
        return h('span', { class: 'cpv-leg' + (off ? ' off' : ''), role: 'button', tabindex: '0', title: off ? 'Show' : 'Hide',
          onclick: () => {
            const hs = new Set(s.hidden || []);
            if (hs.has(String(x.id))) hs.delete(String(x.id)); else if (keep(x.id)) hs.add(String(x.id));
            s.hidden = [...hs]; onChange(); redrawKey(s.key);
          } }, h('i', { style: { background: x.color } }), String(x.id));
      }));
    }
    if (data.downsampled) legend.append(h('span', { class: 'muted' }, '(downsampled: zoom in for every sample)'));
    c.count.textContent = all.length > 1 ? `showing ${shown.length} of ${all.length}` : '';
  }
  // the page card and the close-up show the same series: a filter change redraws both
  const redrawKey = (key) => { for (const c of allCards()) if (c.s.key === key) { syncFilter(c); drawCard(c); } };
  const syncFilter = (c) => { const f = c.filterBox.querySelector('input'); if (f && f !== document.activeElement) f.value = c.s.only || ''; };

  // the chart list follows state.selected: existing charts are kept (no refetch), new ones are added
  function renderCards() {
    const keys = new Set(state.selected.map((x) => x.key));
    for (const [k, c] of cards) if (!keys.has(k)) { io.unobserve(c.el); c.el.remove(); cards.delete(k); }
    charts.querySelector(':scope > .empty')?.remove();
    if (!state.selected.length) { charts.append(h('div', { class: 'empty' }, 'Tick a preset or pick a column in the explorer to chart it.')); return; }
    for (const s of state.selected) {
      let c = cards.get(s.key);
      if (!c) { c = makeCard(s); cards.set(s.key, c); io.observe(c.el); }
      charts.append(c.el);   // appending an existing node moves it: keeps the selection order
    }
  }

  function openCloseup(s) {
    closeCloseup();
    const c = makeCard(s, true);
    const bar = controls();
    const close = h('button', { class: 'btn', type: 'button', onclick: closeCloseup }, 'Close');
    const back = h('div', { class: 'cpv-close-back' }, h('div', { class: 'cpv-close', role: 'dialog', 'aria-label': `Close-up: ${s.name}` },
      h('div', { class: 'row between' }, h('span', { class: 'muted small' }, 'Wheel: zoom at the pointer · Shift+wheel or the bar: move in time · drag: zoom to a range · double-click: whole range · Esc: close'), close),
      bar.el, c.el));
    back.addEventListener('pointerdown', (e) => { if (e.target === back) closeCloseup(); });
    document.body.append(back);
    closeup = Object.assign(c, { back, bar });
    close.focus();
    fetchCard(c);
  }
  function closeCloseup() {
    if (!closeup) return;
    closeup.bar.drop(); closeup.back.remove();
    const key = closeup.s.key; closeup = null;
    const c = cards.get(key); if (c) { syncFilter(c); drawCard(c); }
  }
  const onKey = (e) => {
    if (!closeup) return;
    if (e.key === 'Escape') { e.preventDefault(); closeCloseup(); }
    else if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); setWin(panBy(win(), full, e.key === 'ArrowLeft' ? -0.25 : 0.25)); }
    else if (e.key === '+' || e.key === '=' || e.key === '-') { const [s, en] = win(); setWin(zoomAt([s, en], full, (s + en) / 2, e.key === '-' ? 2 : 0.5)); }
  };
  window.addEventListener('keydown', onKey);
  const drawCharts = renderCards;

  const pc = controls();
  main.insertBefore(pc.el, charts);
  syncs.add(() => { const [s, e] = win(); rangeLbl.textContent = `${fmtTime(s, e - s)} to ${fmtTime(e, e - s)} · ${fmtSpan(e - s)}`; });
  for (const f of syncs) f();
  drawSide();
  renderCards();
  let lastW = charts.clientWidth;
  const ro = new ResizeObserver(debounce(() => {   // refetch on width changes only (height changes are ours)
    if (Math.abs(charts.clientWidth - lastW) > 4) { lastW = charts.clientWidth; for (const c of cards.values()) drawCard(c); fetchSoon(); }
  }, 250));
  ro.observe(charts);
  function cleanup() { ro.disconnect(); io.disconnect(); closeCloseup(); window.removeEventListener('keydown', onKey); }
  return cleanup;
}

function fmtSpan(sec) {
  if (sec >= 86400) { const d = Math.round(sec / 8640) / 10; return d + (d === 1 ? ' day' : ' days'); }
  if (sec >= 3600) return (Math.round(sec / 360) / 10) + ' h';
  return Math.round(sec / 60) + ' min';
}
