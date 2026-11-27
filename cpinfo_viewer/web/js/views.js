import { api } from './api.js';
import { h, clear, toast } from './util.js';
import { splitPane } from './split.js';

// ---------- Table viewer ----------
export async function tableView(container, entryId, sid, profile) {
  const wrap = h('div', { class: 'tbl-wrap' }, h('div', { class: 'muted' }, 'Building tables...'));
  container.append(wrap);
  let data;
  try { data = await api.table(entryId, sid, profile); } catch (e) { clear(wrap).append(h('div', { class: 'empty' }, e.message)); return; }
  clear(wrap);
  wrap.append(h('div', { class: 'muted', style: { fontSize: '12px', marginBottom: '8px' } },
    data.rule ? `Table rule from the profile (${data.rule.regex ? 'regex' : 'separators'}).` : 'No table rule for this section: columns detected automatically.'));
  if (!data.blocks.length) wrap.append(h('div', { class: 'empty' }, 'This section is empty.'));
  for (const b of data.blocks) {
    if (b.kind === 'text') {
      wrap.append(h('details', { class: 'unstructured tbl-block' },
        h('summary', {}, `Unstructured text, ${b.lines.length} lines`), h('pre', {}, b.lines.join('\n'))));
      continue;
    }
    wrap.append(tableBlock(b));
  }
}

function numeric(s) { return /^-?[\d.,]+%?$/.test(s.trim()); }

function tableBlock(b) {
  let rows = b.rows.slice();
  let sortCol = -1, asc = true, filter = '';
  const tbody = h('tbody');
  const count = h('span', { class: 'muted', style: { fontSize: '12px' } });
  const draw = () => {
    const f = filter.toLowerCase();
    let view = f ? rows.filter((r) => r.some((c) => c.toLowerCase().includes(f))) : rows;
    if (sortCol >= 0) {
      const num = view.every((r) => !r[sortCol] || numeric(r[sortCol]));
      view = view.slice().sort((a, c) => {
        const x = a[sortCol] || '', y = c[sortCol] || '';
        const d = num ? parseFloat(x.replace(/,/g, '')) - parseFloat(y.replace(/,/g, '')) : x.localeCompare(y);
        return asc ? d : -d;
      });
    }
    tbody.replaceChildren(...view.map((r) => h('tr', {}, r.map((c) => h('td', {}, c)))));
    count.textContent = `${view.length} of ${rows.length} rows`;
  };
  const head = h('tr', {}, b.headers.map((t, i) => h('th', {
    onclick: () => { asc = sortCol === i ? !asc : true; sortCol = i; draw(); }, title: 'Sort',
  }, t)));
  const fi = h('input', { class: 'field', placeholder: 'Filter rows', 'aria-label': 'Filter rows', style: { minHeight: '26px', width: '220px' } });
  fi.oninput = () => { filter = fi.value; draw(); };
  draw();
  return h('div', { class: 'tbl-block' }, h('div', { class: 'row', style: { marginBottom: '6px' } }, fi, count),
    h('div', { class: 'scroll' }, h('table', { class: 'data' }, h('thead', {}, head), tbody)));
}

// ---------- SQLite viewer ----------
export async function sqliteView(container, entryId, sid) {
  const side = h('div', { class: 'sq-side' }, h('div', { class: 'muted', style: { padding: '6px 10px' } }, 'Decoding...'));
  const sql = h('textarea', { class: 'field', rows: '4', 'aria-label': 'SQL query', placeholder: 'select * from ... limit 100' });
  const out = h('div', { class: 'sq-out' });
  const info = h('span', { class: 'muted', style: { fontSize: '12px' } });
  const run = async () => {
    clear(out).append(h('div', { class: 'muted', style: { padding: '8px' } }, 'Running...'));
    try {
      const r = await api.sqliteQuery(entryId, sid, sql.value);
      clear(out).append(h('table', { class: 'data' },
        h('thead', {}, h('tr', {}, r.columns.map((c) => h('th', {}, c)))),
        h('tbody', {}, r.rows.map((row) => h('tr', {}, row.map((v) => h('td', {}, v === null ? 'NULL' : String(v))))))));
      info.textContent = `${r.rows.length} rows${r.truncated ? ' (showing the first 1000)' : ''}, ${r.elapsed_ms} ms, read-only`;
    } catch (e) {
      clear(out).append(h('div', { class: 'empty' }, e.message));
      info.textContent = '';
    }
  };
  sql.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); run(); } });
  const sqHandle = h('div', { class: 'splitter', 'aria-label': 'Resize table list' });
  const sqGrid = h('div', { class: 'sq' });
  container.append(sqGrid);
  splitPane(sqGrid, sqHandle, side, { key: 'sqlite', cssVar: '--sqw', min: 150, restMin: 320 });
  sqGrid.append(side, sqHandle, h('div', { class: 'sq-main' }, sql,
    h('div', { class: 'row' }, h('button', { class: 'btn primary', type: 'button', onclick: run }, 'Run (Ctrl+Enter)'), info,
      h('span', { style: { flex: 1 } }), h('a', { class: 'btn', href: api.downloadUrl(entryId, sid), download: '' }, 'Download file')), out));
  let st;
  try { st = await api.sqliteStructure(entryId, sid); } catch (e) {
    clear(side).append(h('div', { style: { padding: '8px 10px' } }, e.message));
    clear(out).append(h('div', { class: 'empty' }, 'This embedded file is not a SQLite database. Use Download file to get it.'));
    return;
  }
  clear(side);
  const group = (title, items, fn) => {
    if (!items.length) return;
    side.append(h('div', { class: 'group' }, title, h('span', { class: 'muted' }, String(items.length))));
    for (const it of items) side.append(h('div', { class: 'trow', onclick: () => fn && fn(it) },
      h('span', { class: 'lbl' }, it.name), it.rows !== undefined && it.rows !== null ? h('span', { class: 'cnt' }, String(it.rows)) : null));
  };
  const open = (t) => { sql.value = `select * from "${t.name.replace(/"/g, '""')}" limit 1000`; run(); };
  group('Tables', st.tables, open);
  group('Views', st.views, open);
  group('Indices', st.indices, null);
  group('Triggers', st.triggers, null);
  if (st.tables[0]) open(st.tables[0]); else toast('This database has no tables.');
}
