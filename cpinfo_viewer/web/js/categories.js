import { api } from './api.js';
import { h, put, clear, debounce, toast, toastError, dialog, prefs, fmtDate } from './util.js';
import { refreshProfiles } from './app.js';
import { splitPane } from './split.js';

let C = null;

export function destroy() { C = null; }

function reload() { if (C) render(clear(C.mount), C.ctx); }

export async function render(root, ctx) {
  C = { ctx, prof: null, base: null, sel: null, entries: [], previewEntry: prefs.get().lastEntry || '', mount: root };
  const c = C;
  root.append(h('div', { class: 'empty' }, 'Loading profile...'));
  ctx.onProfileChange.add(reload);   // the same function every time, so re-renders never stack up listeners
  try {
    [c.prof, c.base, c.entries] = await Promise.all([api.profile(ctx.profile), api.profile('default'), api.entries()]);
  } catch (e) { clear(root).append(h('div', { class: 'empty' }, e.message)); return; }
  c.entries = c.entries.filter((e) => e.status === 'ready');
  if (!c.entries.some((e) => e.id === c.previewEntry)) c.previewEntry = c.entries[0]?.id || '';
  c.builtinNames = new Set(c.base.effective.categories.map((x) => x.name));
  c.root = root;
  draw();
}

function overridesCats() { return C.prof.overrides.categories || []; }

function draw() {
  const c = C;
  const list = h('div', { class: 'cat-list' });
  const edit = h('div', { class: 'cat-edit' });
  const handle = h('div', { class: 'splitter', 'aria-label': 'Resize category list' });
  const page = h('div', { class: 'cat-page' }, list, handle, edit);
  clear(c.root).append(page);
  splitPane(page, handle, list, { key: 'categories', cssVar: '--catw', min: 180, restMin: 360 });
  const readonly = c.prof.readonly;

  const blank = () => ({ name: '', members: [], exclude: [], auto: { keywords: [], words: [], match_content: false, min_hits: 3 } });
  list.append(h('div', { style: { padding: '12px 12px 4px' } }, h('button', { class: 'btn primary', type: 'button', style: { width: '100%' },
    onclick: () => (readonly ? toast('Profile default is read-only: create your own profile first (New profile below).', 4000) : select(blank(), false, true)) }, '+ New category')));
  const shared = c.prof.shared;
  list.append(h('div', { class: 'group' }, `Profile ${c.prof.name}`, shared ? h('span', { class: 'muted' }, 'shared') : readonly ? h('span', { class: 'muted' }, 'read-only') : null));
  if (shared) list.append(h('div', { class: 'note', style: { margin: '6px 12px', fontSize: '12.5px' } },
    readonly ? `The shared profile is read-only on this server (its folder ${c.prof.global_dir} is not writable).`
      : 'Shared by everyone and shipped with cpinfo-viewer in its public repository. Never put customer names, IP addresses or case details here.'));
  list.append(h('div', { class: 'row', style: { padding: '8px 12px', gap: '6px' } },
    h('button', { class: 'btn small', type: 'button', onclick: newProfile }, 'New profile'),
    !readonly && !shared ? h('button', { class: 'btn small', type: 'button', onclick: renameProfile }, 'Rename') : null,
    !readonly ? h('button', { class: 'btn small', type: 'button', onclick: historyDlg }, 'History') : null,
    !readonly && !shared ? h('button', { class: 'btn small', type: 'button', onclick: deleteProfile }, 'Delete') : null,
    !readonly ? h('button', { class: 'btn small', type: 'button', onclick: importDlg }, 'Import .user.xml') : null,
    h('a', { class: 'btn small', href: api.exportProfileUrl(c.prof.name), download: '' }, 'Export')));
  list.append(h('div', { class: 'group' }, 'Built-in categories'));
  for (const cat of c.prof.effective.categories.filter((x) => c.builtinNames.has(x.name))) list.append(item(cat, true));
  list.append(h('div', { class: 'group' }, 'My categories'));
  const mine = c.prof.effective.categories.filter((x) => !c.builtinNames.has(x.name));
  if (!mine.length) list.append(h('div', { class: 'muted', style: { padding: '6px 14px', fontSize: '13px' } }, readonly ? 'Make your own profile to add categories.' : 'None yet.'));
  for (const cat of mine) list.append(item(cat, false));
  c.editEl = edit;
  if (c.sel) select(c.sel.cat, c.sel.builtin, c.sel.isNew); else edit.append(h('div', { class: 'empty' }, 'Pick a category to see or edit it.'));

  function item(cat, builtin) {
    const on = c.sel && c.sel.cat.name === cat.name;
    return h('div', { class: 'cat-item' + (on ? ' sel' : ''), onclick: () => select(cat, builtin, false) },
      h('span', {}, cat.name), h('span', { class: 'muted', style: { fontSize: '12px', color: on ? 'inherit' : '' } }, cat.auto ? 'auto' : `${cat.members.length} rules`));
  }
}

