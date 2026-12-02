import { api } from './api.js';
import { h, put, clear, debounce, toast, dialog, markedText, highlight, queryRegex, prefs } from './util.js';
import { folderLayout, bundle, colPathAfterTick, nameMatches, contentGroups } from './folders.js';
import { groupTopics } from './topics.js';
import { TextView } from './textview.js';
import { tableView, sqliteView } from './views.js';
import { cpviewView } from './cpview.js';
import { policyView } from './policy.js';
import { splitPane } from './split.js';

let S = null;           // viewer state for the open entry
let textView = null;

export function destroy() {
  if (textView) { textView.destroy(); textView = null; }
  if (S && S.cpvStop) S.cpvStop();
  window.removeEventListener('keydown', onKey);
  window.removeEventListener('cpv-theme', onTheme);
  S = null;
}

// Keyboard shortcuts (identical in every theme; the Console theme shows them in its key bar).
function onKey(e) {
  if (!S) return;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
  if (e.key === '/' && !typing) { e.preventDefault(); S.el.nav.querySelector('input.field')?.focus(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f' && S.el.findIn && document.body.contains(S.el.findIn)) { e.preventDefault(); S.el.findIn.focus(); S.el.findIn.select(); }
  else if (e.altKey && (e.key === 'ArrowRight' || e.key === 'ArrowLeft') && S.tabs.length) {
    e.preventDefault();
    activate((S.active + (e.key === 'ArrowRight' ? 1 : -1) + S.tabs.length) % S.tabs.length);
  }
}

function onTheme() { if (S) { drawNavList(); drawStatus(); } }

function drawStatus() {
  const s = S;
  if (!s || !s.entry) return;
  const f = s.entry.facts || {};
  const t = s.tabs[s.active];
  s.ctx.setStatus([f.Hostname, [f.Version, f.Type].filter(Boolean).join(' '), `${s.nodes.size} sections`,
    s.ticked.length ? `ticked: ${s.ticked.join(', ')}` : null,
    t ? `open: ${labelOf(t.sid)}` : null,
    s.entry.search_status === 'building' ? 'search index building' : null].filter(Boolean).join('   |   '));
}

export async function render(root, ctx, entryId, restore) {
  destroy();
  prefs.set({ lastEntry: entryId });
  S = {
    ctx, id: entryId, entry: null, tree: [], nodes: new Map(), cats: {}, builtin: [], custom: [],
    ticked: [], expanded: new Set(), moreOpen: false, tabs: [], active: -1,
    search: { q: '', mode: 'word', scoped: true }, hits: null, find: { q: '', hits: [], pos: -1 },
    giOpen: prefs.get().giOpen !== false,
  };
  const s = S;
  root.append(h('div', { class: 'empty' }, 'Opening...'));
  try {
    s.entry = await api.entry(entryId);
    if (s.entry.status !== 'ready') { clear(root).append(h('div', { class: 'empty' }, `This cpinfo is ${s.entry.status}.`)); return; }
    if (s.entry.kind === 'cpview') { renderCpviewOnly(root, ctx, restore); return; }
    s.tree = await api.tree(entryId);
  } catch (e) { clear(root).append(h('div', { class: 'empty' }, e.message)); return; }
  if (S !== s) return;
  api.policy(entryId).then((p) => { if (S === s) { s.policyAvailable = p.available; drawGeneralInfo(); } }).catch(() => {});
  indexTree(s.tree, null);
  if (restore) applyRestore(restore);
  ctx.setEntryLabel(`${s.entry.nickname || s.entry.filename}${s.entry.case_number ? ' / ' + s.entry.case_number : ''}`);
  ctx.shareButton.classList.remove('hidden');
  ctx.shareButton.onclick = share;
  ctx.onProfileChange.add(() => { loadProfile(); });
  window.addEventListener('keydown', onKey);
  window.addEventListener('cpv-theme', onTheme);

  // layout
  const nav = h('aside', { class: 'nav-pane' });
  const split = h('div', { class: 'splitter', 'aria-label': 'Resize navigator' });
  const main = h('section', { class: 'main-pane' });
  const view = h('div', { class: 'viewer' }, nav, split, main);
  clear(root).append(view);
  splitPane(view, split, nav, { key: 'nav', cssVar: '--navw', min: 200, restMin: 360 });

  s.el = { nav, main };
  buildNav();
  buildMain();
  await loadProfile();
  if (s.tabs.length) activate(Math.max(0, s.active));
}

function renderCpviewOnly(root, ctx, restore) {
  const s = S;
  ctx.setEntryLabel(`${s.entry.nickname || s.entry.filename} (CPView history)`);
  const cpv = (restore && restore.tabs && (restore.tabs.find((x) => x.kind === 'cpview') || {}).cpv) || {};
  s.tabs = [{ kind: 'cpview', cpv }]; s.active = 0;
  ctx.shareButton.classList.remove('hidden');
  ctx.shareButton.onclick = share;
  const box = h('div', { class: 'content', style: { height: '100%' } });
  clear(root).append(box);
  s.cpvStop = null;
  cpviewView(box, s.id, ctx.profile, cpv, () => {}).then((stop) => { s.cpvStop = stop; });
}

function applyRestore(st) {
  const s = S;
  if (st.ticked) s.ticked = st.ticked;
  if (st.search) s.search = { ...s.search, ...st.search };
  if (st.tabs) s.tabs = st.tabs.filter((t) => t.kind === 'cpview' || t.kind === 'policy' || s.nodes.has(t.sid)).map((t) => (t.kind === 'cpview'
    ? { kind: 'cpview', cpv: t.cpv || {} } : t.kind === 'policy' ? { kind: 'policy', pol: t.pol || {} }
    : { sid: t.sid, viewer: t.viewer || null, line: t.line || 1, highlight: t.highlight || null, find: t.find || '' }));
  s.active = Math.min(st.active ?? 0, s.tabs.length - 1);
  if (st.profile) { s.ctx.profile = st.profile; const sel = document.getElementById('pref-profile'); if ([...sel.options].some((o) => o.value === st.profile)) sel.value = st.profile; }
}

function indexTree(nodes, parent) {
  for (const n of nodes) {
    if (n.id !== null && n.id !== undefined) S.nodes.set(n.id, { ...n, parent });
    indexTree(n.children || [], n.id !== null ? n.id : parent);
  }
}

function pathOf(sid) {
  if (sid === undefined) return 'CPView history';
  const parts = [];
  let n = S.nodes.get(sid);
  while (n) { parts.unshift(n.path || n.name); n = n.parent !== null && n.parent !== undefined ? S.nodes.get(n.parent) : null; }
  return parts.join(' / ');
}

function parentName(sid) {
  const n = S.nodes.get(sid);
  const p = n && n.parent !== null && n.parent !== undefined ? S.nodes.get(n.parent) : null;
  return p ? (p.name || '(unnamed)') : 'top level';
}

// cpinfo sometimes collects the same file more than once: say which copy a row is
function copyNote(sid) {
  const s = S;
  if (!s.copies) {
    s.copies = new Map();
    const byPath = new Map();
    for (const [id, n] of s.nodes) if (n.kind === 'file' && n.path) { if (!byPath.has(n.path)) byPath.set(n.path, []); byPath.get(n.path).push(id); }
    for (const ids of byPath.values()) if (ids.length > 1) ids.sort((a, b) => a - b).forEach((id, i) => s.copies.set(id, `copy ${i + 1} of ${ids.length}`));
  }
  const c = s.copies.get(sid);
  return c ? h('span', { class: 'muted', style: { fontWeight: 400 } }, `  (${c})`) : null;
}

// highlight each search term inside a file name
function markedName(name, q) {
  const terms = [...String(q).matchAll(/"([^"]+)"|(\S+)/g)].map((m) => (m[1] ?? m[2]).replace(/\*$/, ''))
    .filter((t) => t && !/^(AND|OR|NOT)$/.test(t)).map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  return terms.length ? highlight(name, new RegExp(terms.join('|'), 'gi')) : [document.createTextNode(name)];
}

function labelOf(sid) {
  const n = S.nodes.get(sid);
  return n ? (n.path || n.name || '(unnamed)') : `#${sid}`;
}

async function loadProfile() {
  const s = S;
  try {
    const [prof, base, cats, gi] = await Promise.all([api.profile(s.ctx.profile), api.profile('default'),
      api.categories(s.id, s.ctx.profile), api.generalInfo(s.id, s.ctx.profile)]);
    if (S !== s) return;
    const builtinNames = new Set(base.effective.categories.map((c) => c.name));
    const names = prof.effective.categories.map((c) => c.name);
    s.builtin = names.filter((n) => builtinNames.has(n));
    s.custom = names.filter((n) => !builtinNames.has(n));
    s.cats = cats;
    s.ticked = s.ticked.filter((t) => names.includes(t));
    s.gi = gi;
  } catch (e) { toast(e.message); }
  drawGeneralInfo();
  drawNavList();
  if (s.search.q) runSearch();
}

// ---------- navigator ----------
function buildNav() {
  const s = S;
  const q = h('input', { class: 'field', value: s.search.q, placeholder: 'Search all sections', 'aria-label': 'Search sections', style: { flex: 1 } });
  const word = h('button', { class: 'btn', type: 'button' }, 'Word');
  const cont = h('button', { class: 'btn', type: 'button' }, 'Contains');
  const scoped = h('input', { type: 'checkbox' });
  scoped.checked = s.search.scoped;
  const info = h('span', { class: 'muted', style: { fontSize: '12px' } });
  const setMode = (m) => { s.search.mode = m; word.classList.toggle('on', m === 'word'); cont.classList.toggle('on', m === 'contains'); runSearch(); };
  word.onclick = () => setMode('word');
  cont.onclick = () => setMode('contains');
  word.classList.toggle('on', s.search.mode === 'word'); cont.classList.toggle('on', s.search.mode === 'contains');
  q.oninput = debounce(() => { s.search.q = q.value; runSearch(); }, 350);
  q.onkeydown = (e) => { if (e.key === 'Enter') { s.search.q = q.value; runSearch(); } if (e.key === 'Escape') { q.value = ''; s.search.q = ''; runSearch(); } };
  scoped.onchange = () => { s.search.scoped = scoped.checked; syncScope(); runSearch(); };
  s.el.searchInfo = info;
  s.el.searchBox = q; s.el.scoped = scoped; s.el.scopedLbl = h('span');
  s.el.list = h('div', { class: 'nav-scroll' });
  s.el.nav.append(h('div', { class: 'nav-search' }, h('div', { class: 'row', style: { gap: '6px', flexWrap: 'nowrap' } }, q, word, cont),
    h('div', { class: 'row between', style: { fontSize: '12px' } }, info, h('label', { class: 'check' }, scoped, s.el.scopedLbl))), s.el.list);
  syncScope();
}

// The search-scope checkbox only means something when categories are ticked: say so, and show the scope.
function syncScope() {
  const s = S;
  if (!s.el.scoped) return;
  const n = s.ticked.length;
  s.el.scoped.disabled = !n;
  s.el.scopedLbl.textContent = n ? `search only ticked (${n})` : 'search only ticked: none ticked';
  s.el.scopedLbl.parentElement.title = n ? `When on, search looks only inside: ${s.ticked.join(', ')}` : 'Tick a category to limit search to it';
  s.el.scopedLbl.parentElement.classList.toggle('muted', !n);
  s.el.searchBox.placeholder = n && s.search.scoped ? `Search ${n} ticked categor${n === 1 ? 'y' : 'ies'}` : 'Search all sections';
}

function tickedSections() {
  const ids = new Set();
  for (const t of S.ticked) for (const id of S.cats[t] || []) ids.add(id);
  return [...ids];
}

async function runSearch() {
  const s = S;
  if (!s.search.q.trim()) { s.hits = null; s.el.searchInfo.textContent = ''; drawNavList(); return; }
  const params = { q: s.search.q, mode: s.search.mode, limit: 2000 };
  if (s.search.scoped && s.ticked.length) params.sections = tickedSections().join(',');
  s.el.searchInfo.textContent = 'Searching...';
  try {
    const t0 = performance.now();
    const r = await api.search(s.id, params);
    if (S !== s) return;
    s.hits = r.hits;
    const secs = new Set(r.hits.map((x) => x.section_id)).size;
    const where = params.sections ? ` (ticked categories only)` : '';
    s.el.searchInfo.textContent = `${r.hits.length}${r.truncated ? '+' : ''} hits in ${secs} files${where}, ${Math.round(performance.now() - t0)} ms`;
  } catch (e) {
    s.el.searchInfo.textContent = e.message;
    s.hits = [];
    if (e.status === 409) {            // search index still building: retry shortly
      clearTimeout(s.searchRetry);
      s.searchRetry = setTimeout(() => { if (S === s) runSearch(); }, 2000);
    }
  }
  drawNavList();
}

function catRow(name, n, on, onToggle) {
  const box = h('input', { type: 'checkbox', 'aria-label': `Filter by ${name}` });
  box.checked = on;
  box.onclick = (e) => { e.stopPropagation(); onToggle(); };
  return h('div', { class: 'trow', onclick: onToggle, title: on ? 'Untick to close' : 'Tick to show its sections' },
    box, h('span', { class: 'tw' }, on ? '▾' : '▸'), h('span', { class: 'lbl', style: on ? { fontWeight: 600 } : {} }, name), h('span', { class: 'cnt' }, String(n)));
}

function toggleTick(name) {
  const s = S;
  s.ticked = s.ticked.includes(name) ? s.ticked.filter((x) => x !== name) : s.ticked.concat([name]);
  s.colPath = colPathAfterTick(s.colPath || [], s.ticked, name);   // Columns: show what was just selected
  drawNavList();
  if (s.search.q && s.search.scoped) runSearch();
}

function secRow(sid, indent, label) {
  const s = S;
  const cur = s.tabs[s.active] && s.tabs[s.active].sid === sid;
  return h('div', { class: 'trow' + (cur ? ' sel' : ''), style: { paddingLeft: (12 + indent) + 'px' }, onclick: () => openSection(sid), title: pathOf(sid) },
    h('span', { class: 'lbl' }, label || labelOf(sid)));
}

// A ticked category's sections: plain sections first, then files bundled into collapsible folders.
function members(L, cat) {
  const s = S;
  const ids = s.cats[cat] || [];
  const b = bundle(ids.map((id) => ({ id, label: labelOf(id) })));
  // logical sub-categories for the plain sections; duplicate names show their parent
  const seen = new Map();
  for (const it of b.plain) seen.set(it.label, (seen.get(it.label) || 0) + 1);
  const label = (it) => (seen.get(it.label) > 1 ? `${it.label}  (in ${parentName(it.id)})` : it.label);
  const topics = groupTopics(b.plain);
  const folderRow = (key, name, count, depth, defaultOpen = false) => {
    const open = defaultOpen ? !s.expanded.has('x' + key) : s.expanded.has(key);
    const toggle = () => {
      const k = defaultOpen ? 'x' + key : key;
      s.expanded.has(k) ? s.expanded.delete(k) : s.expanded.add(k);
      drawNavList();
    };
    L.append(h('div', { class: 'trow', style: { paddingLeft: (34 + depth * 14) + 'px' }, onclick: toggle },
      h('span', { class: 'tw' }, open ? '▾' : '▸'), h('span', { class: 'lbl', style: { fontFamily: 'var(--font-ui)' } }, name),
      h('span', { class: 'cnt' }, String(count))));
    return open;
  };
  for (const g of topics.groups) {
    const total = g.items.length + g.subs.reduce((n, x) => n + x.items.length, 0);
    if (!folderRow(`t:${cat}:${g.name}`, g.name, total, 0)) continue;
    for (const it of g.items) L.append(secRow(it.id, 34 + 14 + 16, label(it)));
    for (const sub of g.subs) {
      if (!folderRow(`t:${cat}:${g.name}:${sub.name}`, sub.name, sub.items.length, 1)) continue;
      for (const it of sub.items) L.append(secRow(it.id, 34 + 28 + 16, label(it)));
    }
  }
  if (topics.groups.length && topics.rest.length) {
    if (folderRow(`t:${cat}:__other`, 'Other', topics.rest.length, 0)) for (const it of topics.rest) L.append(secRow(it.id, 34 + 14 + 16, label(it)));
  } else {
    for (const it of topics.rest) L.append(secRow(it.id, 34, label(it)));
  }
  const files = ids.length - b.plain.length;
  const openByDefault = files <= 15;
  const draw = (f, depth) => {
    const key = `b:${cat}:${f.path}`;
    const open = openByDefault ? !s.expanded.has('x' + key) : s.expanded.has(key);
    const toggle = () => {
      if (openByDefault) { s.expanded.has('x' + key) ? s.expanded.delete('x' + key) : s.expanded.add('x' + key); }
      else { s.expanded.has(key) ? s.expanded.delete(key) : s.expanded.add(key); }
      drawNavList();
    };
    L.append(h('div', { class: 'trow', style: { paddingLeft: (34 + depth * 14) + 'px' }, onclick: toggle, title: f.path },
      h('span', { class: 'tw' }, open ? '▾' : '▸'), h('span', { class: 'lbl' }, f.name + '/'), h('span', { class: 'cnt' }, String(f.count))));
    if (!open) return;
    for (const sub of f.folders) draw(sub, depth + 1);
    for (const file of f.files) L.append(secRow(file.id, 34 + (depth + 1) * 14 + 16, file.name));
  };
  for (const f of b.folders) draw(f, 0);
}

function drawNavList() {
  const s = S;
  drawStatus();
  syncScope();
  const L = clear(s.el.list);
  if (s.hits) {
    L.append(h('div', { class: 'group' }, 'Search results', h('button', { class: 'btn link', type: 'button', onclick: () => { s.search.q = ''; s.el.nav.querySelector('input.field').value = ''; runSearch(); } }, 'clear')));
    // two groups: files whose name matches the search, and files whose content has it
    const scope = s.search.scoped && s.ticked.length ? new Set(tickedSections()) : null;
    const named = nameMatches([...s.nodes].map(([id, n]) => [id, n.path || n.name || '']), s.search.q, s.search.mode, scope);
    const content = contentGroups(s.hits);
    s.hitsOpen = s.hitsOpen || { names: true, content: true };
    const box = h('div', { class: 'hits' });
    const head = (key, title, note) => {
      const open = s.hitsOpen[key];
      box.append(h('div', { class: 'hit-group', role: 'button', tabindex: '0', 'aria-expanded': String(open),
        onclick: () => { s.hitsOpen[key] = !open; drawNavList(); } },
      h('span', { class: 'tw' }, open ? '▾' : '▸'), h('span', { class: 'lbl' }, title), h('span', { class: 'muted' }, note)));
      return open;
    };
    const more = (n) => { if (n > 400) box.append(h('div', { class: 'muted', style: { padding: '4px 12px', fontSize: '12px' } }, `${n - 400} more; refine the search.`)); };
    if (named.length && head('names', 'File name matches', `${named.length} files`)) {
      for (const sid of named.slice(0, 400)) {
        box.append(h('div', { class: 'hit', onclick: () => openSection(sid) },
          h('div', { class: 'sec' }, h('span', { class: 'lbl' }, markedName(labelOf(sid), s.search.q), copyNote(sid)))));
      }
      more(named.length);
    }
    if (content.length && head('content', 'Files containing it', `${s.hits.length} hits in ${content.length}`)) {
      for (const [sid, list] of content.slice(0, 400)) {
        box.append(h('div', { class: 'hit', onclick: () => openSection(sid, list[0].line, s.search.q) },
          h('div', { class: 'sec' }, h('span', { class: 'lbl' }, labelOf(sid), copyNote(sid)), h('span', { class: 'muted' }, String(list.length))),
          h('div', { class: 'snip' }, `${list[0].line}: `, markedText(list[0].snippet))));
      }
      more(content.length);
    }
    if (!s.hits.length && !named.length) box.append(h('div', { class: 'empty', style: { padding: '12px' } }, 'No matches.'));
    L.append(box);
  }
  if (document.documentElement.dataset.theme === 'columns') { drawColumns(L); return; }
  // built-in categories: always folders
  L.append(h('div', { class: 'group' }, 'Categories', h('span', { class: 'muted', style: { fontWeight: 400 } }, s.ticked.length ? `${tickedSections().length} sections ticked` : '')));
  for (const name of s.builtin) {
    const on = s.ticked.includes(name);
    L.append(catRow(name, (s.cats[name] || []).length, on, () => toggleTick(name)));
    if (on) members(L, name);
  }
  // custom categories: 5 folder slots + "More categories" dropdown
  if (s.custom.length) {
    const { folders, overflow } = folderLayout(s.custom, s.ticked);
    L.append(h('div', { class: 'group' }, 'My categories', h('span', { class: 'muted', style: { fontWeight: 400 } }, `${folders.length} of 5 shown`)));
    for (const name of folders) {
      const on = s.ticked.includes(name);
      L.append(catRow(name, (s.cats[name] || []).length, on, () => toggleTick(name)));
      if (on) members(L, name);
    }
    if (overflow.length) {
      const extraTicked = overflow.filter((n) => s.ticked.includes(n)).length;
      const more = h('div', { class: 'more' }, h('button', { class: 'btn', type: 'button', 'aria-expanded': String(s.moreOpen),
        onclick: () => { s.moreOpen = !s.moreOpen; drawNavList(); } },
      h('span', {}, `More categories (${overflow.length})${extraTicked ? `, ${extraTicked} ticked` : ''}`), h('span', {}, s.moreOpen ? '▴' : '▾')));
      if (s.moreOpen) more.append(h('div', { class: 'more-list' }, overflow.map((name) => {
        const box = h('input', { type: 'checkbox' }); box.checked = s.ticked.includes(name);
        return h('label', { class: 'trow' }, box, h('span', { class: 'lbl' }, name), h('span', { class: 'cnt' }, String((s.cats[name] || []).length)));
      })));
      more.querySelectorAll('.more-list input').forEach((box, i) => { box.onchange = () => toggleTick(overflow[i]); });
      L.append(more);
    }
  }
  // all sections
  L.append(h('div', { class: 'group' }, 'All sections', h('span', { class: 'muted', style: { fontWeight: 400 } }, `${S.nodes.size}`)));
  const walk = (nodes, depth) => {
    for (let n of nodes) {
      if (n.kind === 'folder') {
        let name = n.name;
        while (n.children && n.children.length === 1 && n.children[0].kind === 'folder') { n = n.children[0]; name += '/' + n.name; }
        if (name !== n.name) n = { ...n, name };
      }
      const kids = n.children || [];
      const key = n.id !== null ? 'n' + n.id : 'f' + depth + n.name;
      const open = s.expanded.has(key);
      const isSel = n.id !== null && s.tabs[s.active] && s.tabs[s.active].sid === n.id;
      const row = h('div', { class: 'trow' + (isSel ? ' sel' : ''), style: { paddingLeft: (12 + depth * 14) + 'px' }, title: n.path || n.name },
        h('span', { class: 'tw' }, kids.length ? (open ? '▾' : '▸') : ''),
        h('span', { class: 'lbl' }, n.name || '(unnamed)'),
        n.id === null ? h('span', { class: 'cnt' }, String(kids.length)) : null);
      row.onclick = () => {
        if (kids.length && (n.id === null || open === false)) { open ? s.expanded.delete(key) : s.expanded.add(key); }
        if (n.id !== null) openSection(n.id); else drawNavList();
      };
      row.querySelector('.tw').onclick = (e) => { e.stopPropagation(); open ? s.expanded.delete(key) : s.expanded.add(key); drawNavList(); };
      L.append(row);
      if (open) walk(kids, depth + 1);
    }
  };
  walk(s.tree, 0);
}


// ---------- one navigator model for every theme ----------
// node: { label, count?, sid?, children?, key }
function categoryChildren(cat, ids = S.cats[cat] || []) {
  const s = S;
  const b = bundle(ids.map((id) => ({ id, label: labelOf(id) })));
  const seen = new Map();
  for (const it of b.plain) seen.set(it.label, (seen.get(it.label) || 0) + 1);
  const leaf = (it, name) => ({ label: name || (seen.get(it.label) > 1 ? `${it.label}  (in ${parentName(it.id)})` : it.label), sid: it.id, key: 's' + it.id });
  const out = [];
  const topics = groupTopics(b.plain);
  for (const g of topics.groups) {
    const kids = [...g.items.map((it) => leaf(it)), ...g.subs.map((sub) => ({ label: sub.name, key: `t:${cat}:${g.name}:${sub.name}`, children: sub.items.map((it) => leaf(it)) }))];
    out.push({ label: g.name, key: `t:${cat}:${g.name}`, children: kids });
  }
  if (topics.groups.length && topics.rest.length) out.push({ label: 'Other', key: `t:${cat}:__other`, children: topics.rest.map((it) => leaf(it)) });
  else out.push(...topics.rest.map((it) => leaf(it)));
  const folder = (f) => ({ label: f.name + '/', key: `b:${cat}:${f.path}`, children: [...f.folders.map(folder), ...f.files.map((x) => leaf(x, x.name))] });
  out.push(...b.folders.map(folder));
  const count = (n) => (n.children ? n.children.reduce((a, c) => a + count(c), 0) : 1);
  for (const n of out) if (n.children) n.count = count(n);
  return out;
}

function treeChildren(nodes) {
  return nodes.map((n) => {
    let node = n; let name = n.name || '(unnamed)';
    if (n.kind === 'folder') while (node.children && node.children.length === 1 && node.children[0].kind === 'folder') { node = node.children[0]; name += '/' + node.name; }
    const kids = node.children || [];
    return { label: name, sid: node.id !== null ? node.id : undefined, key: 'n' + (node.id ?? name), count: kids.length || undefined,
      children: kids.length ? () => treeChildren(kids) : undefined };
  });
}

// Columns theme: the same model as Finder-style columns (pick to drill in; tick to filter).
function drawColumns(L) {
  const s = S;
  s.colPath = s.colPath || [];
  // selected categories are a filter: the next columns show all of them together (or All sections, if opened)
  if (s.colPath[0] !== 'all') s.colPath = s.ticked.length ? (s.colPath[0] === 'ticked' ? s.colPath : ['ticked']) : [];
  const cols = h('div', { class: 'cols' });
  const col0 = h('div', { class: 'col' });
  const catItem = (name, builtin) => {
    const on = s.ticked.includes(name);
    // the whole row selects/deselects, like the circle: the next columns always show everything selected
    const box = h('input', { type: 'checkbox', 'aria-label': `Select ${name}` }); box.checked = on;
    box.onclick = (e) => { e.stopPropagation(); toggleTick(name); };
    return h('div', { class: 'trow' + (on ? ' on' : ''), onclick: () => toggleTick(name) },
      box, h('span', { class: 'lbl' }, name), h('span', { class: 'cnt' }, String((s.cats[name] || []).length)));
  };
  col0.append(h('div', { class: 'group' }, 'Categories', s.ticked.length ? h('span', { class: 'muted', style: { fontWeight: 400 } }, `${s.ticked.length} selected`) : null));
  for (const n of s.builtin) col0.append(catItem(n, true));
  if (s.custom.length) {
    const { folders, overflow } = folderLayout(s.custom, s.ticked);
    col0.append(h('div', { class: 'group' }, 'My categories', h('span', { class: 'muted', style: { fontWeight: 400 } }, `${folders.length} of 5`)));
    for (const n of folders) col0.append(catItem(n, false));
    if (overflow.length) {
      const more = h('div', { class: 'more' }, h('button', { class: 'btn', type: 'button', onclick: () => { s.moreOpen = !s.moreOpen; drawNavList(); } },
        h('span', {}, `More categories (${overflow.length})`), h('span', {}, s.moreOpen ? '▴' : '▾')));
      if (s.moreOpen) more.append(h('div', { class: 'more-list' }, overflow.map((name) => {
        const box = h('input', { type: 'checkbox' }); box.checked = s.ticked.includes(name); box.onchange = () => toggleTick(name);
        return h('label', { class: 'trow' }, box, h('span', { class: 'lbl' }, name), h('span', { class: 'cnt' }, String((s.cats[name] || []).length)));
      })));
      col0.append(more);
    }
  }
  col0.append(h('div', { class: 'group' }, 'All sections'));
  col0.append(h('div', { class: 'trow' + (s.colPath[0] === 'all' ? ' sel' : ''), onclick: () => { s.colPath = ['all']; drawNavList(); } },
    h('span', { class: 'lbl' }, 'All sections'), h('span', { class: 'cnt' }, String(s.nodes.size)), h('span', { class: 'tw' }, '›')));
  cols.append(col0);
  // following columns
  let items = null;
  if (s.colPath[0] === 'all') items = treeChildren(s.tree);
  else if (s.colPath[0] === 'ticked') items = categoryChildren('__ticked', tickedSections());
  let depth = 1;
  while (items) {
    const d = depth;   // each column's rows must remember their own column, not the loop's final depth
    const col = h('div', { class: 'col' });
    const pickedKey = s.colPath[depth];
    let next = null;
    for (const it of items) {
      const isSel = (it.sid !== undefined && s.tabs[s.active] && s.tabs[s.active].sid === it.sid && !it.children) || pickedKey === it.key;
      col.append(h('div', { class: 'trow' + (isSel ? ' sel' : ''), title: it.sid !== undefined ? pathOf(it.sid) : it.label, onclick: () => {
        s.colPath = s.colPath.slice(0, d).concat(it.children ? [it.key] : []);
        if (it.sid !== undefined) openSection(it.sid); else drawNavList();
      } }, h('span', { class: 'lbl' }, it.label), it.count ? h('span', { class: 'cnt' }, String(it.count)) : null, it.children ? h('span', { class: 'tw' }, '›') : null));
      if (pickedKey === it.key && it.children) next = typeof it.children === 'function' ? it.children() : it.children;
    }
    if (!items.length) col.append(h('div', { class: 'muted', style: { padding: '8px 12px' } }, 'Empty'));
    cols.append(col);
    items = next;
    depth++;
  }
  if (!s.colPath.length) cols.append(h('div', { class: 'col muted', style: { padding: '12px' } }, 'Select one or more categories to see their sections here, or open All sections.'));
  L.append(cols);
  requestAnimationFrame(() => { cols.scrollLeft = cols.scrollWidth; });
}

// ---------- main pane ----------
function buildMain() {
  const s = S;
  s.el.gi = h('div', { class: 'gi' });
  s.el.tabs = h('div', { class: 'tabs', role: 'tablist' });
  s.el.toolbar = h('div', { class: 'toolbar' });
  s.el.content = h('div', { class: 'content' });
  s.el.main.append(s.el.gi, s.el.tabs, s.el.toolbar, s.el.content);
  drawTabs();
}

function drawGeneralInfo() {
  const s = S;
  const f = s.entry.facts || {};
  const toggle = h('button', { class: 'btn small', type: 'button', onclick: () => { s.giOpen = !s.giOpen; prefs.set({ giOpen: s.giOpen }); drawGeneralInfo(); } },
    s.giOpen ? 'Hide general info' : 'Show general info');
  const head = h('div', { class: 'gi-head' },
    h('div', { class: 'row', style: { alignItems: 'baseline' } }, h('span', { class: 'gi-host' }, f.Hostname || s.entry.filename),
      h('span', { class: 'mono muted', style: { fontSize: '12px' } }, [f.Version, f.Type, f.Date && `collected ${f.Date}`].filter(Boolean).join(', '))),
    h('span', { class: 'row' },
      s.policyAvailable ? h('button', { class: 'btn small primary', type: 'button', onclick: () => openSpecial('policy') }, 'Objects & policy') : null,
      (s.entry.cpview || []).length ? h('button', { class: 'btn small primary', type: 'button', onclick: () => openSpecial('cpview') }, 'CPView history') : null, toggle));
  const body = [];
  if (s.giOpen) {
    const cols = h('div', { class: 'gi-cols' });
    for (const [tab, items] of Object.entries(s.gi || {})) {
      cols.append(h('div', { class: 'gi-col' }, h('h3', {}, tab),
        items.map(([k, v]) => h('div', { class: 'lead' }, h('span', {}, k), h('i'), h('span', { class: 'v' }, v)))));
    }
    if (!cols.childElementCount) cols.append(h('div', { class: 'muted' }, 'The profile has no General Information rules that match this cpinfo.'));
    body.push(cols);
  }
  clear(s.el.gi).append(head, ...body);
}

function drawTabs() {
  const s = S;
  clear(s.el.tabs);
  s.tabs.forEach((t, i) => {
    const n = S.nodes.get(t.sid);
    const tab = h('div', { class: 'tab' + (i === s.active ? ' on' : ''), role: 'tab', onclick: () => activate(i), title: pathOf(t.sid) + '  (middle-click to close)' },
      h('span', {}, tabLabel(t.sid, t.kind)),
      h('button', { class: 'x', type: 'button', 'aria-label': 'Close tab', onclick: (e) => { e.stopPropagation(); closeTab(i); } }, '×'));
    tab.addEventListener('mousedown', (e) => { if (e.button === 1) e.preventDefault(); });  // no autoscroll
    tab.addEventListener('auxclick', (e) => { if (e.button === 1) { e.preventDefault(); closeTab(i); } });
    s.el.tabs.append(tab);
  });
  const on = s.el.tabs.querySelector('.tab.on');
  if (on) on.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  if (!s.tabs.length) {
    clear(s.el.toolbar);
    clear(s.el.content).append(h('div', { class: 'empty' }, 'Pick a section from the navigator, or search, to open it here.'));
  }
}

// Short tab label: drop the parent's name prefix and directory paths ("cpstat -f accelerator vpn").
function tabLabel(sid, kind) {
  if (kind === 'policy') return 'Objects & policy';
  if (sid === undefined) return 'CPView history';
  const n = S.nodes.get(sid);
  if (!n) return '#' + sid;
  let name = n.name || '(unnamed)';
  const parent = n.parent !== null && n.parent !== undefined ? S.nodes.get(n.parent) : null;
  if (parent && parent.name && name.startsWith(parent.name) && name.length > parent.name.length + 2) {
    const rest = name.slice(parent.name.length).replace(/^[\s\-:]+/, '');
    if (rest.length >= 8) name = rest;
  }
  name = name.replace(/\/[^\s()]*\//g, '').replace(/^\((.*)\)$/, '$1');
  return name || n.name;
}

function closeTab(i) {
  const s = S;
  s.tabs.splice(i, 1);
  if (s.active >= s.tabs.length) s.active = s.tabs.length - 1;
  drawTabs();
  if (s.active >= 0) activate(s.active);
  drawNavList();
}

function openSpecial(kind) {
  const s = S;
  let i = s.tabs.findIndex((t) => t.kind === kind);
  if (i < 0) { s.tabs.push(kind === 'cpview' ? { kind, cpv: {} } : { kind, pol: {} }); i = s.tabs.length - 1; }
  activate(i);
}

async function openSection(sid, line = null, find = null) {
  const s = S;
  let i = s.tabs.findIndex((t) => t.sid === sid);
  if (i < 0) { s.tabs.push({ sid, viewer: null, line: line || 1, highlight: null, find: find || '' }); i = s.tabs.length - 1; }
  else { if (line) s.tabs[i].line = line; if (find !== null) s.tabs[i].find = find; }
  activate(i);
  drawNavList();
}

async function activate(i) {
  const s = S;
  s.active = i;
  drawTabs();
  drawStatus();
  const t = s.tabs[i];
  if (!t) return;
  if (textView) { textView.destroy(); textView = null; }
  if (s.cpvStop) { s.cpvStop(); s.cpvStop = null; }
  clear(s.el.content);
  if (t.kind === 'policy') {
    clear(s.el.toolbar).append(h('span', { class: 'path' }, 'Objects & policy from objects_5_0.C and rulebases_5_0.fws in this cpinfo.'));
    policyView(s.el.content, s.id, t.pol);
    return;
  }
  if (t.kind === 'cpview') {
    clear(s.el.toolbar).append(h('span', { class: 'path' }, 'CPView history: presets and explorer on the left. Pick a time window at the top; on a chart drag to zoom, Ctrl+wheel to zoom, Shift+wheel to move in time, ⤢ for a close-up.'));
    cpviewView(s.el.content, s.id, s.ctx.profile, t.cpv, () => {}).then((stop) => { s.cpvStop = stop; });
    return;
  }
  let info;
  try { info = await api.section(s.id, t.sid, s.ctx.profile); } catch (e) { s.el.content.append(h('div', { class: 'empty' }, e.message)); return; }
  if (S !== s || s.tabs[s.active] !== t) return;
  if (!t.viewer) t.viewer = info.viewer;
  drawToolbar(t, info);
  if (t.viewer === 'Table Viewer') tableView(s.el.content, s.id, t.sid, s.ctx.profile);
  else if (t.viewer === 'Sqlite Viewer') sqliteView(s.el.content, s.id, t.sid);
  else openText(t, info);
}

function drawToolbar(t, info) {
  const s = S;
  const views = [['Text Viewer', 'Text'], ['Table Viewer', 'Table']];
  if (info.uue) views.push(['Sqlite Viewer', 'SQLite']);
  const findIn = h('input', { class: 'field', value: t.find || '', placeholder: 'Find in section', 'aria-label': 'Find in section', style: { width: '170px', minHeight: '28px' } });
  const pos = h('span', { class: 'muted mono', style: { fontSize: '12px', minWidth: '64px' } });
  s.el.findPos = pos; s.el.findIn = findIn;
  findIn.onkeydown = (e) => { if (e.key === 'Enter') { t.find = findIn.value; findNext(t, e.shiftKey ? -1 : 1); } };
  findIn.oninput = debounce(() => { t.find = findIn.value; runFind(t); }, 300);
  put(clear(s.el.toolbar),
    h('span', { class: 'path', title: pathOf(t.sid) }, `${pathOf(t.sid)}, ${info.line_count} lines`),
    t.viewer === 'Text Viewer' ? [findIn, pos,
      h('button', { class: 'btn small', type: 'button', onclick: () => findNext(t, -1), 'aria-label': 'Previous match' }, '↑'),
      h('button', { class: 'btn small', type: 'button', onclick: () => findNext(t, 1), 'aria-label': 'Next match' }, '↓')] : null,
    views.map(([v, l]) => h('button', { class: 'btn small' + (t.viewer === v ? ' on' : ''), type: 'button', onclick: () => { t.viewer = v; activate(s.active); } }, l)),
    t.viewer === 'Text Viewer' ? h('button', { class: 'btn small', type: 'button', onclick: () => editSection(t, info) }, 'Edit copy') : null,
    h('a', { class: 'btn small', href: api.exportUrl(s.id, t.sid), download: '' }, 'Export'));
}

function openText(t, info) {
  const s = S;
  textView = new TextView(s.el.content, { entryId: s.id, sid: t.sid, total: info.line_count, highlightRange: t.highlight,
    onHighlight: (r) => { t.highlight = r; } });
  textView.scrollToLine(t.highlight ? t.highlight[0] : (t.line || 1), t.line > 1 || !!t.highlight);
  textView.el.addEventListener('scroll', () => { t.line = textView ? textView.topLine() : t.line; });
  textView.el.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'f') { e.preventDefault(); s.el.findIn && s.el.findIn.focus(); }
  });
  if (t.find) runFind(t, true);
}

