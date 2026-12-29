import { api } from './api.js';
import { h, put, clear, debounce, toast, toastError, dialog, markedText, highlight, queryRegex, prefs } from './util.js';
import { folderLayout, bundle, colPathAfterTick, nameMatches, contentGroups } from './folders.js';
import { groupTopics } from './topics.js';
import { TextView } from './textview.js';
import { tableView, sqliteView } from './views.js';
import { cpviewView } from './cpview.js';
import { policyView } from './policy.js';
import { perfView } from './perf.js';
import { cloudguardView } from './cloudguard.js';
import { isHtml, renderedFrame } from './htmlview.js';
import { renderTopology } from './topology.js';
import { inScope, inPart, pruneTree, idRanges } from './scope.js';
import { splitPane } from './split.js';
import { spin } from './owl.js';
import { allSections, folderModel } from './navall.js';
import { beside, sideRanges, followFor } from './mirror.js';
import { gid, split, offsetTree, machineLabels, prefixKeys, matchSection, shortDate } from './casefiles.js';

let S = null;           // viewer state for the open entry

// One side of the viewer: its tabs and the open one. Two of them make the mirror view; the second is empty otherwise.
const newPane = (i) => ({ i, tabs: [], active: -1, find: { q: '', hits: [], pos: -1 }, el: null, text: null, stop: null, seq: 0 });
const pane = () => S.panes[S.cur];                             // the side last clicked
const tabOf = (P) => P.tabs[P.active];
const shownPanes = () => (S.mirror ? S.panes : [S.panes[0]]);
function closeView(P) {
  if (P.text) { P.text.destroy(); P.text = null; }
  if (P.stop) { P.stop(); P.stop = null; }
}
let carry = null;       // the view to keep when switching to another machine of the case: { to, state, nodes, machines }

// Tabs that are a page of one machine, not a section: kind -> the key its state is kept under
const SPECIAL = { cpview: 'cpv', policy: 'pol', perf: 'perf', cloudguard: 'cg', topology: 'topo' };

export function destroy() {
  if (S) S.panes.forEach(closeView);
  closeMenu();
  window.removeEventListener('keydown', onKey);
  window.removeEventListener('cpv-theme', onTheme);
  S = null;
}

