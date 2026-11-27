// CPView history workspace: presets + explorer on the left, one chart per selected series on a shared time axis.
import { api } from './api.js';
import { h, clear, debounce, toast } from './util.js';
import { drawChart, unitOf, fmtTime, seriesColor } from './charts.js';
import { idFilter } from './idfilter.js';
import { splitPane } from './split.js';

const SPLIT_HINT = /(^name$|_name$|name_of|^if_name|disk_path|device|^id$|_id$|cpu$|instance|vs_?id)/i;

// state: { source, start, end, selected: [{key, name, table, axis_x, axis_y, identifier, type, color}] }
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
  main.append(h('div', { class: 'row cpv-bar' },
    ov.sources.length > 1 ? (() => {
      const sel = h('select', { class: 'field', 'aria-label': 'CPView database' }, ov.sources.map((s) => new Option(s, s, false, s === ov.source)));
      sel.onchange = () => { state.source = sel.value; state.selected = []; onChange(); clear(container); cpviewView(container, entryId, profile, state, onChange); };
      return sel;
    })() : h('span', { class: 'mono muted', style: { fontSize: '12px' } }, ov.source),
    h('span', { style: { flex: 1 } }), rangeLbl,
    h('button', { class: 'btn small', type: 'button', onclick: () => pan(-0.5), 'aria-label': 'Earlier' }, '←'),
    h('button', { class: 'btn small', type: 'button', onclick: () => pan(0.5), 'aria-label': 'Later' }, '→'),
    h('button', { class: 'btn small', type: 'button', onclick: () => zoom(null, null) }, 'Whole range')), charts);

  function zoom(a, b) {
    state.start = a; state.end = b; onChange(); drawCharts();
  }
  function pan(f) {
    const s0 = state.start ?? full[0], e0 = state.end ?? full[1];
    const d = Math.round((e0 - s0) * f);
    let s = s0 + d, e = e0 + d;
    if (s < full[0]) { e += full[0] - s; s = full[0]; }
    if (e > full[1]) { s -= e - full[1]; e = full[1]; }
    zoom(Math.max(full[0], s), Math.min(full[1], e));
  }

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
  async function drawCharts() {
    const start = state.start ?? full[0], end = state.end ?? full[1];
    rangeLbl.textContent = `${fmtTime(start, end - start)} to ${fmtTime(end, end - start)}${state.start ? ' (zoomed: double-click a chart to reset)' : ''}`;
    clear(charts);
    if (!state.selected.length) { charts.append(h('div', { class: 'empty' }, 'Tick a preset or pick a column in the explorer to chart it.')); return; }
    for (const s of state.selected) {
      const box = h('div', { class: 'chart-box' });
      const legend = h('div', { class: 'chart-legend' });
      const remove = h('button', { class: 'btn small', type: 'button', 'aria-label': 'Remove chart', onclick: () => {
        state.selected = state.selected.filter((x) => x.key !== s.key); onChange(); drawCharts(); drawSide();
      } }, '×');
      const card = h('div', { class: 'chart-card' }, h('div', { class: 'row between' },
        h('b', {}, `${s.cat} / ${s.name}`), h('span', { class: 'row' }, h('span', { class: 'mono muted', style: { fontSize: '11px' } },
          `${s.table}.${s.axis_y}${s.identifier ? ' by ' + s.identifier : ''}`), remove)), box, legend);
      charts.append(card);
      const filterBox = h('div', { class: 'row cpv-filter hidden' });
      card.insertBefore(filterBox, box);
      api.cpviewSeries(entryId, { source: state.source, table: s.table, y: s.axis_y, x: s.axis_x, identifier: s.identifier, start, end,
        points: Math.max(200, box.clientWidth || 800) }).then((data) => {
        if (!data.series.length || !data.series.some((x) => x.points.length)) { box.replaceChildren(h('div', { class: 'muted', style: { padding: '10px' } }, 'No values in this time range.')); return; }
        const color = s.color ? `rgb(${s.color.join(',')})` : null;
        data.series.forEach((x, i) => { x.color = seriesColor(i, color); });   // colours follow the full list, not the filter
        const all = data.series;
        const draw = () => {
          const keep = idFilter(s.only);
          const hidden = new Set(s.hidden || []);
          const shown = all.filter((x) => keep(x.id) && !hidden.has(String(x.id)));
          if (!shown.length) box.replaceChildren(h('div', { class: 'muted', style: { padding: '10px' } }, 'Every series is filtered out.'));
          else drawChart(box, { ...data, series: shown }, { start, end, unit: unitOf(s.axis_y, s.table), type: s.type, color, title: s.name, onZoom: zoom });
          // legend: every series; click one to hide or show it
          if (all.length > 1 || all[0]?.id) {
            legend.replaceChildren(...all.slice(0, 64).map((x) => {
              const off = !keep(x.id) || hidden.has(String(x.id));
              return h('span', { class: 'cpv-leg' + (off ? ' off' : ''), role: 'button', tabindex: '0', title: off ? 'Show' : 'Hide',
                onclick: () => {
                  const hs = new Set(s.hidden || []);
                  if (hs.has(String(x.id))) hs.delete(String(x.id)); else if (keep(x.id)) hs.add(String(x.id));
                  s.hidden = [...hs]; onChange(); draw();
                } }, h('i', { style: { background: x.color } }), String(x.id));
            }));
          }
          if (data.downsampled) legend.append(h('span', { class: 'muted' }, '(downsampled: zoom in for every sample)'));
          count.textContent = all.length > 1 ? `showing ${shown.length} of ${all.length}` : '';
        };
        const count = h('span', { class: 'muted small' });
        if (all.length > 1) {
          const label = /cpu|core/i.test(s.identifier || '') ? 'Cores' : (s.identifier || 'Series');
          const f = h('input', { class: 'field mono', value: s.only || '', 'aria-label': `Filter ${label}`, style: { width: '14rem' },
            placeholder: /cpu|core/i.test(s.identifier || '') ? '0-3, 7   or   !0' : 'eth*, !lo' });
          f.oninput = debounce(() => { s.only = f.value; s.hidden = []; onChange(); draw(); }, 250);
          filterBox.append(h('label', { class: 'small' }, label), f, count,
            h('button', { class: 'btn small', type: 'button', onclick: () => { s.only = ''; s.hidden = []; f.value = ''; onChange(); draw(); } }, 'Show all'));
          filterBox.classList.remove('hidden');
        }
        draw();
      }).catch((e) => box.replaceChildren(h('div', { class: 'muted', style: { padding: '10px' } }, e.message)));
    }
  }

  drawSide();
  drawCharts();
  let lastW = charts.clientWidth;
  const ro = new ResizeObserver(debounce(() => {   // redraw on width changes only (height changes are ours)
    if (Math.abs(charts.clientWidth - lastW) > 4) { lastW = charts.clientWidth; drawCharts(); }
  }, 250));
  ro.observe(charts);
  return () => ro.disconnect();
}
