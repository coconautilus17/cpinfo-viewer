// Library page. The data and every action (open, download, edit, re-index, delete, extras, upload, find) are
// shared; each theme lays them out its own way (LAYOUTS). Functions are identical in every theme.
import { api } from './api.js';
import { h, clear, debounce, fmtBytes, fmtDate, toast, toastError, ERROR_MS, dialog, prefs } from './util.js';
import { showActionLog } from './actionlog.js';
import { spin } from './owl.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let timer = null;
let onTheme = null;
const S = { query: '', sel: null, caseSel: '*' };   // selection survives the 1.5 s refreshes while indexing

export function destroy() {
  clearInterval(timer); timer = null;
  if (onTheme) window.removeEventListener('cpv-theme', onTheme);
  onTheme = null;
}

const NO_CASE = '(no case number)';
const LOGS_ABOUT = 'Add a log collection to this entry: SmartEventCollectLogs, api status -s, the CPUSE Deployment Agent logs, '
  + 'cpm_doctor, sho_debug, the CloudGuard Controller logs, or any other log: a plain file of any name, or a tar, zip, gz, bz2 or xz archive. Its text files become searchable next '
  + 'to the entry\'s own; files it already has are not added twice.';
// Every attached log source except VS captures, which are parts of a VSX box
const logSources = (e) => (e.attachments || []).filter((a) => a.kind !== 'vs');

// What an entry is doing while it is not done, for the row and the upload panel: "Unpacking 23%", then
// "Ready, building search 40%" (it can be browsed while search builds).
export function stageText(e) {
  if (e.status === 'indexing') return `${e.stage || 'Indexing'} ${Math.round((e.progress || 0) * 100)}%`;
  if (e.status === 'ready' && e.search_status === 'building') return `Ready, building search ${Math.round((e.search_progress || 0) * 100)}%`;
  if (e.status === 'ready') return e.search_status === 'failed' ? 'Ready, no search index' : 'Ready';
  return e.status === 'failed' ? `Failed: ${e.error || ''}` : e.status;
}
// Overall bar for the same: indexing fills the first 70%, the search build the rest.
const stageBar = (e) => e.status === 'indexing' ? 0.7 * (e.progress || 0)
  : (e.status === 'ready' && e.search_status === 'building') ? 0.7 + 0.3 * (e.search_progress || 0) : 1;

// ---------- shared data ----------
function model(e) {
  const f = e.facts || {};
  const status = e.status === 'indexing' ? stageText(e)
    : (e.status === 'ready' && e.search_status === 'building') ? stageText(e)
      : (e.status === 'ready' && e.search_status === 'failed') ? 'ready, no search index' : e.status;
  return {
    e, id: e.id, title: e.nickname || e.filename, named: !!e.nickname, file: e.filename, note: e.note || '',
    caseNo: e.case_number || '', host: f.Hostname || '', type: f.Type || '', platform: f.Platform || '', version: f.Version || '',
    collected: f.Date || '', uploaded: fmtDate(e.uploaded_at), size: fmtBytes(e.size_bytes), status,
    statusClass: e.status, error: e.error || '', extras: e.extras || [], ready: e.status === 'ready',
    keep: !!e.keep, expires: expiryText(e),
    full: e.full_status || '', fullText: fullText(e),
    canFull: e.status === 'ready' && e.kind !== 'cpview' && e.search_status !== 'failed',
    sources: logSources(e),
    collection: e.kind === 'collection',
    vs: (e.attachments || []).filter((a) => a.kind === 'vs'),
    vsCtx: f['VSX context'] || '',
    canAttach: e.status === 'ready' && e.kind !== 'cpview',
  };
}

// A VSX capture: the box with its VS captures, or a virtual system on its own (it joins its box's VS0 when that arrives)
function vsxChip(m) {
  if (m.vs.length) {
    return h('span', { class: 'chip lib-sme', title: 'VS captures in this entry: ' + m.vs.map((a) => `VS ${a.vsid} ${a.name}`).join(', ') },
      `VSX, ${m.vs.length} VS capture${m.vs.length === 1 ? '' : 's'}`);
  }
  if (m.vsCtx && m.vsCtx !== '0') {
    return h('span', { class: 'chip lib-sme', title: 'A virtual system\'s cpinfo. It joins its box\'s VS0 cpinfo when that is added.' },
      `VS ${m.vsCtx} only`);
  }
  return null;
}