// Keyboard shortcuts (identical in every theme; the Console theme shows them in its key bar).
function onKey(e) {
  if (!S) return;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
  if (e.key === '/' && !typing) { e.preventDefault(); S.el.nav.querySelector('input.field')?.focus(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f' && findBox()) { e.preventDefault(); findBox().focus(); findBox().select(); }
  else if (e.key === 'Escape' && !typing && S.mark) setMark('');
  else if (e.altKey && (e.key === 'ArrowRight' || e.key === 'ArrowLeft') && S.el && pane().tabs.length) {
    e.preventDefault();
    const P = pane();
    activate((P.active + (e.key === 'ArrowRight' ? 1 : -1) + P.tabs.length) % P.tabs.length, P);
  }
}

function onTheme() { if (S) { drawNavList(); drawStatus(); } }

function drawStatus() {
  const s = S;
  if (!s || !s.entry) return;
  const f = s.entry.facts || {};
  const t = tabOf(pane());
  s.ctx.setStatus([f.Hostname, [f.Version, f.Type].filter(Boolean).join(' '), `${s.nodes.size} sections`,
    s.ticked.length ? `ticked: ${s.ticked.join(', ')}` : null,
    t ? `open: ${t.kind ? tabLabel(t.sid, t.kind) : labelOf(t.sid)}` : null,
    s.domain === '' ? 'showing: MDS level' : s.domain ? `showing: domain ${s.domain}` : null,
    partName(s) ? `showing: ${partName(s)}` : null,
    logSources(s).length ? `${logSources(s).length} log source${logSources(s).length === 1 ? '' : 's'} added` : null,
    s.entry.search_status === 'building' ? 'search index building' : null].filter(Boolean).join('   |   '));
}

// Attached log sources (SmartEventCollectLogs, api status -s, DA logs...), without VS captures; n 0 is a collection's own upload
const logSources = (s) => (s.entry.attachments || []).filter((a) => a.kind !== 'vs');

// ---------- the machines on show: one entry, or every entry of its case (casefiles.js) ----------
const mach = () => S.machines[S.focus];                       // the one General info and the page buttons are about
const loc = (sid) => { const [m, id] = split(sid); return [S.machines[m].id, id]; };        // -> entry id, its own section id
const tabMachine = (t) => (t.kind ? t.m || 0 : split(t.sid)[0]);
const chip = (m) => (S.all ? h('span', { class: 'mch', title: S.machines[m].label }, S.machines[m].label) : null);
const chipOf = (sid) => chip(split(sid)[0]);

// What the page buttons depend on, asked once per machine, when it is first looked at
function loadMachine(m) {
  const s = S;
  if (m.asked || m.gone || m.entry.kind === 'cpview') return;
  m.asked = true;
  const got = (set) => (r) => { if (S !== s) return; set(r); if (mach() === m) drawGeneralInfo(); };
  api.policy(m.id).then(got((p) => { m.policyAvailable = p.available; })).catch(() => {});
  api.perfSummary(m.id).then(got((p) => { m.perfAvailable = !!(p.rows.length || p.checks.length || (p.snapshots || []).length); })).catch(() => {});
  api.cloudguardAvailable(m.id).then(got((c) => { m.cgAvailable = c.available; })).catch(() => {});
  api.topology(m.id).then((t) => {
    if (S !== s) return;
    m.topology = t;
    if (!s.all) {
      s.domains = t.domains || [];
      if (s.domain && !s.domains.some((d) => d.name === s.domain && d.collected)) s.domain = null;
      applyScope(); drawDomainPicker(); drawNavList();
    }
    if (mach() === m) drawGeneralInfo();
  }).catch(() => {});
}

function focusMachine(i) {
  const s = S;
  s.focus = i;
  s.entry = mach().entry;
  loadMachine(mach());
  drawGeneralInfo();
  drawStatus();
}

// Go to another entry of the case, or to all of them, keeping the search, the ticked categories and the open files
function switchCase(id, all, compare = null) {
  const s = S;
  carry = { to: id, beside: compare, state: viewState(s), nodes: s.nodes, machines: s.machines };
  location.hash = `#/entry/${id}${all ? '/all' : ''}`;
}

function applyCarry(c) {
  const s = S;
  s.search = { ...s.search, ...c.state.search };
  s.ticked = c.state.ticked || [];
  let lost = 0;
  const bring = (P, tabs, active) => {
    const seen = new Set();
    tabs.forEach((t, i) => {
      const from = c.machines[t.kind ? t.m || 0 : split(t.sid)[0]];
      const here = s.machines.findIndex((m) => m.id === from.id);          // the same machine is still on show
      let n = null;
      if (t.kind) n = here >= 0 ? { ...t, m: here } : { kind: t.kind, m: 0, [SPECIAL[t.kind]]: t.kind === 'topology' ? { hidden: [] } : {} };
      else if (here >= 0) n = { ...t, sid: gid(here, split(t.sid)[1]) };
      else { const sid = matchSection(c.nodes, t.sid, s.nodes); if (sid !== null) n = { sid, viewer: t.viewer, line: 1, highlight: null, find: t.find }; }
      const key = n && (n.kind ? `${n.kind}:${n.m}` : n.sid);
      if (!n || (!n.kind && !s.nodes.has(n.sid))) { lost += 1; return; }
      if (seen.has(key)) return;
      seen.add(key);
      if (i <= active) P.active = P.tabs.length;
      P.tabs.push(n);
    });
    if (P.tabs.length && P.active < 0) P.active = 0;
  };
  bring(s.panes[0], c.state.tabs, c.state.active);
  const mir = c.state.mirror;
  if (mir && s.all) {                         // two machines side by side stay so only while both are on show
    bring(s.panes[1], mir.tabs, mir.active);
    if (s.panes[1].tabs.length && s.panes[0].tabs.length) s.mirror = { ...mir.set };
  }
  if (c.beside) {                             // "Compare with <machine>" from the single-machine view
    const at = tabOf(s.panes[0]);
    const other = s.machines.findIndex((m) => m.id === c.beside);
    const sid = at && other >= 0 ? matchSection(s.nodes, at.sid, s.nodes, other) : null;
    if (sid === null) toast(`${other >= 0 ? s.machines[other].label : 'That machine'} does not have this file.`);
    else { s.panes[1].tabs = [{ sid, viewer: null, line: 1, highlight: null, find: at.find }]; s.panes[1].active = 0; s.mirror = mirrorSet(labelOf(sid), at.find); }
  }
  if (lost) toast(`${lost} open ${lost === 1 ? 'file is' : 'files are'} not in ${s.machines[0].label}.`);
}

// The entries of this case: pick one, or all of them together. Nothing without a case number or with one entry.
function casePicker() {
  const s = S;
  const c = s.caseInfo;
  if (!c || c.entries.length < 2) return null;
  const labels = machineLabels(c.entries.map((e) => ({ ...e, date: shortDate(e.date) })));
  const ready = c.entries.filter((e) => e.status === 'ready').length;
  const sel = h('select', { class: 'field', 'aria-label': 'Entries with this case number' },
    c.entries.map((e, i) => h('option', { value: e.id, disabled: e.status !== 'ready' },
      `${labels[i]}${e.type ? ', ' + e.type : ''}${e.status === 'ready' ? '' : ` (${e.status})`}`)),
    h('option', { value: '*' }, `${s.all ? 'All' : 'Load all'} case files (${ready})`));
  sel.value = s.all ? '*' : s.id;
  sel.onchange = () => (sel.value === '*' ? switchCase(s.id, true) : switchCase(sel.value, false));
  const about = s.all && s.machines.length > 1 ? h('select', { class: 'field', 'aria-label': 'Machine the details and pages are about' },
    s.machines.map((m, i) => (m.gone ? null : h('option', { value: String(i) }, m.label)))) : null;
  if (about) { about.value = String(s.focus); about.onchange = () => focusMachine(Number(about.value)); }
  return h('div', { class: 'row case-pick' }, h('label', { class: 'row' }, h('span', { class: 'muted' }, `Case ${c.case_number.trim()}`), sel),
    about ? h('label', { class: 'row', title: 'General info and the page buttons (CPView, Topology...) are about this machine' }, h('span', { class: 'muted' }, 'Details of'), about) : null);
}

// ---------- MDS domains: everything (null), the MDS level (''), or one domain server's own files ----------
const nameOf = (sid) => { const n = S.nodes.get(sid); return n ? (n.path || n.name || '') : ''; };

// ---------- VSX: everything (null), the box's own capture (0), or one virtual system's capture (n) ----------
const vsParts = (s) => (s.entry.attachments || []).filter((a) => a.kind === 'vs');
// [{vsid, name, part}] for every device `vsx stat -l` lists, part (the attachment) when its capture is here
function vsxDevices(s) {
  const f = s.entry.facts || {};
  if (f['VSX context'] !== '0') return [];
  const parts = new Map(vsParts(s).map((a) => [a.vsid, a]));
  return (f['VSX devices'] || '').split(',').filter(Boolean).map((x) => {
    const i = x.indexOf(':');
    const vsid = Number(x.slice(0, i));
    return { vsid, name: x.slice(i + 1), part: parts.get(vsid) || null };
  });
}
const TYPE_NAME = { virtual_system: 'Virtual System', vs_bridge: 'VS in bridge mode', virtual_router: 'Virtual Router', virtual_switch: 'Virtual Switch' };
function partName(s) {
  if (s.part === null || s.part === undefined) return '';
  if (s.part === 0) return 'box (VS0)';
  const d = vsxDevices(s).find((x) => x.vsid === s.part);
  return `VS ${s.part}${d ? ' ' + d.name : ''}`;
}

function applyScope() {
  const s = S;
  const dom = s.domain === null ? null : (sid) => inScope(nameOf(sid), s.domain);
  const part = s.part === null || s.part === undefined ? null : (sid) => inPart(nameOf(sid), s.part);
  s.keep = dom && part ? (sid) => dom(sid) && part(sid) : dom || part;
  s.viewTree = pruneTree(s.tree, s.keep);
  s.cats = Object.fromEntries(Object.entries(s.catsAll || {}).map(([k, ids]) => [k, s.keep ? ids.filter(s.keep) : ids]));
}

function setDomain(d) {
  const s = S;
  s.domain = d;
  applyScope();
  drawDomainPicker();
  drawNavList();
  if (s.search.q) runSearch();
  for (const P of shownPanes()) if ((tabOf(P) || {}).kind === 'topology') activate(P.active, P);
}

function setPart(p) {
  const s = S;
  s.part = p;
  applyScope();
  drawDomainPicker();
  drawNavList();
  drawGeneralInfo();
  if (s.search.q) runSearch();
  for (const P of shownPanes()) if ((tabOf(P) || {}).kind === 'topology') activate(P.active, P);
}

async function detachPart(vsid) {
  const s = S;
  const ok = await dialog(`Detach VS ${vsid}?`, h('p', {}, 'Its cpinfo becomes its own entry in the Library again, and does not '
    + 'join back on its own. This cpinfo re-indexes without it.'), [['Cancel', false], ['Detach', true, 'primary']]);
  if (!ok) return;
  try {
    await api.detachVs(s.id, vsid);
    toast(`VS ${vsid} is its own entry again.`);
    location.hash = '#/library';
  } catch (e) { toastError(e.message, e.debug); }
}

function drawVsxPicker() {
  const s = S;
  const devs = vsxDevices(s);
  const sel = h('select', { class: 'field', 'aria-label': 'Show the VSX box or one virtual system' },
    h('option', { value: '*' }, 'Everything (box and all VS captures)'),
    h('option', { value: '0' }, 'Box (VS0)'),
    devs.map((d) => h('option', { value: String(d.vsid), disabled: !d.part },
      `VS ${d.vsid} ${d.name}${d.part && TYPE_NAME[d.part.type] ? ' (' + TYPE_NAME[d.part.type] + ')' : ''}${d.part ? '' : ' (not collected)'}`)));
  sel.value = s.part === null || s.part === undefined ? '*' : String(s.part);
  sel.onchange = () => setPart(sel.value === '*' ? null : Number(sel.value));
  const cur = devs.find((d) => d.vsid === s.part && d.part);
  clear(s.el.domainBox).classList.remove('hidden');
  s.el.domainBox.append(h('label', { class: 'row domain-pick', title: 'This VSX cpinfo holds its virtual systems\' cpinfos: show the box (VS0) or one virtual system (sections, search and topology follow)' },
    h('span', { class: 'muted' }, 'Show'), sel,
    cur ? h('button', { class: 'btn small', type: 'button', title: 'Take this VS capture out into its own Library entry', onclick: () => detachPart(cur.vsid) }, 'Detach') : null));
}

function drawDomainPicker() {
  const s = S;
  if (!s.el || !s.el.domainBox) return;
  if (s.all) { clear(s.el.domainBox).classList.add('hidden'); return; }     // domains and VSs are picked one machine at a time
  if (vsxDevices(s).length) { drawVsxPicker(); return; }
  const doms = s.domains || [];
  if (!doms.length) { clear(s.el.domainBox).classList.add('hidden'); return; }
  const sel = h('select', { class: 'field', 'aria-label': 'Show the MDS or one domain' },
    h('option', { value: '*' }, 'Everything (MDS and all domains)'),
    h('option', { value: '' }, 'MDS level'),
    doms.map((d) => h('option', { value: d.name, disabled: !d.collected }, d.collected ? `Domain ${d.name}` : `Domain ${d.name} (not collected)`)));
  sel.value = s.domain === null ? '*' : s.domain;
  sel.onchange = () => setDomain(sel.value === '*' ? null : sel.value);
  clear(s.el.domainBox).classList.remove('hidden');
  s.el.domainBox.append(h('label', { class: 'row domain-pick', title: 'This MDS cpinfo holds its domains\' files: show the MDS level or one domain (sections, search and topology follow)' },
    h('span', { class: 'muted' }, 'Show'), sel));
}

export async function render(root, ctx, entryId, restore, opts = {}) {
  destroy();
  prefs.set({ lastEntry: entryId });
  S = {
    ctx, root, id: entryId, entry: null, machines: [], focus: 0, all: !!(opts.all || (restore && restore.case)), caseInfo: null,
    tree: [], viewTree: [], nodes: new Map(), cats: {}, catsAll: {}, domain: null, part: null, domains: [], keep: null, builtin: [], custom: [],
    ticked: [], expanded: new Set(), moreOpen: false, panes: [newPane(0), newPane(1)], cur: 0, mirror: null, mark: '',
    search: { q: '', mode: 'word', scoped: true }, hits: null,
    giOpen: prefs.get().giOpen !== false,
  };
  const s = S;
  const kept = carry && carry.to === entryId && !restore ? carry : null;
  carry = null;
  root.append(h('div', { class: 'empty' }, s.all ? 'Opening all case files...' : 'Opening...'));
  try {
    s.entry = await api.entry(entryId);
    if (s.entry.status !== 'ready') { clear(root).append(h('div', { class: 'empty' }, `This cpinfo is ${s.entry.status}.`)); return; }
    s.caseInfo = await api.caseOf(entryId).catch(() => null);
    const others = !s.all ? [] : restore && restore.case ? restore.case.slice(1)       // a shared view: the same machines in the same order
      : (s.caseInfo ? s.caseInfo.entries : []).filter((e) => e.id !== entryId && e.status === 'ready').map((e) => e.id);
    if (!others.length) s.all = false;
    const entries = [s.entry, ...await Promise.all(others.map((id) => api.entry(id).catch(() => null)))];
    s.machines = await Promise.all(entries.map(async (e, i) => {
      if (!e || e.status !== 'ready') return { id: others[i - 1], gone: true, entry: e, tree: [] };
      return { id: e.id, entry: e, tree: e.kind === 'cpview' ? [] : offsetTree(await api.tree(e.id), i) };
    }));
    if (S !== s) return;
    const labels = machineLabels(s.machines.map((m) => ({ hostname: m.entry ? (m.entry.facts || {}).Hostname : '',
      name: m.entry ? m.entry.nickname || m.entry.filename : 'deleted', date: m.entry ? shortDate((m.entry.facts || {}).Date) : '' })));
    s.machines.forEach((m, i) => { m.label = labels[i]; });
    if (s.entry.kind === 'cpview' && !s.all) { renderCpviewOnly(root, ctx, restore); return; }
    s.tree = s.all ? s.machines.map((m) => ({ id: null, kind: 'machine', name: m.label, children: m.tree })) : s.machines[0].tree;
  } catch (e) { clear(root).append(h('div', { class: 'empty' }, e.message)); return; }
  if (S !== s) return;
  indexTree(s.tree, null);
  if (restore) applyRestore(restore); else if (kept) applyCarry(kept);
  // a saved or shared view may name a VS that was detached since (or a non-VSX entry): show everything instead
  if (s.part !== null && s.part !== undefined && s.part !== 0 && !vsParts(s).some((a) => a.vsid === s.part)) s.part = null;
  if (s.part === 0 && !vsxDevices(s).length) s.part = null;
  if (s.all) { s.domain = null; s.part = null; }
  applyScope();
  ctx.setEntryLabel(s.all ? `Case ${s.entry.case_number}, ${s.machines.filter((m) => !m.gone).length} machines`
    : `${s.entry.nickname || s.entry.filename}${s.entry.case_number ? ' / ' + s.entry.case_number : ''}`);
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
  loadMachine(mach());
  await loadProfile();
  for (const P of shownPanes()) if (P.tabs.length) activate(Math.max(0, P.active), P);
}

function renderCpviewOnly(root, ctx, restore) {
  const s = S;
  ctx.setEntryLabel(`${s.entry.nickname || s.entry.filename} (CPView history)`);
  const cpv = (restore && restore.tabs && (restore.tabs.find((x) => x.kind === 'cpview') || {}).cpv) || {};
  s.panes[0].tabs = [{ kind: 'cpview', cpv }]; s.panes[0].active = 0;
  ctx.shareButton.classList.remove('hidden');
  ctx.shareButton.onclick = share;
  const box = h('div', { class: 'content', style: { height: '100%' } });
  const pick = casePicker();
  clear(root).append(pick ? h('div', { class: 'cpv-only' }, h('div', { class: 'cpv-only-head' }, pick), box) : box);
  cpviewView(box, s.id, ctx.profile, cpv, () => {}).then((stop) => { if (S === s) s.panes[0].stop = stop; else stop(); });
}

function applyRestore(st) {
  const s = S;
  if (st.ticked) s.ticked = st.ticked;
  if (st.search) s.search = { ...s.search, ...st.search };
  const read = (P, tabs, active) => {
    P.tabs = (tabs || []).filter((t) => (t.kind ? SPECIAL[t.kind] && !(s.machines[t.m || 0] || { gone: true }).gone : s.nodes.has(t.sid))).map((t) => (t.kind
      ? { kind: t.kind, m: t.m || 0, [SPECIAL[t.kind]]: { ...(t.kind === 'topology' ? { hidden: [] } : {}), ...(t[SPECIAL[t.kind]] || {}) } }
      : { sid: t.sid, viewer: t.viewer || null, line: t.line || 1, highlight: t.highlight || null, find: t.find || '' }));
    P.active = Math.min(active ?? 0, P.tabs.length - 1);
  };
  read(s.panes[0], st.tabs, st.active);
  if (st.mirror) {
    read(s.panes[1], st.mirror.tabs, st.mirror.active);
    if (s.panes[0].tabs.length && s.panes[1].tabs.length) s.mirror = { ...st.mirror.set };
  }
  s.mark = st.mark || '';
  if ('domain' in st) s.domain = st.domain;
  if ('part' in st) s.part = st.part;
  if (st.profile) { s.ctx.profile = st.profile; const sel = document.getElementById('pref-profile'); if ([...sel.options].some((o) => o.value === st.profile)) sel.value = st.profile; }
}

function indexTree(nodes, parent) {
  for (const n of nodes) {
    if (n.id !== null && n.id !== undefined) S.nodes.set(n.id, { ...n, parent });
    indexTree(n.children || [], n.id !== null ? n.id : parent);
  }
}

function pathOf(sid) {
  const parts = S.all ? [S.machines[split(sid)[0]].label] : [];
  let n = S.nodes.get(sid);
  const at = parts.length;
  while (n) { parts.splice(at, 0, n.path || n.name); n = n.parent !== null && n.parent !== undefined ? S.nodes.get(n.parent) : null; }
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
    for (const [id, n] of s.nodes) if (n.kind === 'file' && n.path) { const k = split(id)[0] + n.path; if (!byPath.has(k)) byPath.set(k, []); byPath.get(k).push(id); }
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
    const each = (get, none) => Promise.all(s.machines.map((m) => (m.gone || m.entry.kind === 'cpview' ? none : get(m.id, s.ctx.profile))));
    const [prof, base, cats, gis] = await Promise.all([api.profile(s.ctx.profile), api.profile('default'), each(api.categories, {}), each(api.generalInfo, {})]);
    if (S !== s) return;
    const builtinNames = new Set(base.effective.categories.map((c) => c.name));
    const names = prof.effective.categories.map((c) => c.name);
    s.builtin = names.filter((n) => builtinNames.has(n));
    s.custom = names.filter((n) => !builtinNames.has(n));
    s.catsAll = {};
    cats.forEach((c, m) => { for (const [k, ids] of Object.entries(c)) s.catsAll[k] = (s.catsAll[k] || []).concat(ids.map((id) => gid(m, id))); });
    applyScope();
    s.ticked = s.ticked.filter((t) => names.includes(t));
    s.machines.forEach((m, i) => { m.gi = gis[i]; });
    s.profReadonly = prof.readonly;
    if (s.giEdit) mach().giAll = await api.generalInfo(mach().id, s.ctx.profile, true);
  } catch (e) { toastError(e.message, e.debug); }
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
  const rx = h('button', { class: 'btn', type: 'button', title: 'Regular expression, per line, case-sensitive unless it starts with (?i). Press Enter to search.' }, 'Regex');
  const scoped = h('input', { type: 'checkbox' });
  scoped.checked = s.search.scoped;
  const info = h('span', { class: 'muted', style: { fontSize: '12px' } });
  const showMode = () => {
    for (const [b, m] of [[word, 'word'], [cont, 'contains'], [rx, 'regex']]) b.classList.toggle('on', s.search.mode === m);
    q.classList.toggle('mono', s.search.mode === 'regex');
    syncScope();
  };
  const setMode = (m) => { s.search.mode = m; s.search.q = q.value; showMode(); runSearch(); };
  word.onclick = () => setMode('word');
  cont.onclick = () => setMode('contains');
  rx.onclick = () => setMode('regex');
  // Regex searches on Enter only: a half-typed pattern is often invalid, and without a full index every regex
  // search reads the whole cpinfo
  q.oninput = debounce(() => { if (s.search.mode !== 'regex') { s.search.q = q.value; runSearch(); } }, 350);
  q.onkeydown = (e) => { if (e.key === 'Enter') { s.search.q = q.value; runSearch(); } if (e.key === 'Escape') { q.value = ''; s.search.q = ''; runSearch(); } };
  scoped.onchange = () => { s.search.scoped = scoped.checked; syncScope(); runSearch(); };
  s.el.searchInfo = info;
  s.el.searchBox = q; s.el.scoped = scoped; s.el.scopedLbl = h('span');
  s.el.list = h('div', { class: 'nav-scroll' });
  s.el.domainBox = h('div', { class: 'nav-domain hidden' });
  s.el.nav.append(s.el.domainBox, h('div', { class: 'nav-search' }, h('div', { class: 'row', style: { gap: '6px', flexWrap: 'nowrap' } }, q, word, cont, rx),
    h('div', { class: 'row between', style: { fontSize: '12px' } }, info, h('label', { class: 'check' }, scoped, s.el.scopedLbl))), s.el.list);
  showMode();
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
  const where = n && s.search.scoped ? `${n} ticked categor${n === 1 ? 'y' : 'ies'}` : 'all sections';
  s.el.searchBox.placeholder = s.search.mode === 'regex' ? `Regex in ${where}, Enter to search` : `Search ${where}`;
}

function tickedSections() {
  const ids = new Set();
  for (const t of S.ticked) for (const id of S.cats[t] || []) ids.add(id);
  return [...ids];
}

async function runSearch() {
  const s = S;
  if (!s.search.q.trim()) { s.searchSeq = (s.searchSeq || 0) + 1; s.hits = null; s.el.searchInfo.textContent = ''; drawNavList(); return; }
  // ticked categories and the Show choice (a domain or a VS) both limit the request, so hits outside them never
  // use up its limit
  const ticked = s.search.scoped && s.ticked.length;
  const scope = ticked ? tickedSections().filter((id) => !s.keep || s.keep(id)) : s.keep ? [...s.nodes.keys()].filter(s.keep) : null;
  const asks = [];
  s.machines.forEach((m, i) => {
    if (m.gone || m.entry.kind === 'cpview') return;
    const params = { q: s.search.q, mode: s.search.mode, limit: 2000 };
    if (scope) params.sections = idRanges(scope.filter((id) => split(id)[0] === i).map((id) => split(id)[1]));
    if (params.sections !== '') asks.push([i, m.id, params]);
  });
  if (!asks.length) { s.hits = []; s.el.searchInfo.textContent = 'Nothing to search here.'; drawNavList(); return; }
  s.el.searchInfo.textContent = 'Searching...';
  const seq = s.searchSeq = (s.searchSeq || 0) + 1;   // a slower, older search must not overwrite a newer one
  try {
    const t0 = performance.now();
    const failed = [];
    const got = await Promise.all(asks.map(([i, id, params]) => api.search(id, params).catch((e) => { failed.push([i, e]); return { hits: [] }; })
      .then((r) => ({ truncated: r.truncated, hits: r.hits.map((x) => ({ ...x, section_id: gid(i, x.section_id) })) }))));
    if (S !== s || seq !== s.searchSeq) return;
    if (failed.length === asks.length) throw failed[0][1];
    const r = { hits: got.flatMap((x) => x.hits), truncated: got.some((x) => x.truncated) };
    s.hits = r.hits;
    const secs = new Set(r.hits.map((x) => x.section_id)).size;
    const scopeName = s.domain === '' ? 'MDS level' : s.domain ? `domain ${s.domain}` : partName(s);
    const where = s.search.scoped && s.ticked.length ? ` (ticked categories only${scopeName ? ', ' + scopeName : ''})` : scopeName ? ` (${scopeName})` : '';
    s.el.searchInfo.textContent = `${r.hits.length}${r.truncated ? '+' : ''} hits in ${secs} files${where}, ${Math.round(performance.now() - t0)} ms`
      + failed.map(([i, e]) => `. Not searched: ${s.machines[i].label} (${e.message})`).join('');
  } catch (e) {
    if (S !== s || seq !== s.searchSeq) return;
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

// A ticked category's sections: topic folders for the plain sections, then its files in folders that open onto
// files (the model the Columns theme shows too). A category with few files shows its folders open.
function members(L, cat) {
  drawModel(L, categoryChildren(cat), 1);
}

function drawNavList() {
  const s = S;
  drawStatus();
  syncScope();
  const L = clear(s.el.list);
  if (s.hits) {
    L.append(h('div', { class: 'group' }, 'Search results', h('button', { class: 'btn link', type: 'button', onclick: () => { s.search.q = ''; s.el.nav.querySelector('input.field').value = ''; runSearch(); } }, 'clear')));
    // two groups: files whose name matches the search, and files whose content has it
    const scope = s.search.scoped && s.ticked.length ? new Set(tickedSections()) : s.keep ? new Set([...s.nodes.keys()].filter(s.keep)) : null;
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
    // at most 400 rows, shared evenly between the machines so one of them cannot push the others out
    const cap = Math.ceil(400 / s.machines.length);
    const shown = (list, sidOf) => { const n = {}; return list.filter((x) => { const m = split(sidOf(x))[0]; n[m] = (n[m] || 0) + 1; return n[m] <= cap; }); };
    const more = (n, all) => { if (all > n) box.append(h('div', { class: 'muted', style: { padding: '4px 12px', fontSize: '12px' } }, `${all - n} more; refine the search.`)); };
    if (named.length && head('names', 'File name matches', `${named.length} files`)) {
      const rows = shown(named, (x) => x);
      for (const sid of rows) {
        box.append(h('div', { class: 'hit', onclick: () => openSection(sid) },
          h('div', { class: 'sec' }, h('span', { class: 'lbl' }, chipOf(sid), markedName(labelOf(sid), s.search.q), copyNote(sid)))));
      }
      more(rows.length, named.length);
    }
    if (content.length && head('content', 'Files containing it', `${s.hits.length} hits in ${content.length}`)) {
      const rows = shown(content, (x) => x[0]);
      for (const [sid, list] of rows) {
        box.append(h('div', { class: 'hit', onclick: () => openSection(sid, list[0].line, s.search.q) },
          h('div', { class: 'sec' }, h('span', { class: 'lbl' }, chipOf(sid), labelOf(sid), copyNote(sid)), h('span', { class: 'muted' }, String(list.length))),
          h('div', { class: 'snip' }, `${list[0].line}: `, markedText(list[0].snippet))));
      }
      more(rows.length, content.length);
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
  // all sections: by topic or in the cpinfo's order (the same model as the Columns theme)
  L.append(h('div', { class: 'group' }, 'All sections', allOrderSwitch(),
    h('span', { class: 'muted', style: { fontWeight: 400 } }, `${s.keep ? [...s.nodes.keys()].filter(s.keep).length : S.nodes.size}`)));
  drawModel(L, sectionModel(), 0);
}

// All sections: this entry's tree, or one folder per machine of the case
function sectionModel() {
  const s = S;
  const order = allOrder();
  if (!s.all) return allSections(s.viewTree, order);
  if (!s.model || s.model.order !== order) {
    s.model = { order, nodes: s.machines.map((m, i) => ({ label: m.label, title: m.gone ? 'Deleted or not ready' : m.entry.filename, key: `m${i}`,
      children: prefixKeys(allSections(m.tree, order), `m${i}:`), count: [...s.nodes.keys()].filter((id) => split(id)[0] === i).length })) };
  }
  return s.model.nodes;
}

const allOrder = () => (prefs.get().allOrder === 'cpinfo' ? 'cpinfo' : 'topics');

// Topics / cpinfo order, remembered per browser
function allOrderSwitch() {
  const pick = (mode, label, tip) => h('button', { class: 'btn link all-order' + (allOrder() === mode ? ' cur' : ''), type: 'button', title: tip,
    'aria-pressed': String(allOrder() === mode), onclick: (e) => { e.stopPropagation(); prefs.set({ allOrder: mode }); drawNavList(); } }, label);
  return h('span', { class: 'all-orders' }, pick('topics', 'Topics', 'Group the sections by topic, the way the categories do'), ' · ',
    pick('cpinfo', 'cpinfo order', 'The sections in the order the cpinfo has them'));
}

// A navigator model (navall.js) as rows: folders open and close, a section opens in a tab (and shows its subsections)
function drawModel(L, nodes, depth) {
  const s = S;
  for (const n of nodes) {
    const kids = n.children;
    // a defaultOpen node (a small category's folders) remembers being closed instead of being opened
    const k = n.defaultOpen ? 'x' + n.key : n.key;
    const open = n.defaultOpen ? !s.expanded.has(k) : s.expanded.has(k);
    const isSel = n.sid !== undefined && (tabOf(pane()) || {}).sid === n.sid;
    const toggle = () => { s.expanded.has(k) ? s.expanded.delete(k) : s.expanded.add(k); };
    const row = h('div', { class: 'trow' + (isSel ? ' sel' : '') + (n.sid === undefined ? ' tfolder' : ''), style: { paddingLeft: (12 + depth * 12) + 'px' },
      title: n.title || n.label },
    h('span', { class: 'tw' }, kids ? (open ? '▾' : '▸') : ''),
    h('span', { class: 'lbl' }, n.label),
    n.sid === undefined && n.count ? h('span', { class: 'cnt' }, String(n.count)) : null);
    row.onclick = () => {
      if (kids && (n.sid === undefined || !open)) toggle();
      if (n.sid !== undefined) openSection(n.sid); else drawNavList();
    };
    row.querySelector('.tw').onclick = (e) => { e.stopPropagation(); toggle(); drawNavList(); };
    L.append(row);
    if (open && kids) drawModel(L, kids, depth + 1);
  }
}


// ---------- one navigator model for every theme ----------
// node: { label, count?, sid?, children?, key }
function categoryChildren(cat, ids = S.cats[cat] || []) {
  if (!S.all) return categoryFolders(cat, ids);
  return S.machines.map((m, i) => ({ label: m.label, key: `c:${cat}:m${i}`, ids: ids.filter((id) => split(id)[0] === i) })).filter((n) => n.ids.length)
    .map(({ ids: own, ...n }) => ({ ...n, count: own.length, children: prefixKeys(categoryFolders(cat, own), `m${n.key}:`), defaultOpen: true }));
}

function categoryFolders(cat, ids) {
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
  const files = ids.length - b.plain.length;
  out.push(...b.folders.map((f) => ({ ...folderModel(f, `b:${cat}`), defaultOpen: files <= 15 })));
  const count = (n) => (n.children ? n.children.reduce((a, c) => a + count(c), 0) : 1);
  for (const n of out) if (n.children) n.count = count(n);
  return out;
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
  col0.append(h('div', { class: 'group' }, 'All sections', allOrderSwitch()));
  col0.append(h('div', { class: 'trow' + (s.colPath[0] === 'all' ? ' sel' : ''), onclick: () => { s.colPath = ['all']; drawNavList(); } },
    h('span', { class: 'lbl' }, 'All sections'), h('span', { class: 'cnt' }, String(s.nodes.size)), h('span', { class: 'tw' }, '›')));
  cols.append(col0);
  // following columns
  let items = null;
  if (s.colPath[0] === 'all') items = sectionModel();
  else if (s.colPath[0] === 'ticked') items = categoryChildren('__ticked', tickedSections());
  let depth = 1;
  while (items) {
    const d = depth;   // each column's rows must remember their own column, not the loop's final depth
    const col = h('div', { class: 'col' });
    const pickedKey = s.colPath[depth];
    let next = null;
    for (const it of items) {
      const isSel = (it.sid !== undefined && (tabOf(pane()) || {}).sid === it.sid && !it.children) || pickedKey === it.key;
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
  for (const P of s.panes) {
    P.el = { tabs: h('div', { class: 'tabs', role: 'tablist' }), toolbar: h('div', { class: 'toolbar' }), content: h('div', { class: 'content' }) };
    for (const el of Object.values(P.el)) {
      el.addEventListener('pointerdown', () => setSide(P), true);
      el.addEventListener('focusin', () => setSide(P));
    }
    for (const ev of ['pointerdown', 'wheel', 'keydown', 'touchstart']) P.el.content.addEventListener(ev, () => { s.driver = P.i; }, { capture: true, passive: true });
  }
  layoutPanes();
}

// One side fills the main pane, or two share it under the mirror bar
function layoutPanes() {
  const s = S;
  s.el.main.replaceChildren(s.el.gi);
  s.panes.forEach((P) => { closeView(P); });
  const [A, B] = s.panes;
  if (!s.mirror === !!s.giFolded) {             // General info makes room for the split, and comes back after it
    if (s.mirror) { s.giFolded = { was: s.giOpen }; s.giOpen = false; }
    else { s.giOpen = s.giOpen || s.giFolded.was; s.giFolded = null; }
    drawGeneralInfo();
  }
  if (!s.mirror) {
    s.cur = 0;
    s.el.bar = null;
    s.el.main.append(A.el.tabs, A.el.toolbar, A.el.content);
  } else {
    const side = (P) => h('div', { class: 'pane' + (P.i === s.cur ? ' cur' : '') }, P.el.tabs, P.el.toolbar, P.el.content);
    const left = side(A), handle = h('div', { class: 'splitter', 'aria-label': 'Resize the two sides' });
    const box = h('div', { class: 'panes' }, left, handle, side(B));
    s.el.bar = h('div', { class: 'mirror-bar' });
    s.el.main.append(s.el.bar, box);
    splitPane(box, handle, left, { key: 'mirror', cssVar: '--mirw', min: 220, restMin: 226 });
    drawMirrorBar();
  }
  shownPanes().forEach(drawTabs);
}

function setSide(P) {
  const s = S;
  if (!s || !s.mirror || s.cur === P.i) return;
  s.cur = P.i;
  s.panes.forEach((x) => x.el.tabs.parentElement.classList.toggle('cur', x === P));
  drawStatus();
}

function drawGeneralInfo() {
  const s = S;
  const f = s.entry.facts || {};
  const toggle = h('button', { class: 'btn small', type: 'button', onclick: () => { s.giOpen = !s.giOpen; if (s.giFolded) s.giFolded.was = s.giOpen; prefs.set({ giOpen: s.giOpen }); drawGeneralInfo(); } },
    s.giOpen ? 'Hide general info' : 'Show general info');
  const pick = casePicker();
  const head = h('div', { class: 'gi-head' }, pick,
    h('div', { class: 'row', style: { alignItems: 'baseline' } }, h('span', { class: 'gi-host' }, f.Hostname || s.entry.filename),
      h('span', { class: 'mono muted', style: { fontSize: '12px' } }, [f.Version, f.Type, f.Date && `collected ${f.Date}`].filter(Boolean).join(', '))),
    h('span', { class: 'row' },
      mach().policyAvailable ? h('button', { class: 'btn small primary', type: 'button', onclick: () => openSpecial('policy') }, 'Objects & policy') : null,
      (s.entry.cpview || []).length ? h('button', { class: 'btn small primary', type: 'button', onclick: () => openSpecial('cpview') },
        s.entry.cpview.every((x) => /^history(_SGM_\d+_\d+)?\.cpview\.db$/.test(x)) ? 'Logs history' : 'CPView history') : null,
      mach().topology && mach().topology.available ? h('button', { class: 'btn small primary', type: 'button', title: 'Map of the Check Point machines this cpinfo knows: policy, logs, clusters, SIC', onclick: () => openSpecial('topology') }, 'Topology') : null,
      mach().perfAvailable ? h('button', { class: 'btn small primary', type: 'button', title: 'Acceleration, CoreXL, firewall memory, connections and licenses at a glance, and the health check and cpm_doctor results', onclick: () => openSpecial('perf') }, 'Performance') : null,
      mach().cgAvailable ? h('button', { class: 'btn small primary', type: 'button', title: 'Data centers the CloudGuard Controller maps: their state, failures and since when, and the gateways that enforce their objects', onclick: () => openSpecial('cloudguard') }, 'CloudGuard') : null,
      s.giOpen ? h('button', { class: 'btn small' + (s.giEdit ? ' on' : ''), type: 'button', title: 'Choose which lines General info shows (saved in the current profile)', onclick: toggleGiEdit }, s.giEdit ? 'Done' : 'Lines') : null,
      h('button', { class: 'btn small', type: 'button', title: 'Add a log collection (SmartEventCollectLogs, api status -s, DA logs, cpm_doctor, sho_debug, CloudGuard Controller, or any tar, zip, gz or text file): its text files become searchable here. Files already here are not added twice.', onclick: attachLogs }, 'Add logs'),
      toggle));
  // Added logs: one per line (kind, then its file), as a General info column when that is open, else under the head
  const srcs = logSources(s);
  const logs = srcs.length ? h('div', { class: 'gi-col gi-logs' }, h('h3', {}, s.entry.kind === 'collection' ? 'Logs in this entry' : 'Logs added'),
    srcs.map((a) => h('div', { class: 'gi-log', title: sourceTip(a) },
      h('div', { class: 'gi-log-text' }, h('div', { class: 'gi-log-kind' }, a.title || a.kind), h('div', { class: 'gi-log-file' }, a.name)),
      a.n === 0 ? null : h('button', { class: 'btn link gi-log-x', type: 'button', 'aria-label': `Remove ${a.name}`, title: 'Remove these logs (the entry re-indexes)', onclick: () => detachLogs(a) }, 'Remove')))) : null;
  const body = [];
  if (logs && !s.giOpen && !s.mirror) body.push(h('div', { class: 'gi-logs-solo' }, logs));
  if (s.giOpen) {
    const cols = h('div', { class: 'gi-cols' });
    const editing = s.giEdit && mach().giAll;
    for (const [tab, items] of Object.entries(editing ? mach().giAll : mach().gi || {})) {
      cols.append(h('div', { class: 'gi-col' }, h('h3', {}, tab),
        items.map(([k, v, hidden]) => h('div', { class: 'lead' + (editing && hidden ? ' gi-hidden' : '') },
          editing ? giCheck(tab, k, hidden) : null, h('span', {}, k), h('i'), h('span', { class: 'v' }, v)))));
    }
    if (!cols.childElementCount) cols.append(h('div', { class: 'muted' }, 'The profile has no General Information rules that match this cpinfo.'));
    if (logs) cols.append(logs);
    if (editing) body.push(h('div', { class: 'muted', style: { fontSize: '12px', marginTop: '6px' } }, s.profReadonly
      ? `Profile ${s.ctx.profile} is read-only: pick global or your own profile to change which lines show.`
      : `Untick a line to hide it, tick it to show it again. Saved in profile ${s.ctx.profile} for every cpinfo.`));
    body.push(cols);
  }
  clear(s.el.gi).append(head, ...body);
}

// Adding or removing logs re-indexes the entry: wait for it, then reopen the same view.
async function reopenWhenReady(s) {
  const state = viewState(s);
  s.waitFor = mach().id;
  for (;;) {
    await new Promise((r) => setTimeout(r, 1500));
    if (S !== s) return;
    const e = await api.entry(s.waitFor || s.id).catch(() => null);
    if (!e || e.status === 'failed') { toastError(e ? e.error : 'The cpinfo is gone.'); return; }
    if (e.status === 'ready') { render(s.root, s.ctx, s.id, state); return; }
  }
}

// A log source's details: where its files went and what was left out
function sourceTip(a) {
  const where = a.kind === 'smecollect' ? 'under /SmartEventCollectLogs/' : a.host ? `host ${a.host}${a.host_inferred ? ' (inferred)' : ''}` : 'host unknown, under /sources/' + a.n + '/';
  return [`${a.files} files, ${a.added === undefined ? a.files : a.added} added, ${where}`,
    a.dupes ? `${a.dupes} already here, not added twice` : null,
    (a.nested_kept || []).length ? `${a.nested_kept.length} nested archive(s) kept unexpanded` : null,
    a.added_at ? `added ${a.added_at}` : null, 'Its "Source" section lists every file left out and why.'].filter(Boolean).join('\n');
}

function attachLogs() {
  const s = S;
  const pick = h('input', { type: 'file', multiple: true });
  pick.onchange = async () => {
    const fs = [...pick.files];
    if (!fs.length) return;
    toast(fs.length === 1 ? `Adding ${fs[0].name}; the entry re-indexes and reopens when ready.` : `Adding ${fs.length} files; the entry re-indexes once and reopens when ready.`);
    let bad;
    try { bad = await api.attachAll(mach().id, fs); } catch (e) { toastError(e.message, e.debug); return; }
    if (bad.length) toastError('Not added: ' + bad.join('; '), bad.details.join('\n\n') || undefined);
    if (bad.length === fs.length) return;
    spin();
    reopenWhenReady(s);
  };
  pick.click();
}

async function detachLogs(a) {
  const s = S;
  if (!await dialog('Remove logs', h('p', {}, `Remove ${a.name} from this entry? It re-indexes without them.`), [['Cancel', false], ['Remove', true]])) return;
  try { await api.detach(mach().id, a.n); } catch (e) { toastError(e.message, e.debug); return; }
  reopenWhenReady(s);
}

async function toggleGiEdit() {
  const s = S;
  s.giEdit = !s.giEdit;
  if (s.giEdit) {
    try { mach().giAll = await api.generalInfo(mach().id, s.ctx.profile, true); } catch (e) { toastError(e.message, e.debug); s.giEdit = false; }
  }
  if (S === s) drawGeneralInfo();
}

function giCheck(tab, label, hidden) {
  const s = S;
  const box = h('input', { type: 'checkbox', 'aria-label': `Show ${label}`, disabled: s.profReadonly });
  box.checked = !hidden;
  box.onchange = async () => {
    try {
      await api.setInfoHidden(s.ctx.profile, tab, label, !box.checked);
      const m = mach();
      const [gi, all] = await Promise.all([api.generalInfo(m.id, s.ctx.profile), api.generalInfo(m.id, s.ctx.profile, true)]);
      if (S !== s) return;
      m.gi = gi; m.giAll = all;
      drawGeneralInfo();
    } catch (e) { box.checked = !box.checked; toastError(e.message, e.debug); }
  };
  return box;
}

function drawTabs(P = pane()) {
  const s = S;
  clear(P.el.tabs);
  P.tabs.forEach((t, i) => {
    const tab = h('div', { class: 'tab' + (i === P.active ? ' on' : ''), role: 'tab', onclick: () => activate(i, P), title: tabTitle(t) + '  (middle-click to close, right-click for more)' },
      chip(tabMachine(t)), h('span', {}, tabLabel(t.sid, t.kind)),
      h('button', { class: 'x', type: 'button', 'aria-label': 'Close tab', onclick: (e) => { e.stopPropagation(); closeTab(i, P); } }, '×'));
    tab.addEventListener('mousedown', (e) => { if (e.button === 1) e.preventDefault(); });  // no autoscroll
    tab.addEventListener('auxclick', (e) => { if (e.button === 1) { e.preventDefault(); closeTab(i, P); } });
    tab.addEventListener('contextmenu', (e) => { e.preventDefault(); openMenu(e.clientX, e.clientY, tabMenu(P, i)); });
    P.el.tabs.append(tab);
  });
  if (!s.mirror && P.tabs.length) {
    P.el.tabs.append(h('button', { class: 'btn small tab-split', type: 'button', title: 'Show this tab in a second pane beside it', onclick: () => sendTab(P, P.active, true) }, 'Split'));
  }
  const on = P.el.tabs.querySelector('.tab.on');
  if (on) on.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  if (!P.tabs.length) {
    clear(P.el.toolbar);
    clear(P.el.content).append(h('div', { class: 'empty' }, 'Pick a section from the navigator, or search, to open it here.'));
  }
}

// ---------- the mirror view: a tab in a second pane, one find for both, and the two scrolling together ----------
const isText = (t) => t && !t.kind && (!t.viewer || t.viewer === 'Text Viewer');
const mirrorSet = (name, find = '') => ({ follow: followFor(name), loose: followFor(name) === 'time', offset: 0, find: find || '' });

/** Put a tab in the other side too (copy) or move it there; the mirror view opens if it was closed. */
function sendTab(P, i, copy) {
  const s = S;
  const t = P.tabs[i];
  const Q = s.panes[1 - P.i];
  if (!t) return;
  const same = Q.tabs.findIndex((x) => (t.kind ? x.kind === t.kind && x.m === t.m : x.sid === t.sid));
  if (same >= 0) Q.active = same; else { Q.tabs.push(copy ? JSON.parse(JSON.stringify(t)) : t); Q.active = Q.tabs.length - 1; }
  if (!copy) { P.tabs.splice(i, 1); P.active = Math.min(P.active, P.tabs.length - 1); }
  if (!s.mirror) s.mirror = { ...mirrorSet(t.kind ? '' : labelOf(t.sid), t.find), follow: 'off' };
  showPanes();
}

/** The same file of another machine beside this one, following by time (logs) or by line, with differences marked. */
function compareWith(P, t, m) {
  const s = S;
  const sid = matchSection(s.nodes, t.sid, s.nodes, m);
  if (sid === null) { toast(`${s.machines[m].label} does not have this file.`); return; }
  const Q = s.panes[1 - P.i];
  let i = Q.tabs.findIndex((x) => x.sid === sid);
  if (i < 0) { Q.tabs.push({ sid, viewer: null, line: 1, highlight: null, find: t.find }); i = Q.tabs.length - 1; }
  Q.active = i;
  P.active = P.tabs.indexOf(t);
  s.mirror = mirrorSet(labelOf(sid), t.find);
  s.driver = P.i;
  showPanes();
}

function showPanes() {
  layoutPanes();
  for (const P of shownPanes()) if (P.tabs.length) activate(Math.max(0, P.active), P);
}

/** Back to one pane: what the other side had open joins its tabs. */
function closeMirror() {
  const s = S;
  const [A, B] = s.panes;
  const keep = tabOf(pane()) || tabOf(A) || tabOf(B);
  for (const t of B.tabs) if (!A.tabs.some((x) => (t.kind ? x.kind === t.kind && x.m === t.m : x.sid === t.sid))) A.tabs.push(t);
  A.active = Math.max(0, A.tabs.findIndex((x) => x === keep || (!keep.kind && x.sid === keep.sid)));
  B.tabs = []; B.active = -1;
  s.mirror = null;
  showPanes();
}

function tabMenu(P, i) {
  const s = S;
  const t = P.tabs[i];
  const items = s.mirror ? [['Move to the other side', () => sendTab(P, i, false)], ['Show on both sides', () => sendTab(P, i, true)]]
    : [['Send to split view', () => sendTab(P, i, P.tabs.length < 2)]];
  if (!t.kind) {
    if (s.all) s.machines.forEach((m, k) => { if (k !== tabMachine(t) && matchSection(s.nodes, t.sid, s.nodes, k) !== null) items.push([`Compare with ${m.label}`, () => compareWith(P, t, k)]); });
    else if (s.caseInfo) {
      const names = machineLabels(s.caseInfo.entries.map((e) => ({ ...e, date: shortDate(e.date) })));
      s.caseInfo.entries.forEach((e, k) => { if (e.id !== s.id && e.status === 'ready' && e.kind !== 'cpview') items.push([`Compare with ${names[k]}`, () => { P.active = i; switchCase(s.id, true, e.id); }]); });
    }
  }
  items.push(['Close', () => closeTab(i, P)]);
  if (P.tabs.length > 1) items.push(['Close the others', () => { P.tabs = [t]; activate(0, P); }]);
  return items;
}

let menu = null;
function closeMenu() { if (menu) { menu.off(); menu.el.remove(); menu = null; } }
function openMenu(x, y, items) {
  closeMenu();
  const el = h('div', { class: 'ctx-menu', role: 'menu' }, items.map(([label, go]) => h('button', { type: 'button', role: 'menuitem', onclick: () => { closeMenu(); go(); } }, label)));
  document.body.append(el);
  el.style.left = Math.max(4, Math.min(x, innerWidth - el.offsetWidth - 6)) + 'px';
  el.style.top = Math.max(4, Math.min(y, innerHeight - el.offsetHeight - 6)) + 'px';
  const away = (e) => { if (!el.contains(e.target)) closeMenu(); };
  const key = (e) => {
    const all = [...el.children], at = all.indexOf(document.activeElement);
    if (e.key === 'Escape') closeMenu();
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') all[(at + (e.key === 'ArrowDown' ? 1 : -1) + all.length) % all.length].focus();
    else return;
    e.preventDefault(); e.stopPropagation();
  };
  document.addEventListener('pointerdown', away, true);
  document.addEventListener('keydown', key, true);
  window.addEventListener('blur', closeMenu);
  menu = { el, off: () => { document.removeEventListener('pointerdown', away, true); document.removeEventListener('keydown', key, true); window.removeEventListener('blur', closeMenu); } };
  el.firstChild.focus();
}

function drawMirrorBar() {
  const s = S;
  const M = s.mirror;
  const find = h('input', { class: 'field', value: M.find, placeholder: 'Find in both sides', 'aria-label': 'Find in both sides' });
  const run = () => { M.find = find.value; for (const P of s.panes) if (isText(tabOf(P))) { tabOf(P).find = find.value; runFind(P); } };
  find.oninput = debounce(run, 300);
  const step = (dir) => {
    const P = pane().find.hits.length ? pane() : s.panes.find((x) => x.find.hits.length) || pane();
    if (tabOf(P)) { s.driver = P.i; findNext(P, dir); }
  };
  find.onkeydown = (e) => { if (e.key === 'Enter') { if (M.find !== find.value) run(); else step(e.shiftKey ? -1 : 1); } };
  const follow = (v, label, title) => h('button', { class: 'btn small' + (M.follow === v ? ' on' : ''), type: 'button', title, 'aria-pressed': String(M.follow === v),
    onclick: () => { M.follow = v; s.driver = s.cur; drawMirrorBar(); syncPanes(); } }, label);
  const off = h('input', { class: 'field mirror-off', type: 'number', step: '1', value: String(M.offset), 'aria-label': 'Seconds to add to the left clock' });
  off.onchange = () => { M.offset = Number(off.value) || 0; syncPanes(); };
  s.el.mfind = find;
  s.el.mnote = h('span', { class: 'muted mirror-note', role: 'status' });
  clear(s.el.bar).append(
    h('span', { class: 'row mirror-find' }, find, h('button', { class: 'btn small', type: 'button', 'aria-label': 'Previous match', onclick: () => step(-1) }, '↑'),
      h('button', { class: 'btn small', type: 'button', 'aria-label': 'Next match', onclick: () => step(1) }, '↓')),
    h('span', { class: 'row' }, h('span', { class: 'muted' }, 'Scroll together'), follow('off', 'Off', 'Each side scrolls on its own'),
      follow('time', 'By time', 'Scroll one log and the other goes to the same moment, even in another format'),
      follow('line', 'By line', 'Keep the same lines level and mark the differences')),
    ...(M.follow === 'time' ? [h('label', { class: 'row', title: 'Seconds to add to the left side\'s clock, when the two machines are not in sync' }, h('span', { class: 'muted' }, 'Left clock'), off, h('span', { class: 'muted' }, 's'))] : []),
    ...(M.follow === 'line' ? [] : [h('button', { class: 'btn small', type: 'button', title: 'With each side scrolled to the same event: set the clock difference from their middle lines, then scroll by time', onclick: matchClocks }, 'Match clocks here')]),
    ...(M.follow === 'line' ? [h('label', { class: 'row', title: 'Lines that differ only in their time, process id or another number count as the same' },
      h('input', { type: 'checkbox', checked: M.loose ? '' : undefined, onchange: (e) => { M.loose = e.target.checked; syncPanes(); } }), 'Ignore numbers'), h('button', { class: 'btn small', type: 'button', onclick: () => stepDiff(-1) }, 'Previous difference'), h('button', { class: 'btn small', type: 'button', onclick: () => stepDiff(1) }, 'Next difference')] : []),
    s.el.mnote,
    h('span', { class: 'row mirror-end' }, h('button', { class: 'btn small', type: 'button', title: 'Swap the two sides', onclick: swapPanes }, 'Swap'), h('button', { class: 'btn small', type: 'button', onclick: closeMirror }, 'Close split')));
}

function swapPanes() {
  const s = S;
  const [A, B] = s.panes;
  [A.tabs, B.tabs] = [B.tabs, A.tabs];
  [A.active, B.active] = [B.active, A.active];
  s.mirror.offset = -s.mirror.offset;
  showPanes();
}

const bothText = () => S.mirror && S.panes.every((P) => P.text);
const middle = (P) => Math.min(P.text.total, P.text.topLine() + Math.floor(P.text.el.clientHeight / 42));
const noteMirror = (text) => { if (S.el.mnote) S.el.mnote.textContent = text; };

/** Both sides are open (or how they follow changed): compare them if by line, then bring the other side level. */
async function syncPanes() {
  const s = S;
  if (!s.mirror) return;
  s.blocks = null;
  for (const P of s.panes) if (P.text) { P.text.setDiff(null); P.text.setLevel(null); }
  noteMirror('');
  if (s.mirror.follow === 'off') return;
  if (!bothText()) { if (s.panes.every((P) => P.tabs.length && !P.busy)) noteMirror('Open a text file on both sides to scroll them together.'); return; }
  if (s.mirror.follow === 'line') {
    const [a, b] = s.panes.map((P) => tabOf(P).sid);
    noteMirror('Comparing...');
    let r;
    try { r = await api.mirrorDiff(loc(a), loc(b), !s.mirror.loose); } catch (e) { if (S === s) noteMirror(e.message); return; }
    if (S !== s || !bothText() || s.mirror.follow !== 'line' || tabOf(s.panes[0]).sid !== a || tabOf(s.panes[1]).sid !== b) return;
    s.blocks = r.blocks;
    s.panes.forEach((P, i) => P.text.setDiff(sideRanges(r.blocks, i)));
    noteMirror(r.too_big ? 'Too long to compare; scrolling by line number.' : r.blocks.length ? `${r.blocks.length.toLocaleString()} difference${r.blocks.length === 1 ? '' : 's'}` : 'No differences');
  }
  followFrom(s.panes[s.driver === 1 ? 1 : 0]);
}

/** One side moved: bring the other one level with it. */
function followFrom(P) {
  const s = S;
  if (!bothText() || s.mirror.follow === 'off') return;
  const Q = s.panes[1 - P.i];
  if (s.mirror.follow === 'line') {
    if (!s.blocks) return;
    const n = middle(P), to = Math.min(Q.text.total, beside(s.blocks, n, P.i));
    Q.text.el.scrollTop = P.text.el.scrollTop + (to - n) * 21;
    return;
  }
  clearTimeout(s.followT);
  s.followT = setTimeout(async () => {
    if (S !== s || !bothText()) return;
    const n = middle(P), seq = s.followSeq = (s.followSeq || 0) + 1;
    let r;
    try { r = await api.mirrorTime(loc(tabOf(P).sid), loc(tabOf(Q).sid), n, P.i ? -s.mirror.offset : s.mirror.offset); } catch (e) { if (S === s) noteMirror(e.message); return; }
    if (S !== s || seq !== s.followSeq || !bothText() || s.mirror.follow !== 'time') return;
    if (!r.line) { noteMirror(`No times in the ${(r.without === 'from') === (P.i === 0) ? 'left' : 'right'} file, so they cannot follow by time.`); return; }
    noteMirror(clockOf(r.time, tabOf(P).sid));
    P.text.setLevel(n);
    Q.text.setLevel(r.line);
    Q.text.scrollToLine(r.line);
  }, 80);
}

// A moment as the machine's own clock shows it
function clockOf(t, sid) {
  const zone = (S.machines[split(sid)[0]].entry.facts || {}).Timezone;
  try { return new Date(t * 1000).toLocaleString('sv-SE', { timeZone: zone || 'UTC' }); } catch { return new Date(t * 1000).toLocaleString('sv-SE', { timeZone: 'UTC' }) + ' UTC'; }
}

async function matchClocks() {
  const s = S;
  if (!bothText()) return;
  const [a, b] = await Promise.all(s.panes.map((P) => api.mirrorTime(loc(tabOf(P).sid), loc(tabOf(P).sid), middle(P), 0).catch(() => ({}))));
  if (S !== s || !s.mirror) return;
  if (!a.time || !b.time) { toast(`No time near the middle of the ${a.time ? 'right' : 'left'} side.`); return; }
  s.mirror.offset = Math.round(b.time - a.time);
  s.mirror.follow = 'time';
  drawMirrorBar();
  syncPanes();
}

function stepDiff(dir) {
  const s = S;
  if (!bothText() || !s.blocks || !s.blocks.length) return;
  const P = pane(), n = middle(P), at = s.blocks.map((b) => b[P.i * 2]);
  const last = s.diffAt !== undefined && P.text.current === at[s.diffAt] ? s.diffAt : null;
  let i = last !== null ? last + dir : dir > 0 ? at.findIndex((x) => x > n) : at.findLastIndex((x) => x < n);
  if (i < 0) i = dir > 0 ? 0 : at.length - 1;
  i = (i + at.length) % at.length;
  s.diffAt = i;
  s.driver = P.i;
  P.text.current = at[i];
  P.text.scrollToLine(at[i]);
  P.text.paint(true);
}

/** Mark every place a word appears, on both sides ('' or the same word again: none). */
function setMark(word) {
  const s = S;
  s.mark = word === s.mark ? '' : word;
  for (const P of s.panes) { if (P.text) P.text.setMark(markRe()); drawMark(P); }
}
const markRe = () => (S.mark ? new RegExp('(?<![\\w])' + S.mark.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\w])', 'g') : null);
function drawMark(P) {
  if (P.el.mark) clear(P.el.mark).append(...(S.mark ? [h('mark', { class: 'mk' }, S.mark), h('button', { class: 'btn link', type: 'button', title: 'Stop marking it (Esc)', onclick: () => setMark('') }, 'clear')] : []));
}
function findBox() {
  const el = S.mirror ? S.el.mfind : S.panes[0].findIn;
  return el && document.body.contains(el) ? el : null;
}

const tabTitle = (t) => (t.kind ? [S.all ? S.machines[t.m || 0].label : '', tabLabel(t.sid, t.kind)].filter(Boolean).join(' / ') : pathOf(t.sid));

// Short tab label: drop the parent's name prefix and directory paths ("cpstat -f accelerator vpn").
function tabLabel(sid, kind) {
  if (kind === 'policy') return 'Objects & policy';
  if (kind === 'topology') return 'Topology';
  if (kind === 'perf') return 'Performance';
  if (kind === 'cloudguard') return 'CloudGuard';
  if (kind === 'cpview') return 'CPView history';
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

function closeTab(i, P = pane()) {
  const s = S;
  P.tabs.splice(i, 1);
  if (i < P.active || P.active >= P.tabs.length) P.active -= 1;
  if (P.active < 0 && P.tabs.length) P.active = 0;
  if (s.mirror && !P.tabs.length) { closeMirror(); drawNavList(); return; }     // an empty side has nothing to mirror
  drawTabs(P);
  if (P.active >= 0) activate(P.active, P); else closeView(P);
  drawNavList();
}

// Open the section of an embedded file (or a command) by its full path or name, from the Topology details.
function openPath(path, m = 0) {
  const hit = [...S.nodes].find(([id, n]) => (n.path === path || n.name === path) && split(id)[0] === m);
  if (hit) openSection(hit[0]); else toast(`${path} is not a section of this cpinfo`);
}

function openSpecial(kind) {
  const s = S;
  const P = pane();
  let i = P.tabs.findIndex((t) => t.kind === kind && (t.m || 0) === s.focus);
  if (i < 0) { P.tabs.push({ kind, m: s.focus, [SPECIAL[kind]]: kind === 'topology' ? { hidden: [] } : {} }); i = P.tabs.length - 1; }
  activate(i, P);
}

async function openSection(sid, line = null, find = null) {
  const s = S;
  const P = pane();
  let i = P.tabs.findIndex((t) => t.sid === sid);
  if (i < 0) { P.tabs.push({ sid, viewer: null, line: line || 1, highlight: null, find: find || '' }); i = P.tabs.length - 1; }
  else { if (line) P.tabs[i].line = line; if (find !== null) P.tabs[i].find = find; }
  if (s.mirror && find !== null) {              // a search result: the one find box, so the other side looks for it too
    s.mirror.find = find; s.el.mfind.value = find;
    const Q = s.panes[1 - P.i];
    if (isText(tabOf(Q))) { tabOf(Q).find = find; runFind(Q); }
  }
  s.driver = P.i;
  activate(i, P);
  drawNavList();
}

async function activate(i, P = pane()) {
  const s = S;
  P.active = i;
  const seq = P.seq += 1;
  const live = () => S === s && P.seq === seq;         // still the tab this call opened
  drawTabs(P);
  drawStatus();
  const t = P.tabs[i];
  if (!t) return;
  closeView(P);
  P.find = { q: '', hits: [], pos: -1 };
  P.findIn = null;
  P.busy = true;
  try { await openTab(P, t, live); } finally { P.busy = false; }
  if (live()) syncPanes();
}

async function openTab(P, t, live) {
  const s = S;
  const stopWith = (stop) => { if (live()) P.stop = stop; else stop(); };
  clear(P.el.content);
  const m = s.machines[tabMachine(t)];
  const own = (sid) => gid(tabMachine(t), sid);         // a page names its machine's own section ids
  if (t.kind === 'topology') {
    clear(P.el.toolbar).append(h('span', { class: 'path' }, 'Topology from the objects files, registry, masters and cphaprob in this cpinfo. Solid: gets policy from; dashed: sends logs to; dotted: alerts. Click a machine for its SIC details.'));
    const dom = s.domain || null;          // '' (MDS level) and null both draw the MDS map
    const data = !dom && m.topology && m.topology.available ? m.topology : await api.topology(m.id, dom).catch(() => null);
    if (!live()) return;
    if (!data || !data.available) { P.el.content.append(h('div', { class: 'empty' }, 'This cpinfo has nothing to draw a topology from.')); return; }
    if (data.kind === 'vsx' && s.part) {   // Show = one VS: that device is selected on the box's map
      const n = data.nodes.find((x) => x.vsid === s.part);
      if (n) t.topo.selected = n.id;
    }
    P.stop = renderTopology(P.el.content, data, t.topo, () => {}, (path) => openPath(path, tabMachine(t)),   // t.topo is read when the page is shared
      { key: `cpv.orbit.${m.id}.${dom || '-'}`, onDomain: (d) => setDomain(d), onPart: (v) => setPart(v) });
    return;
  }
  if (t.kind === 'perf') {
    clear(P.el.toolbar).append(h('span', { class: 'path' }, 'Performance: read from the command output in this upload. Click a row or a check to open its section.'));
    perfView(P.el.content, m.id, t.perf, (sid) => openSection(own(sid)));
    return;
  }
  if (t.kind === 'cloudguard') {
    clear(P.el.toolbar).append(h('span', { class: 'path' }, 'CloudGuard: the data center objects in this upload and how each shows up in cloud_proxy.elg. Open one for its log report. Times are the machine\'s local time.'));
    cloudguardView(P.el.content, m.id, t.cg, (sid, line) => openSection(own(sid), line));
    return;
  }
  if (t.kind === 'policy') {
    clear(P.el.toolbar).append(h('span', { class: 'path' }, 'Objects & policy from objects_5_0.C and rulebases_5_0.fws in this cpinfo.'));
    policyView(P.el.content, m.id, t.pol);
    return;
  }
  if (t.kind === 'cpview') {
    const hint = h('span', { class: 'path' });
    clear(P.el.toolbar).append(hint);
    cpviewView(P.el.content, m.id, s.ctx.profile, t.cpv, () => {}, (text) => { hint.textContent = text; }).then(stopWith);
    return;
  }
  let info;
  try { info = await api.section(...loc(t.sid), s.ctx.profile); } catch (e) { P.el.content.append(h('div', { class: 'empty' }, e.message)); return; }
  if (!live()) return;
  if (!t.viewer) t.viewer = isHtml(pathOf(t.sid)) ? 'Rendered' : info.viewer;   // an HTML report opens rendered
  drawToolbar(P, t, info);
  if (t.viewer === 'Rendered') P.el.content.append(renderedFrame(api.renderUrl(...loc(t.sid)), pathOf(t.sid)));
  else if (t.viewer === 'Table Viewer') tableView(P.el.content, ...loc(t.sid), s.ctx.profile);
  else if (t.viewer === 'Sqlite Viewer') sqliteView(P.el.content, ...loc(t.sid));
  else openText(P, t, info);
}

function drawToolbar(P, t, info) {
  const s = S;
  const views = [['Text Viewer', 'Text'], ['Table Viewer', 'Table']];
  if (isHtml(pathOf(t.sid))) views.unshift(['Rendered', 'Rendered']);
  if (info.uue) views.push(['Sqlite Viewer', 'SQLite']);
  const findIn = h('input', { class: 'field', value: t.find || '', placeholder: 'Find in section', 'aria-label': 'Find in section', style: { width: '170px', minHeight: '28px' } });
  const pos = h('span', { class: 'muted mono', style: { fontSize: '12px', minWidth: '64px' } });
  P.findPos = pos; P.findIn = findIn;
  P.el.mark = h('span', { class: 'row marked' });
  if (s.mirror) t.find = s.mirror.find;             // the mirror bar's one find box serves both sides
  findIn.onkeydown = (e) => { if (e.key === 'Enter') { t.find = findIn.value; findNext(P, e.shiftKey ? -1 : 1); } };
  findIn.oninput = debounce(() => { t.find = findIn.value; runFind(P); }, 300);
  put(clear(P.el.toolbar),
    h('span', { class: 'path', title: pathOf(t.sid) }, `${pathOf(t.sid)}, ${info.line_count} lines`),
    t.viewer === 'Text Viewer' ? P.el.mark : null,
    t.viewer === 'Text Viewer' && s.mirror ? pos : null,
    t.viewer === 'Text Viewer' && !s.mirror ? [findIn, pos,
      h('button', { class: 'btn small', type: 'button', onclick: () => findNext(P, -1), 'aria-label': 'Previous match' }, '↑'),
      h('button', { class: 'btn small', type: 'button', onclick: () => findNext(P, 1), 'aria-label': 'Next match' }, '↓')] : null,
    views.map(([v, l]) => h('button', { class: 'btn small' + (t.viewer === v ? ' on' : ''), type: 'button', onclick: () => { t.viewer = v; activate(P.active, P); } }, l)),
    t.viewer === 'Text Viewer' ? h('button', { class: 'btn small', type: 'button', onclick: () => editSection(t, info) }, 'Edit copy') : null,
    h('a', { class: 'btn small', href: api.exportUrl(...loc(t.sid)), download: '' }, 'Export'));
  drawMark(P);
}

function openText(P, t, info) {
  const s = S;
  const v = P.text = new TextView(P.el.content, { entryId: loc(t.sid)[0], sid: loc(t.sid)[1], total: info.line_count, highlightRange: t.highlight,
    onHighlight: (r) => { t.highlight = r; }, onMark: (word) => { if (word) setMark(word); } });
  v.setMark(markRe());
  v.scrollToLine(t.highlight ? t.highlight[0] : (t.line || 1), t.line > 1 || !!t.highlight);
  v.el.addEventListener('scroll', () => {
    if (P.text !== v) return;
    t.line = v.topLine();
    if (s.mirror && (s.driver === 1 ? 1 : 0) === P.i) followFrom(P);
  });
  if (t.find) runFind(P, true);
}

async function runFind(P, keepLine = false) {
  const s = S;
  const t = tabOf(P);
  const q = (t.find || '').trim();
  const f = P.find = { q, hits: [], pos: -1 };
  const still = () => S === s && P.find === f;
  const say = (text) => { if (P.findPos) P.findPos.textContent = text; };
  if (!q) { if (P.text) P.text.setFind(null); say(''); return; }
  try {
    const r = await api.search(loc(t.sid)[0], { q, mode: s.search.mode, section: loc(t.sid)[1], limit: 5000 });
    if (!still()) return;
    f.hits = [...new Set(r.hits.map((x) => x.line))];
  } catch (e) {
    if (!still()) return;
    say(e.status === 409 ? 'index building...' : e.message);
    if (e.status === 409) setTimeout(() => { if (still()) runFind(P, keepLine); }, 2000);
    return;
  }
  if (!P.text) return;
  P.text.setFind(queryRegex(q, s.search.mode));
  if (!f.hits.length) { say('0 of 0'); return; }
  const start = keepLine ? (t.line || 1) : P.text.topLine();
  f.pos = Math.max(0, f.hits.findIndex((n) => n >= start));
  // sides that scroll together: only the one being used jumps to its match, the other follows it
  if (s.mirror && s.mirror.follow !== 'off' && P.i !== (s.driver === 1 ? 1 : 0)) { say(`${f.hits.length} found`); return; }
  showFind(P);
}

function findNext(P, dir) {
  const f = P.find;
  if (!f.hits.length || f.q !== (tabOf(P).find || '').trim()) { runFind(P); return; }
  f.pos = (f.pos + dir + f.hits.length) % f.hits.length;  // wraps around
  showFind(P);
}

function showFind(P) {
  const n = P.find.hits[P.find.pos];
  P.findPos.textContent = `${P.find.pos + 1} of ${P.find.hits.length}`;
  if (P.text) { P.text.current = n; P.text.scrollToLine(n); P.text.paint(true); }
}

async function editSection(t, info) {
  const s = S;
  if (info.line_count > 50000) { toast('This section is too large to edit here; use Export instead.'); return; }
  const r = await fetch(api.exportUrl(...loc(t.sid)));
  const text = await r.text();
  const area = h('textarea', { class: 'field', rows: '18', style: { width: '100%' } }, text);
  const ok = await dialog('Edit a copy (the cpinfo itself is never changed)', area, [['Cancel', false], ['Export edited copy', true, 'primary']]);
  if (!ok) return;
  const res = await api.exportEdited(...loc(t.sid), area.value);
  const blob = await res.blob();
  const a = h('a', { href: URL.createObjectURL(blob), download: (S.nodes.get(t.sid)?.name || 'section').replace(/[\\/]/g, '_') + '.edited.txt' });
  document.body.append(a); a.click(); a.remove();
}

// ---------- share ----------
// The page state a share link (or a reopen after re-indexing) restores.
function viewState(s) {
  const tab = (t) => (t.kind ? { kind: t.kind, m: t.m || 0, [SPECIAL[t.kind]]: t[SPECIAL[t.kind]] }
    : { sid: t.sid, viewer: t.viewer, line: t.line, highlight: t.highlight, find: t.find });
  return {
    tabs: s.panes[0].tabs.map(tab),
    ...(s.mirror ? { mirror: { tabs: s.panes[1].tabs.map(tab), active: s.panes[1].active, set: s.mirror } } : {}),
    ...(s.mark ? { mark: s.mark } : {}),
    ...(s.all ? { case: s.machines.map((m) => m.id) } : {}),
    active: s.panes[0].active, ticked: s.ticked, search: s.search, profile: s.ctx.profile, domain: s.domain, part: s.part,
  };
}

async function share() {
  const s = S;
  if (!s) return;
  const state = viewState(s);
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
  } catch (e) { toastError(e.message, e.debug); }
}

