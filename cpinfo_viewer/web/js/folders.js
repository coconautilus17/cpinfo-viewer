import { jsRegex } from './util.js';

// Custom-category folder slots: ticked customs first (tick order), then unticked ones in profile
// order, up to `slots`. Everything else goes to the "More categories" dropdown.
export const CUSTOM_FOLDER_SLOTS = 5;

export function folderLayout(customs, ticked, slots = CUSTOM_FOLDER_SLOTS) {
  const tickedCustom = ticked.filter((t) => customs.includes(t));
  const folders = tickedCustom.slice(0, slots);
  for (const c of customs) {
    if (folders.length >= slots) break;
    if (!ticked.includes(c)) folders.push(c);
  }
  const overflow = customs.filter((c) => !folders.includes(c));
  return { folders, overflow };
}

export const EXT_GROUP_MIN_FILES = 40;   // a folder with more loose files than this is split by file type
const EXT_GROUP_MIN_SIZE = 5;               // an extension needs this many files to get its own group

// Group file sections (absolute paths) into a folder tree; chains of single-child folders are merged
// ("CPsuite-R82/fw1"). Non-path sections come back in `plain`, in their original order.
export function bundle(items) {
  const plain = [];
  const root = { name: '', path: '', dirs: new Map(), files: [] };
  for (const it of items) {
    if (!it.label || it.label[0] !== '/') { plain.push(it); continue; }
    const parts = it.label.split('/').filter(Boolean);
    let node = root;
    for (const p of parts.slice(0, -1)) {
      if (!node.dirs.has(p)) node.dirs.set(p, { name: p, path: node.path + '/' + p, dirs: new Map(), files: [] });
      node = node.dirs.get(p);
    }
    node.files.push({ ...it, name: parts[parts.length - 1] || it.label });
  }
  // A folder that holds no files of its own gets no row: its subfolders come up in its place with the joined path,
  // so every folder row has files in it and the first expansion already shows some (chains and branches alike).
  const byName = (a, b) => a.name.localeCompare(b.name);
  const lift = (node, prefix) => {
    const name = prefix + node.name;
    if (node.files.length === 0) return [...node.dirs.values()].sort(byName).flatMap((d) => lift(d, name + '/'));
    const folders = [...node.dirs.values()].sort(byName).flatMap((d) => lift(d, ''));
    let files = node.files.slice().sort(byName);
    if (files.length > EXT_GROUP_MIN_FILES) {
      const byExt = new Map();
      for (const f of files) {
        const m = f.name.match(/(\.[^.]+)$/);
        const ext = m ? m[1] : '';
        if (!byExt.has(ext)) byExt.set(ext, []);
        byExt.get(ext).push(f);
      }
      const groups = [...byExt.entries()].filter(([ext, fs]) => ext && fs.length >= EXT_GROUP_MIN_SIZE)
        .sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
      for (const [ext, fs] of groups) folders.push({ name: '*' + ext, path: node.path + '/*' + ext, folders: [], files: fs, count: fs.length });
      const grouped = new Set(groups.flatMap(([, fs]) => fs));
      files = files.filter((f) => !grouped.has(f));
    }
    const count = files.length + folders.reduce((n, f) => n + f.count, 0);
    return [{ name, path: node.path, folders, files, count }];
  };
  const folders = [...root.dirs.values()].sort(byName).flatMap((d) => lift(d, '/'));
  return { plain, folders };
}

// Columns theme: what the browse columns show after a category is ticked or unticked.
// Ticked categories are a filter: their sections are shown together under the 'ticked' entry.
// `ticked` is the list AFTER the change.
export function colPathAfterTick(path, ticked, name) {
  if (ticked.length && (ticked.includes(name) || path[0] === 'ticked')) return ['ticked'];
  if (path[0] === 'ticked') return [];
  return path;
}

// Search results in two groups: command-output sections, and embedded files that contain the match.
// Each group lists [section id, its hits] in order of first appearance.
// Search results, part 1: files whose NAME matches. `names` is [[id, name-or-path], ...]. Same rules as the
// content search: "word" = whole word (letters/digits bound it, so "cpm" matches cpm.conf and CPM_LOG but not
// cpmstatus), "contains" = substring; case-insensitive; every term must match; "quoted phrase" is one term;
// AND/OR/NOT are ignored; a trailing * is a prefix; "regex" = one pattern on the path. `scope` (a Set of ids) limits it to ticked categories.
export function nameMatches(names, q, mode, scope = null) {
  if (mode === 'regex') {                // one pattern on the name as it is, case-sensitive unless (?i)
    const re = String(q || '').trim() ? jsRegex(String(q).trim()) : null;
    return re ? names.filter(([id, name]) => (!scope || scope.has(id)) && re.test(String(name))).map(([id]) => id) : [];
  }
  const terms = [];
  for (const m of String(q || '').matchAll(/"([^"]+)"|(\S+)/g)) {
    const t = (m[1] ?? m[2]).trim();
    if (t && !(m[2] && /^(AND|OR|NOT)$/.test(t))) terms.push(t.toLowerCase());
  }
  if (!terms.length) return [];
  const esc = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const tests = terms.map((t) => {
    if (mode === 'contains') return (n) => n.includes(t.replace(/\*$/, ''));
    const prefix = t.endsWith('*');
    const re = new RegExp(`(?<![a-z0-9])${esc(prefix ? t.slice(0, -1) : t)}${prefix ? '' : '(?![a-z0-9])'}`);
    return (n) => re.test(n);
  });
  const out = [];
  for (const [id, name] of names) {
    if (scope && !scope.has(id)) continue;
    const n = String(name).toLowerCase();
    if (tests.every((t) => t(n))) out.push(id);
  }
  return out;
}

// Search results, part 2: files whose CONTENT has the match, as [[id, hits], ...] in ranked order.
export function contentGroups(hits) {
  const m = new Map();
  for (const x of hits) {
    if (!m.has(x.section_id)) m.set(x.section_id, []);
    m.get(x.section_id).push(x);
  }
  return [...m];
}