function select(cat, builtin, isNew) {
  const c = C;
  c.sel = { cat: JSON.parse(JSON.stringify(cat)), builtin, isNew };
  const cur = c.sel.cat;
  cur.auto = { keywords: [], words: [], match_content: false, min_hits: 3, ...(cur.auto || {}) };
  cur.exclude = cur.exclude || [];
  const E = clear(c.editEl);
  const ro = c.prof.readonly || builtin;
  const name = h('input', { class: 'field', value: cur.name, 'aria-label': 'Category name', placeholder: 'Category name', disabled: ro, style: { fontSize: '18px', fontWeight: 600, maxWidth: '380px' } });
  const words = h('input', { class: 'field mono', value: cur.auto.words.join(', '), disabled: ro, 'aria-label': 'Whole words', placeholder: 'sic, cpca' });
  const kw = h('input', { class: 'field mono', value: cur.auto.keywords.join(', '), disabled: ro, 'aria-label': 'Anywhere in the name', placeholder: 'vpn, ike' });
  const content = h('input', { type: 'checkbox', disabled: ro }); content.checked = !!cur.auto.match_content;
  const minHits = h('input', { class: 'field mono', value: String(cur.auto.min_hits || 3), disabled: ro, style: { width: '64px' }, 'aria-label': 'Minimum hits' });
  const members = h('div', { class: 'members' });
  const find = h('input', { class: 'field mono', placeholder: 'Search sections to add by hand', 'aria-label': 'Search sections to add', disabled: ro, style: { flex: 1 } });
  const rx = h('input', { type: 'checkbox', disabled: ro, 'aria-label': 'Search as a regex' });
  const suggest = h('div', { class: 'preview pv-suggest hidden' });
  const preview = h('div', { class: 'preview' });
  const excludedBox = h('div', {});
  const pvCount = h('span', { class: 'muted mono', style: { fontSize: '12px' } });
  const entrySel = h('select', { class: 'field', 'aria-label': 'Preview in cpinfo' }, c.entries.map((e) => new Option(e.nickname || e.facts?.Hostname || e.filename, e.id, false, e.id === c.previewEntry)));
  let inCat = new Set();   // section ids currently in the category (from the last preview)
  entrySel.onchange = () => { c.previewEntry = entrySel.value; runPreview(); drawSuggest(); };

  const list = (el) => el.value.split(',').map((x) => x.trim()).filter(Boolean);
  const collect = () => {
    cur.name = name.value.trim();
    const k = list(kw), w = list(words);
    cur.auto = k.length || w.length ? { keywords: k, words: w, match_content: content.checked, min_hits: Math.max(1, parseInt(minHits.value, 10) || 3) } : null;
    return cur;
  };
  const drawMembers = () => {
    clear(members);
    if (!cur.members.length) members.append(h('div', { class: 'muted', style: { fontSize: '13px' } }, 'Nothing added by hand yet.'));
    cur.members.forEach((m, i) => members.append(h('div', { class: 'm' }, h('span', { style: { flex: 1 } }, m.name),
      m.regex ? h('span', { class: 'muted' }, 'pattern') : null,
      !ro ? h('button', { class: 'btn small', type: 'button', onclick: () => { cur.members.splice(i, 1); drawMembers(); runPreview(); } }, 'Remove') : null)));
  };
  const isAuto = (why) => /^(name|word|content):/.test(why || '');
  const row = (label, why, btn) => h('div', { class: 'pv-row' }, h('span', { class: 'pv-name' }, label), h('span', { class: 'muted pv-why' }, why || ''), btn || null);
  const runPreview = debounce(async () => {
    const cat = collect();
    if (!c.previewEntry) { clear(preview).append(h('div', {}, 'Load a cpinfo to preview.')); return; }
    try {
      const r = await api.previewCategory(c.previewEntry, { ...cat, name: cat.name || 'preview', auto: cat.auto, exclude: cur.exclude });
      const paths = await treeNames(c.previewEntry);
      inCat = new Set(r.ids);
      clear(preview);
      pvCount.textContent = `${r.ids.length} sections${r.excluded.length ? `, ${r.excluded.length} excluded` : ''}`;
      for (const id of r.ids.slice(0, 1000)) {
        const why = r.why[id];
        preview.append(row(paths.get(id) || r.names[id], why, !ro && isAuto(why)
          ? h('button', { class: 'btn small', type: 'button', title: 'Leave this section out of the category', onclick: () => { cur.exclude.push(r.names[id]); runPreview(); } }, 'Exclude') : null));
      }
      if (!r.ids.length) preview.append(h('div', { class: 'muted' }, 'Nothing matches yet.'));
      clear(excludedBox);
      const here = new Set(r.excluded.map((x) => x.name));
      const elsewhere = cur.exclude.filter((x) => !here.has(x));
      if (r.excluded.length || elsewhere.length) {
        const box = h('div', { class: 'preview' });
        for (const x of r.excluded) box.append(row(paths.get(x.id) || x.name, x.why, !ro ? h('button', { class: 'btn small', type: 'button', onclick: () => { cur.exclude = cur.exclude.filter((n) => n !== x.name); runPreview(); } }, 'Include again') : null));
        for (const n of elsewhere) box.append(row(n, 'not in this cpinfo', !ro ? h('button', { class: 'btn small', type: 'button', onclick: () => { cur.exclude = cur.exclude.filter((y) => y !== n); runPreview(); } }, 'Remove') : null));
        excludedBox.append(h('h2', {}, `Excluded (${cur.exclude.length})`), h('div', { class: 'muted', style: { fontSize: '13px', marginBottom: '6px' } }, 'The automatic pickers leave these out. Sections added by hand are never excluded.'), box);
      }
      drawSuggest();
    } catch (e) { clear(preview).append(h('div', {}, e.message)); pvCount.textContent = ''; }
  }, 250);
  [kw, words, minHits].forEach((x) => { x.oninput = runPreview; });
  content.onchange = runPreview;

  // add by hand: a live search over this cpinfo's sections; each match can be added, or all of them as one pattern.
  // Regex mode: the typed pattern is matched by the server's own rule matcher (the preview endpoint), so what is
  // listed here is exactly what the saved rule will pick, and an invalid pattern shows the server's message.
  let suggestSeq = 0;
  const addPattern = (pattern) => { cur.members.push({ name: pattern, regex: true }); find.value = ''; drawMembers(); runPreview(); drawSuggest(); };
  const drawSuggest = async () => {
    const seq = ++suggestSeq;
    const typed = find.value.trim();
    suggest.classList.toggle('hidden', !typed);
    if (!typed || !c.previewEntry) return;
    const secs = await sectionList(c.previewEntry);
    let hits;
    if (rx.checked) {
      let r;
      try {
        r = await api.previewCategory(c.previewEntry, { name: 'regex', members: [{ name: typed, regex: true }], auto: null, exclude: [] });
      } catch (e) {
        if (seq === suggestSeq) clear(suggest).append(h('div', { class: 'pv-head' }, h('b', {}, 'Not a valid pattern: '), h('span', { class: 'mono' }, e.message.replace(/^Category 'regex': /, ''))));
        return;
      }
      const ids = new Set(r.ids);
      hits = secs.filter((s) => ids.has(s.id));
    } else {
      const q = typed.toLowerCase();
      hits = secs.filter((s) => s.name.toLowerCase().includes(q) || s.path.toLowerCase().includes(q));
    }
    if (seq !== suggestSeq) return;   // a newer keystroke already drew
    const fresh = hits.filter((s) => !inCat.has(s.id));
    const addAll = rx.checked
      ? h('button', { class: 'btn small', type: 'button', title: 'Adds this regex as one rule; it keeps matching in every cpinfo', onclick: () => addPattern(typed) }, 'Add this regex')
      : fresh.length > 1 ? h('button', { class: 'btn small', type: 'button', title: 'Adds one rule that keeps matching this text in every cpinfo', onclick: () => {
        addPattern('(?i)' + typed.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
      } }, `Add all ${fresh.length} as a pattern`) : null;
    clear(suggest).append(h('div', { class: 'row between pv-head' },
      h('b', {}, `${hits.length} sections match ${rx.checked ? `/${typed}/` : `"${typed}"`}${hits.length ? `, ${fresh.length} not in the category yet` : ''}`),
      addAll));
    for (const s of hits.slice(0, 200)) {
      const added = inCat.has(s.id);
      suggest.append(row(s.path, added ? 'in category' : '', added ? null : h('button', { class: 'btn small', type: 'button', onclick: () => {
        cur.members.push({ name: s.name, regex: false }); cur.exclude = cur.exclude.filter((n) => n !== s.name); drawMembers(); runPreview();
      } }, 'Add')));
    }
    if (hits.length > 200) suggest.append(h('div', { class: 'muted', style: { padding: '4px 0' } }, `${hits.length - 200} more; type more to narrow.`));
  };
  find.oninput = debounce(drawSuggest, 150);
  find.onkeydown = (e) => { if (e.key === 'Escape') { find.value = ''; drawSuggest(); } };
  rx.onchange = () => {
    find.placeholder = rx.checked ? 'Regex on section names, e.g. ^/var/log/messages(\\.\\d+)?$' : 'Search sections to add by hand';
    drawSuggest();
  };

  const save = async () => {
    const cat = collect();
    if (!cat.name) { toast('Give the category a name.'); return; }
    try {
      await api.putCategory(c.prof.name, c.sel.originalName || cat.name,
        { name: cat.name, members: cat.members, auto: cat.auto, exclude: cur.exclude, replace: true, hidden: false }, c.prof.version);
      toast('Saved. Previous version kept in History.');
      c.prof = await api.profile(c.prof.name);
      c.sel = { cat: c.prof.effective.categories.find((x) => x.name === cat.name), builtin: false, isNew: false };
      draw();
    } catch (e) { toastError(e.message, e.debug); }
  };
  const remove = async () => {
    const ok = await dialog('Delete this category?', h('p', {}, `${cur.name} is removed from profile ${c.prof.name}. History keeps the old version.`), [['Cancel', false], ['Delete', true, 'primary']]);
    if (!ok) return;
    try { await api.deleteCategory(c.prof.name, cur.name, c.prof.version); c.prof = await api.profile(c.prof.name); c.sel = null; draw(); } catch (e) { toastError(e.message, e.debug); }
  };
  const duplicate = async () => {
    if (c.prof.readonly) { toast('Default is read-only: make a profile first (New profile).'); return; }
    select({ ...collect(), name: cur.name + ' (mine)', auto: cur.auto, exclude: cur.exclude }, false, true);
  };
  c.sel.originalName = isNew ? null : cat.name;

  const hint = (text) => h('div', { class: 'muted', style: { fontSize: '13px' } }, text);
  put(E,
    h('div', { class: 'row between' }, name, h('div', { class: 'row' },
      builtin || c.prof.readonly ? h('button', { class: 'btn', type: 'button', onclick: duplicate }, 'Copy to my categories') : null,
      !ro && !isNew ? h('button', { class: 'btn', type: 'button', onclick: remove }, 'Delete') : null,
      !ro ? h('button', { class: 'btn primary', type: 'button', onclick: save }, 'Save') : null)),
    ro ? h('div', { class: 'muted' }, builtin ? 'Built-in category (read-only). Copy it to make your own version.' : 'Profile default is read-only.') : null,
    h('h2', {}, 'Pick up automatically'),
    h('label', {}, hint('Whole words in the section name or path (comma separated): "sic" does not pick basic_types.xsd'), words),
    h('label', {}, hint('Anywhere in the section name or path (comma separated)'), kw),
    h('div', { class: 'row' }, h('label', { class: 'check' }, content, 'Also match section content, at least'), minHits, h('span', {}, 'hits per section')),
    hint('Anything picked up here that you do not want: press Exclude next to it in the preview.'),
    h('h2', {}, 'Add by hand'),
    !ro ? h('div', { class: 'row' }, find, h('label', { class: 'check', title: 'Type a regular expression (Python syntax; DiagnosticsView (?<name>...) groups work too). It is added as typed, not escaped.' }, rx, 'Regex')) : null,
    suggest,
    members,
    h('div', { class: 'row between' }, h('h2', {}, 'Preview'), h('div', { class: 'row' }, pvCount, entrySel)),
    preview,
    excludedBox);
  drawMembers();
  runPreview();
  for (const el of c.root.querySelectorAll('.cat-item')) el.classList.toggle('sel', el.firstChild.textContent === cur.name);
}

const sectionCache = new Map();
async function sectionList(entryId) {
  if (sectionCache.has(entryId)) return sectionCache.get(entryId);
  const out = [];
  const walk = (nodes) => { for (const n of nodes) { if (n.id !== null) out.push({ id: n.id, name: n.path || n.name, path: n.path || n.name }); /* files: the section name is the full path */ walk(n.children || []); } };
  walk(await api.tree(entryId));
  sectionCache.set(entryId, out);
  return out;
}

const treeCache = new Map();
async function treeNames(entryId) {
  if (treeCache.has(entryId)) return treeCache.get(entryId);
  const map = new Map();
  const walk = (nodes) => { for (const n of nodes) { if (n.id !== null) map.set(n.id, n.path || n.name); walk(n.children || []); } };
  walk(await api.tree(entryId));
  treeCache.set(entryId, map);
  return map;
}

// New profile: empty (built-in rules only) or a copy of any profile, the shared global one or a personal one
async function newProfile() {
  const c = C;
  const name = h('input', { class: 'field', placeholder: 'your-name', 'aria-label': 'Profile name' });
  let list = [];
  try { list = await api.profiles(); } catch { /* offer the current one only */ }
  const from = h('select', { class: 'field', 'aria-label': 'Start from' },
    new Option('Empty: built-in rules only', 'default'),
    list.filter((p) => p.name !== 'default').map((p) => new Option(`Copy of ${p.name}${p.shared ? ' (shared)' : ''}`, p.name)));
  from.value = c.prof.name !== 'default' && list.some((p) => p.name === c.prof.name) ? c.prof.name : 'default';
  const ok = await dialog('New profile', h('div', { style: { display: 'grid', gap: '8px' } }, name,
    h('label', { class: 'muted', style: { fontSize: '13px' } }, 'Start from'), from,
    h('div', { class: 'muted', style: { fontSize: '13px' } }, 'A copy takes everything in that profile: categories, general info lines, tables, viewers and CPView sections. '
      + 'After that the two are independent. Names: letters, digits, dots, dashes, underscores. Everyone on the server can use and edit it; '
      + 'your choice of profile is remembered in this browser only.')),
  [['Cancel', false], ['Create', true, 'primary']]);
  if (!ok) return;
  try {
    await api.createProfile(name.value.trim(), from.value);
    await refreshProfiles(name.value.trim());
    render(clear(c.root), c.ctx);
    toast(from.value === 'default' ? `Created ${name.value.trim()}.` : `Created ${name.value.trim()} as a copy of ${from.value}.`, 3000);
  } catch (e) { toastError(e.message, e.debug); }
}

async function renameProfile() {
  const c = C;
  const name = h('input', { class: 'field', value: c.prof.name, 'aria-label': 'New name' });
  if (!(await dialog('Rename profile', name, [['Cancel', false], ['Rename', true, 'primary']]))) return;
  try { await api.renameProfile(c.prof.name, name.value.trim()); await refreshProfiles(name.value.trim()); render(clear(c.root), c.ctx); } catch (e) { toastError(e.message, e.debug); }
}

async function deleteProfile() {
  const c = C;
  if (!(await dialog('Delete profile?', h('p', {}, `Profile ${c.prof.name} and its history are deleted for everyone.`), [['Cancel', false], ['Delete', true, 'primary']]))) return;
  try { await api.deleteProfile(c.prof.name); await refreshProfiles('default'); render(clear(c.root), c.ctx); } catch (e) { toastError(e.message, e.debug); }
}

async function historyDlg() {
  const c = C;
  const list = await api.history(c.prof.name);
  let pick = null;
  const box = h('div', { style: { maxHeight: '320px', overflow: 'auto', display: 'grid' } },
    list.length ? list.map((v) => h('label', { class: 'check', style: { padding: '4px 0' } },
      h('input', { type: 'radio', name: 'ver', onchange: () => { pick = v.version; } }), `Version ${v.version}, ${fmtDate(v.saved_at)}`)) : h('div', { class: 'muted' }, 'No saved versions yet.'));
  if (!(await dialog('Profile history', box, [['Close', false], ['Restore selected', true, 'primary']])) || !pick) return;
  try { await api.restore(c.prof.name, pick); toast(`Restored version ${pick} (saved as a new version).`); render(clear(c.root), c.ctx); } catch (e) { toastError(e.message, e.debug); }
}

async function importDlg() {
  const c = C;
  const input = h('input', { type: 'file', multiple: true, accept: '.xml' });
  if (!(await dialog('Import DiagnosticsView .user.xml files', h('div', { style: { display: 'grid', gap: '8px' } }, input,
    h('div', { class: 'muted', style: { fontSize: '13px' } }, 'Categories, GeneralInfo, TableViewPrefs and SectionDefaults (.user.xml or .xml). Replaces this profile’s overrides; History keeps the old version.')),
  [['Cancel', false], ['Import', true, 'primary']]))) return;
  const files = {};
  for (const f of input.files) files[f.name] = await f.text();
  try { await api.importProfile(c.prof.name, files); toast('Imported.'); render(clear(c.root), c.ctx); } catch (e) { toastError(e.message, e.debug); }
}