async function runFind(t, keepLine = false) {
  const s = S;
  const q = (t.find || '').trim();
  s.find = { q, hits: [], pos: -1 };
  if (!q) { textView && textView.setFind(null); s.el.findPos.textContent = ''; return; }
  try {
    const r = await api.search(s.id, { q, mode: s.search.mode, section: t.sid, limit: 5000 });
    if (S !== s) return;
    s.find.hits = [...new Set(r.hits.map((x) => x.line))];
  } catch (e) {
    s.el.findPos.textContent = e.status === 409 ? 'index building...' : e.message;
    if (e.status === 409) { clearTimeout(s.findRetry); s.findRetry = setTimeout(() => { if (S === s && s.tabs[s.active] === t) runFind(t, keepLine); }, 2000); }
    return;
  }
  textView && textView.setFind(queryRegex(q, s.search.mode));
  if (!s.find.hits.length) { s.el.findPos.textContent = '0 of 0'; return; }
  const start = keepLine ? (t.line || 1) : textView.topLine();
  let i = s.find.hits.findIndex((n) => n >= start);
  s.find.pos = i < 0 ? 0 : i;
  showFind();
}

function findNext(t, dir) {
  const s = S;
  if (!s.find.hits.length || s.find.q !== (t.find || '').trim()) { runFind(t); return; }
  s.find.pos = (s.find.pos + dir + s.find.hits.length) % s.find.hits.length;  // wraps around
  showFind();
}