// The optional full index, as shown next to the status
function fullText(e) {
  if (e.full_status === 'building') return `full index ${Math.round((e.full_progress || 0) * 100)}%`;
  if (e.full_status === 'ready') return `full index, ${fmtBytes(e.full_bytes)}`;
  if (e.full_status === 'failed') return 'full index failed';
  return '';
}

const FULL_ABOUT = 'The full index is closer to how DiagnosticsView searches: it indexes every piece of text, so "contains" and regex '
  + 'searches read only the parts of the cpinfo that can match instead of all of it. On big cpinfos that is much '
  + 'faster, and it helps most when searching several cpinfos at once. Normal word searches are already fast '
  + 'without it, and the results are the same either way.';

// Measured on 8 lab cpinfos (230 to 510 MB uncompressed), one user, typical searches; the results were identical.
const FULL_SPEED = [
  ['Word search', '', 'fast', 'same'],
  ['Contains', '', 'about 250 ms', 'about 12 ms'],
  ['Regex with plain text in it', 'Take:\\s*(\\d+)', '490 ms', '5 ms'],
  ['Regex, case-insensitive', '(?i)segmentation fault', '1.4 s', '12 ms'],
  ['The same regex across all 8 cpinfos', '', '9.6 s', '90 ms'],
  ['Regex with no plain text of 3+ characters', '\\d+\\.\\d+', 'reads all', 'same'],
];

