// Objects & policy browser: objects_5_0.C tables, duplicate IP addresses, legacy rulebases.
import { api } from './api.js';
import { h, clear, debounce } from './util.js';
import { splitPane } from './split.js';

const LIST_MIN = 320;   // narrowest readable object list / detail pane, px

// state: { view: 'table'|'dups'|'rulebase', table, rulebase, q, sel: {table, name} }
export async function policyView(container, entryId, state) {
  const root = h('div', { class: 'pol' });
  container.append(root);
  root.append(h('div', { class: 'empty' }, 'Reading objects...'));
  let ov;
  try { ov = await api.policy(entryId); } catch (e) { clear(root).append(h('div', { class: 'empty' }, e.message)); return; }
  if (!ov.available) { clear(root).append(h('div', { class: 'empty' }, 'This cpinfo has no objects_5_0.C.')); return; }
  if (!state.view) {
    state.view = 'table';
    state.table = ['network_objects', 'netobj'].find((n) => ov.tables.some((t) => t.name === n)) || ov.tables[0]?.name;
  }
  const side = h('div', { class: 'pol-side' });
  const list = h('div', { class: 'pol-list' });
  const detail = h('div', { class: 'pol-detail' });
  const h1 = h('div', { class: 'splitter', 'aria-label': 'Resize table list' });
  const h2 = h('div', { class: 'splitter pol-h2', 'aria-label': 'Resize object list' });
  clear(root).append(side, h1, list, h2, detail);
  splitPane(root, h1, side, { key: 'policy-side', cssVar: '--polw', min: 150, restMin: 2 * LIST_MIN });
  splitPane(root, h2, list, { key: 'policy-list', cssVar: '--pollist', min: LIST_MIN, restMin: LIST_MIN });
  // stack list over detail whenever the space left of the table list cannot hold both side by side
  const fit = () => root.classList.toggle('narrow', root.clientWidth > 0 && root.clientWidth - side.offsetWidth < 2 * LIST_MIN + 12);
  new ResizeObserver(fit).observe(root);
  fit();

  function drawSide() {
    clear(side);
    side.append(h('div', { class: 'group' }, 'Object tables'));
    for (const t of ov.tables) {
      side.append(h('div', { class: 'trow' + (state.view === 'table' && state.table === t.name ? ' sel' : ''),
        onclick: () => { state.view = 'table'; state.table = t.name; state.q = ''; drawSide(); drawList(); } },
      h('span', { class: 'lbl' }, t.name), h('span', { class: 'cnt' }, String(t.count))));
    }
    side.append(h('div', { class: 'group' }, 'Checks'));
    side.append(h('div', { class: 'trow' + (state.view === 'dups' ? ' sel' : ''), onclick: () => { state.view = 'dups'; drawSide(); drawList(); } },
      h('span', { class: 'lbl' }, 'Duplicate IP addresses'), h('span', { class: 'cnt' + (ov.duplicates ? ' warn' : '') }, String(ov.duplicates))));
    side.append(h('div', { class: 'group' }, 'Rulebases'));
    if (!ov.rulebases.length) side.append(h('div', { class: 'muted', style: { padding: '4px 12px', fontSize: '12px' } }, 'None in this cpinfo (R80+ keeps the policy in the management database).'));
    for (const r of ov.rulebases) {
      side.append(h('div', { class: 'trow' + (state.view === 'rulebase' && state.rulebase === r.name ? ' sel' : ''),
        onclick: () => { state.view = 'rulebase'; state.rulebase = r.name; drawSide(); drawList(); } },
      h('span', { class: 'lbl' }, r.name), h('span', { class: 'cnt' }, `${r.rules} rules`)));
    }
    side.append(h('div', { class: 'muted', style: { padding: '10px 12px', fontSize: '11px' } }, 'From: ' + ov.files.join(', ')));
  }

  const objRow = (o, onTop) => h('tr', { class: 'click' + (state.sel && state.sel.name === o.name && state.sel.table === o.table ? ' sel' : ''),
    onclick: () => { state.sel = { table: o.table, name: o.name }; drawList(); drawDetail(); } },
  h('td', {}, o.name), h('td', { class: 'mono' }, o.address), h('td', {}, o.type || o.class), h('td', { class: 'muted' }, o.comments), onTop || null);

  async function drawList() {
    clear(list);
    if (state.view === 'dups') {
      const groups = await api.policyDuplicates(entryId);
      list.append(h('div', { class: 'pol-head' }, h('b', {}, `Duplicate IP addresses: ${groups.length} groups`),
        h('div', { class: 'muted', style: { fontSize: '12px' } }, 'Hosts and gateways sharing an address, networks sharing address and mask, ranges sharing bounds.')));
      if (!groups.length) { list.append(h('div', { class: 'empty' }, 'No duplicate IP addresses.')); return; }
      for (const g of groups) {
        list.append(h('div', { class: 'pol-dup' }, h('div', { class: 'row between' }, h('b', { class: 'mono' }, g.address), h('span', { class: 'muted' }, `${g.kind}, ${g.objects.length} objects`)),
          h('table', { class: 'grid' }, h('tbody', {}, g.objects.map((o) => objRow(o))))));
      }
      return;
    }
    if (state.view === 'rulebase') {
      const rules = await api.policyRulebase(entryId, state.rulebase);
      const link = (names) => names.map((n, i) => [i ? ', ' : '', n === 'Any' ? n : h('a', { href: '#', onclick: (e) => { e.preventDefault(); findObject(n); } }, n)]);
      list.append(h('div', { class: 'pol-head' }, h('b', {}, `${state.rulebase}: ${rules.length} rules`)),
        h('div', { class: 'scroll' }, h('table', { class: 'grid pol-rules' },
          h('thead', {}, h('tr', {}, ['#', 'Name', 'Source', 'Destination', 'Services', 'Action', 'Track', 'Comments'].map((x) => h('th', {}, x)))),
          h('tbody', {}, rules.map((r) => h('tr', { class: r.disabled ? 'disabled' : '' },
            h('td', { class: 'mono' }, String(r.no)), h('td', {}, r.name, r.disabled ? h('span', { class: 'muted' }, ' (disabled)') : null),
            h('td', {}, link(r.src)), h('td', {}, link(r.dst)), h('td', {}, link(r.services)),
            h('td', {}, r.action), h('td', {}, r.track), h('td', { class: 'muted' }, r.comments)))))));
      return;
    }
    const q = h('input', { class: 'field', placeholder: 'Filter by name, IP, type or comment', value: state.q || '', 'aria-label': 'Filter objects', style: { width: '100%' } });
    const body = h('tbody');
    const count = h('span', { class: 'muted', style: { fontSize: '12px' } });
    const load = async () => {
      const rows = await api.policyObjects(entryId, state.table, state.q || '');
      count.textContent = `${rows.length} objects`;
      body.replaceChildren(...rows.slice(0, 2000).map((o) => objRow(o)));
    };
    q.oninput = debounce(() => { state.q = q.value; load(); }, 200);
    list.append(h('div', { class: 'pol-head' }, h('div', { class: 'row between' }, h('b', {}, state.table), count), q),
      h('div', { class: 'scroll' }, h('table', { class: 'grid' }, h('thead', {}, h('tr', {}, ['Name', 'Address', 'Type', 'Comments'].map((x) => h('th', {}, x)))), body)));
    load();
  }

  async function findObject(name) {
    for (const t of ['network_objects', 'netobj', 'services', 'servobj', ...ov.tables.map((x) => x.name)]) {
      try { await api.policyObject(entryId, t, name); state.sel = { table: t, name }; drawDetail(); return; } catch {}
    }
  }

  async function drawDetail() {
    clear(detail);
    if (!state.sel) { detail.append(h('div', { class: 'empty' }, 'Pick an object to see its properties, members and where it is used.')); return; }
    let o;
    try { o = await api.policyObject(entryId, state.sel.table, state.sel.name); } catch (e) { detail.append(h('div', { class: 'empty' }, e.message)); return; }
    const ref = (n, t) => h('a', { href: '#', onclick: (e) => { e.preventDefault(); state.sel = { table: t || state.sel.table, name: n }; drawDetail(); } }, n);
    detail.append(h('h2', {}, o.name), h('div', { class: 'mono muted', style: { fontSize: '12px', margin: '2px 0 10px' } }, [o.table, o.class, o.address].filter(Boolean).join('  |  ')));
    if (o.comments) detail.append(h('p', { style: { margin: '0 0 10px' } }, o.comments));
    if (o.members.length) detail.append(h('div', { class: 'group' }, `Members (${o.members.length})`), h('div', { class: 'pol-refs' }, o.members.map((m) => ref(m.name, m.table))));
    detail.append(h('div', { class: 'group' }, `Used by (${o.used_by.length})`),
      o.used_by.length ? h('div', { class: 'pol-refs' }, o.used_by.map((u) => u.kind === 'group' ? h('span', {}, 'group ', ref(u.name, u.table)) : h('span', {}, `rule ${u.name} (${u.column})`)))
        : h('div', { class: 'muted', style: { padding: '4px 12px', fontSize: '12px' } }, 'Not referenced by any group or rule in this file.'));
    detail.append(h('div', { class: 'group' }, 'Properties'), attrTree(o.attrs, 0));
  }

  function attrTree(v, depth) {
    if (v === null || typeof v !== 'object') return h('span', { class: 'mono' }, String(v));
    const box = h('div', { class: 'pol-attrs', style: { paddingLeft: depth ? '14px' : '0' } });
    const entries = Array.isArray(v) ? v.map((x, i) => [String(i + 1), x]) : Object.entries(v);
    for (const [k, x] of entries) {
      if (x !== null && typeof x === 'object') {
        const d = h('details', { open: depth < 1 && !Array.isArray(v) ? undefined : undefined }, h('summary', {}, k + (x._name ? `  (${x._name})` : '')), attrTree(x, depth + 1));
        box.append(d);
      } else box.append(h('div', { class: 'lead' }, h('span', {}, k), h('i'), h('span', { class: 'v' }, String(x))));
    }
    return box;
  }

  drawSide(); drawList(); drawDetail();
}