function showFind() {
  const s = S;
  const n = s.find.hits[s.find.pos];
  s.el.findPos.textContent = `${s.find.pos + 1} of ${s.find.hits.length}`;
  if (textView) { textView.current = n; textView.scrollToLine(n); }
}

async function editSection(t, info) {
  const s = S;
  if (info.line_count > 50000) { toast('This section is too large to edit here; use Export instead.'); return; }
  const r = await fetch(api.exportUrl(s.id, t.sid));
  const text = await r.text();
  const area = h('textarea', { class: 'field', rows: '18', style: { width: '100%' } }, text);
  const ok = await dialog('Edit a copy (the cpinfo itself is never changed)', area, [['Cancel', false], ['Export edited copy', true, 'primary']]);
  if (!ok) return;
  const res = await api.exportEdited(s.id, t.sid, area.value);
  const blob = await res.blob();
  const a = h('a', { href: URL.createObjectURL(blob), download: (S.nodes.get(t.sid)?.name || 'section').replace(/[\\/]/g, '_') + '.edited.txt' });
  document.body.append(a); a.click(); a.remove();
}

// ---------- share ----------
async function share() {
  const s = S;
  if (!s) return;
  const state = {
    tabs: s.tabs.map((t) => (t.kind === 'cpview' ? { kind: 'cpview', cpv: t.cpv } : t.kind === 'policy' ? { kind: 'policy', pol: t.pol }
      : { sid: t.sid, viewer: t.viewer, line: t.line, highlight: t.highlight, find: t.find })),
    active: s.active, ticked: s.ticked, search: s.search, profile: s.ctx.profile,
  };
  try {
    const r = await api.createShare(s.id, state);
    const url = location.origin + r.url;
    const input = h('input', { class: 'field mono', value: url, readonly: true, style: { width: '100%' } });
    const copy = h('button', { class: 'btn primary', type: 'button', onclick: async () => {
      try { await navigator.clipboard.writeText(url); copy.textContent = 'Copied'; } catch { input.select(); copy.textContent = 'Press Ctrl+C'; }
    } }, 'Copy');
    await dialog('Share this view', h('div', { style: { display: 'grid', gap: '8px' } },
      h('p', { style: { margin: 0 } }, 'Opens this cpinfo with the same tabs, ticked categories, search, scroll position and highlighted lines.'),
      h('div', { class: 'row', style: { flexWrap: 'nowrap' } }, input, copy)), [['Close', true]]);
  } catch (e) { toast(e.message); }
}