function fullSpeedTable() {
  return h('div', {},
    h('table', { class: 'lib-full-cmp' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Search'), h('th', {}, 'Normal index'), h('th', {}, 'Full index'))),
      h('tbody', {}, FULL_SPEED.map(([what, ex, normal, full]) => h('tr', {}, h('td', {}, what, ex ? h('code', { class: 'lib-full-ex' }, ex) : null), h('td', { class: 'mono' }, normal), h('td', { class: 'mono' }, full))))),
    h('p', { class: 'muted' }, 'Measured on 8 lab cpinfos of 230 to 510 MB uncompressed, results identical either way. Production '
      + 'cpinfos are larger, so the gap grows. With 50 people searching at once, some regex searches hit the 20 s limit '
      + 'without it; with it, a typical regex search took under 1 s.'));
}

// "deleted in 12 days" / "deleted today" / "kept"; empty when retention is off
function expiryText(e) {
  if (e.keep) return 'kept';
  if (!e.expires_at) return '';
  const days = Math.ceil((Date.parse(e.expires_at) - Date.now()) / 86400000);
  return days <= 0 ? 'deleted today' : days === 1 ? 'deleted tomorrow' : `deleted in ${days} days`;
}

export function render(root, ctx) {
  destroy();
  let entries = [];
  let retentionDays = 0;
  const retentionNote = h('span', { class: 'muted small lib-retention' });
  let storageProblems = [];
  api.health().then((hl) => { storageProblems = hl.storage || []; draw(); }).catch(() => {});
  api.settings().then((s) => {
    retentionDays = s.retention_days;
    retentionNote.textContent = retentionDays > 0 ? `cpinfos are deleted ${retentionDays} days after they are added; Keep pins one.` : '';
    draw();
  }).catch(() => {});
  const usageText = h('span', { class: 'muted mono', style: { fontSize: '12px' } });

  const usage = h('span', { class: 'lib-usage' });   // usage line + retention note, placed by each layout

  // ---------- upload (one set of controls, placed by each layout) ----------
  const nick = h('input', { class: 'field', placeholder: 'Nickname', 'aria-label': 'Nickname' });
  const caseNo = h('input', { class: 'field', placeholder: 'Case #', 'aria-label': 'Case number' });
  const fileInput = h('input', { type: 'file', class: 'hidden', multiple: true });
  const progress = h('div', { class: 'hidden lib-progress' });
  const choose = h('button', { class: 'btn primary', type: 'button', onclick: () => fileInput.click() }, 'Choose file');
  fileInput.onchange = () => { uploadFiles([...fileInput.files]); fileInput.value = ''; };
  const dropTarget = (el) => {
    el.ondragover = (e) => { e.preventDefault(); el.classList.add('over'); };
    el.ondragleave = () => el.classList.remove('over');
    el.ondrop = (e) => { e.preventDefault(); el.classList.remove('over'); uploadFiles([...e.dataTransfer.files]); };
    return el;
  };
  const dropZone = (cls, ...kids) => {
    const d = dropTarget(h('div', { class: cls, tabindex: '0', role: 'button', 'aria-label': 'Drop a cpinfo here or choose a file' }, ...kids));
    d.onclick = (e) => { if (!e.target.closest('input, button, a')) fileInput.click(); };
    d.onkeydown = (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target === d) { e.preventDefault(); fileInput.click(); } };
    return d;
  };
  const dropText = () => [h('b', {}, 'Drop a cpinfo or a log collection here'), ' or click to choose a file ',
    h('span', { class: 'mono muted', style: { fontSize: '12px' } }, '.info .info.tar.gz, or any log file or archive'),
    h('div', { class: 'muted', style: { fontSize: '13px', marginTop: '3px' } }, "Files copied into the server's inbox/ folder are imported automatically.")];

  async function uploadFiles(files) {
    // one drop or file choice is one batch: every file gets the nickname and case number typed for it
    const fields = { nickname: nick.value, case_number: caseNo.value };
    let failed = false;
    let added = 0;
    // with a case number, log collections join the case's entry: send the cpinfos first so they have one to join
    const isCpinfo = (f) => /\.(info|cpinfo)(\.gz|\.tar\.gz|\.tgz)?$/i.test(f.name);
    files = fields.case_number.trim() ? [...files].sort((a, b) => isCpinfo(b) - isCpinfo(a)) : [...files];
    clear(progress);
    const followers = [];
    for (const f of files) {
      // one row per file: the upload, then what the server does with it until it can be searched
      const bar = h('i');
      const label = h('span', { class: 'mono', style: { fontSize: '12px' } }, `${f.name}: uploading`);
      progress.append(h('div', { class: 'row lib-progress-row' }, label, h('div', { class: 'progress' }, bar)));
      progress.classList.remove('hidden');
      try {
        const r = await api.upload(f, fields, (p) => { bar.style.width = (p * 100).toFixed(0) + '%'; label.textContent = `${f.name}: uploading ${Math.round(p * 100)}%`; });
        const who = r.joined ? `${f.name} (added to ${r.nickname || r.filename})` : f.name;
        bar.style.width = '0%';
        if (r.bundle) {
          // an archive of several machines: one entry per cpinfo in it, each followed on its own row
          toast(`${f.name}: ${r.entries.length} ${r.entries.length === 1 ? 'entry' : 'entries'} created`);
          r.entries.forEach((id, i) => {
            let l = label, b = bar;
            if (i) {
              b = h('i');
              l = h('span', { class: 'mono', style: { fontSize: '12px' } }, '');
              progress.append(h('div', { class: 'row lib-progress-row' }, l, h('div', { class: 'progress' }, b)));
            }
            followers.push(follow(id, `${f.name} (${i + 1} of ${r.entries.length})`, l, b));
          });
          added += r.entries.length;
        } else {
          followers.push(follow(r.id, who, label, bar));
          added++;
        }
      } catch (e) { label.textContent = `${f.name}: ${e.message}`; toastError(`${f.name}: ${e.message}`, e.debug); failed = true; }
      await refresh();
    }
    if (added) spin();
    if (!failed && nick.value === fields.nickname && caseNo.value === fields.case_number) { nick.value = ''; caseNo.value = ''; }
    const results = await Promise.all(followers);
    if (results.some((ok) => !ok)) failed = true;
    setTimeout(() => progress.classList.add('hidden'), failed ? ERROR_MS : 3000);
  }

  // Follow one entry until it is searchable (or failed), showing its stage; true when it ended ready.
  async function follow(id, who, label, bar) {
    for (;;) {
      let e;
      try { e = await api.entry(id); } catch (err) {
        if (err.status === 404) { label.textContent = `${who}: deleted`; return false; }
        await sleep(1500); continue;
      }
      label.textContent = `${who}: ${stageText(e)}`;
      bar.style.width = (stageBar(e) * 100).toFixed(0) + '%';
      if (e.status === 'failed') return false;
      if (e.status === 'ready' && e.search_status !== 'building') return true;
      await sleep(700);
    }
  }

  const search = h('input', { class: 'field lib-search', placeholder: 'Find by nickname, case #, host, version, notes', 'aria-label': 'Search the library', value: S.query });
  search.oninput = debounce(() => { S.query = search.value; refresh(); }, 250);

  // ---------- shared actions ----------
  const stop = (fn) => (ev) => { ev.stopPropagation(); fn(); };
  const open = (m) => { if (!m.ready) return; prefs.set({ lastEntry: m.id }); location.hash = '#/entry/' + m.id; };
  const actions = (m, withOpen = false) => [
    withOpen && m.ready ? h('button', { class: 'btn small primary', type: 'button', onclick: stop(() => open(m)) }, 'Open') : null,
    h('a', { class: 'btn small', href: api.originalUrl(m.id), download: '', onclick: (ev) => ev.stopPropagation() }, 'Download'),
    h('button', { class: 'btn small', type: 'button', onclick: stop(() => edit(m.e)) }, 'Edit'),
    retentionDays > 0 ? h('button', { class: 'btn small' + (m.keep ? ' on' : ''), type: 'button', 'aria-pressed': String(m.keep),
      title: m.keep ? 'Kept: retention will not delete it. Click to let it expire again.' : `Keep it past the ${retentionDays}-day retention`,
      onclick: stop(async () => { try { await api.patchEntry(m.id, { keep: !m.keep }); } catch (err) { toastError(err.message, err.debug); } refresh(); }) }, m.keep ? 'Unkeep' : 'Keep') : null,
    m.statusClass === 'failed' ? h('button', { class: 'btn small', type: 'button', onclick: stop(async () => { await api.reindex(m.id); refresh(); }) }, 'Re-index') : null,
    m.canFull && (m.full === '' || m.full === 'failed') ? h('button', { class: 'btn small', type: 'button',
      title: 'Faster "contains" and regex search for this cpinfo, at the cost of more disk. Use only when needed.',
      onclick: stop(() => buildFull(m.e)) }, 'Full index') : null,
    m.canFull && m.full === 'ready' ? h('button', { class: 'btn small', type: 'button',
      title: `Remove the full index and free ${fmtBytes(m.e.full_bytes)}. Search keeps working with the normal index.`,
      onclick: stop(() => removeFull(m.e)) }, 'Remove full index') : null,
    m.canAttach ? h('button', { class: 'btn small', type: 'button', title: LOGS_ABOUT, onclick: stop(() => attachLogs(m)) }, 'Add logs') : null,
    h('button', { class: 'btn small', type: 'button', onclick: stop(() => remove(m.e)) }, 'Delete'),
  ].filter(Boolean);
  const attachLogs = (m) => {
    const pick = h('input', { type: 'file', multiple: true })   // any file: the server unpacks archives, keeps text, skips binaries;
    pick.onchange = async () => {
      const fs = [...pick.files];
      if (!fs.length) return;
      toast(fs.length === 1 ? `Adding ${fs[0].name}; the entry re-indexes.` : `Adding ${fs.length} files; the entry re-indexes once.`);
      try {
        const bad = await api.attachAll(m.id, fs);
        if (bad.length) toastError('Not added: ' + bad.join('; '), bad.details.join('\n\n') || undefined);
        if (bad.length < fs.length) spin();
      } catch (err) { toastError(err.message, err.debug); }
      refresh();
    };
    pick.click();
  };
  const extras = (m) => (m.extras.length ? h('div', { class: 'lib-extras' }, 'Extras: ',
    m.extras.map((x) => h('a', { href: api.extraUrl(m.id, x), download: '', onclick: (ev) => ev.stopPropagation() }, x))) : null);
  const statusEl = (m) => h('span', { class: 'lib-status' }, h('span', { class: 'status ' + m.statusClass, title: m.error }, m.status),
    m.expires ? h('span', { class: 'lib-expiry' + (m.keep ? ' kept' : '') }, m.expires) : null,
    m.fullText ? h('span', { class: 'lib-full' + (m.full === 'failed' ? ' failed' : ''), title: FULL_ABOUT }, m.fullText) : null,
    m.collection ? h('span', { class: 'chip lib-sme', title: 'Logs without a cpinfo: ' + m.sources.map((a) => `${a.title || a.kind} ${a.name}`).join(', ') }, 'Logs only') : null,
    !m.collection && m.sources.length ? h('span', { class: 'chip lib-sme', title: 'Logs added: ' + m.sources.map((a) => `${a.title || a.kind} ${a.name}`).join(', ') },
      `+${m.sources.length} log source${m.sources.length === 1 ? '' : 's'}`) : null,
    vsxChip(m));
  const errorEl = (m) => (m.error ? h('div', { class: 'muted lib-error' }, m.error) : null);
  // The machine's role, with what it runs on (VM, cloud, appliance, open server) under it
  const typeEl = (m) => h('span', { class: 'lib-type' }, m.type, m.platform ? h('span', { class: 'lib-plat' }, m.platform) : null);
  // the one-line themes: Type, then Platform in its own lighter, smaller span, then Version
  const typeLine = (m) => {
    const out = [];
    if (m.type) out.push(m.type);
    if (m.platform) out.push(h('span', { class: 'lib-plat inline' }, `(${m.platform})`));
    if (m.version) out.push(m.version);
    return out.length ? out.flatMap((x, i) => (i ? [' ', x] : [x])) : null;
  };
  // parts (strings or node lists), falsy ones dropped, with sep between them
  const joinParts = (parts, sep) => parts.filter((x) => x && (!Array.isArray(x) || x.length)).flatMap((x, i) => [...(i ? [sep] : []), ...(Array.isArray(x) ? x : [x])]);
  const facts = (m) => [['Case #', m.caseNo], ['Host', m.host], ['Type', m.type], ['Platform', m.platform], ['Version', m.version], ['Collected', m.collected],
    ['Uploaded', m.uploaded], ['Size', m.size], ['File', m.file]];
  const factList = (m) => h('dl', { class: 'lib-facts' }, facts(m).flatMap(([k, v]) => [h('dt', {}, k), h('dd', { class: 'mono' }, v || '-')]));
  const empty = () => h('div', { class: 'empty' }, S.query ? 'Nothing matches that search.' : 'No cpinfos yet. Drop one above to start.');
  const byCase = (ms) => {
    const groups = new Map();
    for (const m of ms) { const k = m.caseNo || NO_CASE; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(m); }
    const keys = [...groups.keys()].sort((a, b) => (a === NO_CASE) - (b === NO_CASE) || a.localeCompare(b));
    return { groups, keys };
  };

  // ---------- layouts ----------
  const LAYOUTS = {
    // Panes: one dense, fluid table
    table(box, ms) {
      box.append(h('div', { class: 'row between lib-head' }, h('h1', {}, 'Library'), h('div', { class: 'row' }, usage, search)),
        h('div', { class: 'panel' }, h('div', { class: 'row lib-upload' }, dropZone('drop', ...dropText()), nick, caseNo, choose), progress));
      if (!ms.length) { box.append(h('div', { class: 'panel' }, empty())); return; }
      box.append(h('div', { class: 'panel scroll' }, h('table', { class: 'grid lib-table' },
        h('thead', {}, h('tr', {}, ['Nickname', 'Case #', 'Host', 'Type', 'Version', 'Collected', 'Uploaded', 'Size', 'Status'].map((t) => h('th', {}, t)))),
        h('tbody', {}, ms.map((m) => h('tr', { class: m.ready ? 'click' : '', onclick: () => open(m) },
          h('td', { class: 'lib-title' }, m.named ? m.title : h('span', { class: 'muted' }, m.title), m.note ? h('div', { class: 'muted lib-note' }, m.note) : null, extras(m)),
          h('td', { class: 'mono nowrap' }, m.caseNo), h('td', { class: 'mono' }, m.host), h('td', {}, typeEl(m)), h('td', { class: 'nowrap' }, m.version),
          h('td', { class: 'mono small' }, m.collected), h('td', { class: 'mono small' }, m.uploaded), h('td', { class: 'mono small nowrap', style: { textAlign: 'right' } }, m.size),
          h('td', { class: 'lib-side-cell' }, h('div', { class: 'lib-side' }, statusEl(m), errorEl(m), h('div', { class: 'row lib-actions' }, actions(m))))))))));
    },
    // Studio: an app home screen; big drop zone, then the recent cpinfos as rich rows
    recent(box, ms) {
      box.append(h('h1', {}, 'Library'),
        dropZone('lib-hero', h('div', { class: 'lib-hero-text' }, ...dropText()), h('div', { class: 'row lib-hero-form' }, nick, caseNo, choose)), progress,
        h('div', { class: 'row between lib-head' }, h('h2', {}, 'Recent'), h('div', { class: 'row' }, usage, search)));
      if (!ms.length) { box.append(empty()); return; }
      box.append(h('div', { class: 'lib-recent' }, ms.map((m) => h('div', { class: 'lib-item' + (m.ready ? ' click' : ''), onclick: () => open(m) },
        h('div', { class: 'lib-mark ' + m.statusClass }, (m.host || m.title).slice(0, 2).toUpperCase()),
        h('div', { class: 'lib-main' }, h('div', { class: 'lib-name' }, m.title),
          h('div', { class: 'muted lib-meta' }, ...joinParts([m.caseNo, m.host, typeLine(m), m.collected && 'collected ' + m.collected], '  ·  ')),
          m.note ? h('div', { class: 'muted lib-note' }, m.note) : null, extras(m), errorEl(m)),
        h('div', { class: 'lib-side' }, h('div', { class: 'row' }, statusEl(m), h('span', { class: 'mono muted small' }, m.size)),
          h('div', { class: 'muted small' }, 'uploaded ' + m.uploaded), h('div', { class: 'row lib-actions' }, actions(m)))))));
    },
    // Cards: every cpinfo is a card; the first card adds a new one
    cards(box, ms) {
      box.append(h('div', { class: 'row between lib-head' }, h('h1', {}, 'Library'), h('div', { class: 'row' }, usage, search)), progress);
      const add = dropZone('lib-card lib-add', h('div', { class: 'lib-add-plus' }, '+'), ...dropText(), h('div', { class: 'lib-add-form' }, nick, caseNo, choose));
      box.append(h('div', { class: 'lib-cards' }, add, ms.map((m) => h('div', { class: 'lib-card' + (m.ready ? ' click' : ''), onclick: () => open(m) },
        h('div', { class: 'row between' }, statusEl(m), h('span', { class: 'mono muted small' }, m.size)),
        h('div', { class: 'lib-card-host' }, m.host || m.file),
        h('div', { class: 'lib-name' }, m.title),
        h('div', { class: 'lib-chips' }, [m.version, m.type, m.platform, m.caseNo && 'case ' + m.caseNo].filter(Boolean).map((x) => h('span', { class: 'chip' + (x === m.platform ? ' lib-plat-chip' : '') }, x))),
        h('div', { class: 'muted small' }, [m.collected && 'collected ' + m.collected, 'uploaded ' + m.uploaded].filter(Boolean).join(', ')),
        m.note ? h('div', { class: 'muted lib-note' }, m.note) : null, extras(m), errorEl(m),
        h('div', { class: 'row lib-actions' }, actions(m))))));
      if (!ms.length) box.append(empty());
    },
    // Workbench: a dense list beside a detail pane for the selected cpinfo
    split(box, ms) {
      const sel = ms.find((m) => m.id === S.sel) || ms[0];
      box.append(h('div', { class: 'lib-split' },
        dropTarget(h('div', { class: 'lib-split-list' },
          h('div', { class: 'lib-split-bar' }, search, h('div', { class: 'row' }, nick, caseNo, choose), progress,
            h('div', { class: 'muted small' }, 'Drop cpinfo files anywhere on this list. ', usage)),
          ms.length ? h('div', {}, ms.map((m) => h('div', { class: 'lib-line' + (sel && m.id === sel.id ? ' sel' : ''), onclick: () => { S.sel = m.id; draw(); }, ondblclick: () => open(m) },
            h('span', { class: 'lib-name' }, m.title), h('span', { class: 'mono small' }, m.host), h('span', { class: 'small' }, m.version), statusEl(m)))) : empty())),
        h('div', { class: 'lib-split-detail' }, sel ? [
          h('div', { class: 'row between' }, h('h1', {}, sel.title), statusEl(sel)),
          sel.note ? h('p', { class: 'lib-note' }, sel.note) : null, errorEl(sel),
          h('div', { class: 'row lib-actions' }, actions(sel, true)), factList(sel), extras(sel)]
          : h('div', { class: 'empty' }, 'Pick a cpinfo on the left.'))));
    },
    // Report: a printed register, grouped by case number
    register(box, ms) {
      const { groups, keys } = byCase(ms);
      box.append(h('header', { class: 'lib-doc-head' }, h('h1', {}, 'Register of cpinfos'),
        h('p', { class: 'muted' }, `${ms.length} on file, grouped by case number. `, usage)),
      h('div', { class: 'row lib-head' }, search),
      dropZone('lib-doc-add', h('b', {}, 'Add to the register: '), 'drop a cpinfo here or ', choose, ' with ', nick, caseNo), progress);
      if (!ms.length) { box.append(empty()); return; }
      for (const k of keys) {
        box.append(h('section', { class: 'lib-case' }, h('h2', {}, k === NO_CASE ? 'No case number' : 'Case ' + k),
          h('ol', {}, groups.get(k).map((m) => h('li', { class: m.ready ? 'click' : '', onclick: () => open(m) },
            h('span', { class: 'lib-name' }, m.title), ' ',
            h('span', {}, ...joinParts([m.host, typeLine(m), m.collected && 'collected ' + m.collected, m.size], '; '), '. '),
            statusEl(m), m.note ? h('div', { class: 'lib-note' }, m.note) : null, extras(m), errorEl(m),
            h('div', { class: 'lib-actions' }, actions(m)))))));
      }
    },
    // Console: an `ls -l` style listing with an upload prompt
    listing(box, ms) {
      box.append(h('div', { class: 'lib-prompt' }, h('span', { class: 'acc' }, '$ '), 'upload ', dropZone('lib-prompt-drop', '[drop a cpinfo here]'), nick, caseNo, choose), progress,
        h('div', { class: 'lib-prompt' }, h('span', { class: 'acc' }, '$ '), 'find ', search),
        h('div', { class: 'lib-prompt muted' }, `total ${ms.length}, `, usage));
      if (!ms.length) { box.append(empty()); return; }
      box.append(h('div', { class: 'lib-ls' },
        h('div', { class: 'lib-ls-row head' }, ['STATUS', 'SIZE', 'UPLOADED', 'VER', 'TYPE', 'HOST', 'CASE', 'NAME'].map((x) => h('span', {}, x))),
        ms.map((m) => h('div', { class: 'lib-ls-row' + (m.ready ? ' click' : ''), onclick: () => open(m) },
          statusEl(m), h('span', {}, m.size), h('span', {}, m.uploaded), h('span', {}, m.version), typeEl(m), h('span', {}, m.host),
          h('span', {}, m.caseNo), h('span', { class: 'lib-name' }, m.title, m.note ? h('span', { class: 'muted' }, '  # ' + m.note) : null, extras(m), errorEl(m)),
          h('span', { class: 'lib-actions' }, actions(m))))));
    },
    // Columns: case, then cpinfo, then details (Finder style)
    columns(box, ms) {
      const { groups, keys } = byCase(ms);
      if (S.caseSel !== '*' && !groups.has(S.caseSel)) S.caseSel = '*';
      const inCase = S.caseSel === '*' ? ms : groups.get(S.caseSel);
      const sel = inCase.find((m) => m.id === S.sel) || inCase[0];
      const trow = (on, label, cnt, fn, dbl) => h('div', { class: 'trow' + (on ? ' sel' : ''), onclick: fn, ondblclick: dbl },
        h('span', { class: 'lbl' }, label), cnt !== null ? h('span', { class: 'cnt' }, String(cnt)) : null, h('span', { class: 'tw' }, '›'));
      box.append(h('div', { class: 'row between lib-head' }, h('h1', {}, 'Library'), h('div', { class: 'row' }, usage, search)),
        dropZone('drop lib-col-drop', h('b', {}, 'Drop a cpinfo here'), ' or ', choose, nick, caseNo), progress,
        h('div', { class: 'lib-cols' },
          h('div', { class: 'col' }, h('div', { class: 'group' }, 'Cases'),
            trow(S.caseSel === '*', 'All cpinfos', ms.length, () => { S.caseSel = '*'; draw(); }),
            keys.map((k) => trow(S.caseSel === k, k, groups.get(k).length, () => { S.caseSel = k; S.sel = null; draw(); }))),
          h('div', { class: 'col' }, h('div', { class: 'group' }, 'cpinfos'), inCase.length
            ? inCase.map((m) => trow(sel && m.id === sel.id, m.title, null, () => { S.sel = m.id; draw(); }, () => open(m))) : empty()),
          h('div', { class: 'col lib-col-detail' }, sel ? [h('div', { class: 'lib-name' }, sel.title), h('div', {}, statusEl(sel)),
            sel.note ? h('p', { class: 'lib-note' }, sel.note) : null, errorEl(sel), factList(sel), extras(sel),
            h('div', { class: 'row lib-actions' }, actions(sel, true))] : h('div', { class: 'muted', style: { padding: '12px' } }, 'Pick a cpinfo.'))));
    },
  };
  const BY_THEME = { panes: 'table', studio: 'recent', cards: 'cards', workbench: 'split', report: 'register', console: 'listing', columns: 'columns' };

  const page = h('div', { class: 'page lib' });
  root.append(page, fileInput);
  function draw() {
    const layout = BY_THEME[document.documentElement.dataset.theme] || 'table';
    const keepFocus = document.activeElement === search;
    clear(page);
    page.dataset.layout = layout;
    usage.replaceChildren(usageText, retentionNote.textContent ? ' ' : '', retentionNote, ' ',
      h('button', { class: 'btn link small lib-actionlog', type: 'button', title: 'What the server did: uploads, added logs, indexing, deletes, and why something failed', onclick: showActionLog }, 'Action log'));
    if (storageProblems.length) {
      page.append(h('div', { class: 'lib-banner', role: 'alert' }, h('b', {}, 'Uploads will fail: the server cannot write its data folder.'),
        storageProblems.map((m) => h('div', { class: 'mono' }, m))));
    }
    LAYOUTS[layout](page, entries.map(model));
    if (keepFocus) { search.focus(); search.setSelectionRange(search.value.length, search.value.length); }
  }
  onTheme = () => draw();
  window.addEventListener('cpv-theme', onTheme);

  async function refresh() {
    try { entries = await api.entries(S.query); } catch (e) { toastError(e.message, e.debug); return; }
    api.usage().then((u) => { usageText.textContent = `${u.entries} cpinfos, ${fmtBytes(u.total_disk_bytes)} on disk`; }).catch(() => {});
    draw();
    const busy = entries.some((e) => e.status === 'indexing' || (e.status === 'ready' && e.search_status === 'building')
      || e.full_status === 'building');
    clearInterval(timer);
    timer = busy ? setInterval(refresh, 1500) : null;
  }

  async function edit(e) {
    const n = h('input', { class: 'field', value: e.nickname, 'aria-label': 'Nickname' });
    const c = h('input', { class: 'field', value: e.case_number, 'aria-label': 'Case number' });
    const note = h('textarea', { class: 'field', rows: '3', 'aria-label': 'Note' }, e.note);
    const ok = await dialog('Edit labels', h('div', { style: { display: 'grid', gap: '8px' } },
      h('label', {}, 'Nickname', n), h('label', {}, 'Case #', c), h('label', {}, 'Note', note)),
    [['Cancel', false], ['Save', true, 'primary']]);
    if (!ok) return;
    try { await api.patchEntry(e.id, { nickname: n.value, case_number: c.value, note: note.value }); } catch (err) { toastError(err.message, err.debug); }
    refresh();
  }

  async function buildFull(e) {
    const ok = await dialog('Build a full index?', h('div', { class: 'lib-full-about' },
      h('p', {}, FULL_ABOUT),
      fullSpeedTable(),
      h('p', {}, h('b', {}, 'It takes much more disk. '), 'It adds roughly a sixth to a quarter of the uncompressed cpinfo (40 MB '
        + 'for a 230 MB one, so 500 to 750 MB for a 3 GB one), on top of the normal index. Build it only for a '
        + 'cpinfo you need to search this way, and remove it when you are done.'),
      h('p', { class: 'muted' }, 'It is built in the background; the cpinfo stays usable meanwhile. Deleting the cpinfo, or '
        + 'retention, removes it too.')),
    [['Cancel', false], ['Build full index', true, 'primary']]);
    if (!ok) return;
    try { await api.buildFullIndex(e.id); } catch (err) { toastError(err.message, err.debug); }
    refresh();
  }

  async function removeFull(e) {
    const ok = await dialog('Remove the full index?', h('p', {}, `This frees ${fmtBytes(e.full_bytes)}. Search keeps working `
      + 'with the normal index: word searches stay fast, "contains" and regex searches read the whole cpinfo again.'),
    [['Cancel', false], ['Remove full index', true, 'primary']]);
    if (!ok) return;
    try { await api.removeFullIndex(e.id); } catch (err) { toastError(err.message, err.debug); }
    refresh();
  }

  async function remove(e) {
    const ok = await dialog('Delete this cpinfo?', h('p', {}, `${e.nickname || e.filename} and its index will be removed from the server. Share links to it stop working.`),
      [['Cancel', false], ['Delete', true, 'primary']]);
    if (!ok) return;
    try { await api.deleteEntry(e.id); } catch (err) { toastError(err.message, err.debug); }
    refresh();
  }

  refresh();
}
