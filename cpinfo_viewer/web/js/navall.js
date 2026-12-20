// "All sections" as the navigator shows it: by topic (General Info first, the same topic folders the categories use,
// the added logs, the embedded files), or in the cpinfo's own order. Files open onto files (folders.js bundle).
// Node: { label, title?, sid?, key, children?, count? }, the model the list and the Columns theme both draw.
import { bundle } from './folders.js';
import { groupTopics } from './topics.js';

const LONG = 44;
const SOURCE = /^Source \d+:/;

/** A section's name for the tree: a long command line keeps the command and its first argument. */
export function shortLabel(name) {
  if (!name) return '(untitled section)';
  if (name.length <= LONG || !/\s--?\w/.test(name)) return name;
  const words = name.split(/\s+/);
  const short = words.slice(0, 2).join(' ');
  return (short.length > LONG ? short.slice(0, LONG) : short) + ' …';
}

const leafCount = (n) => (n.sid !== undefined ? 1 : 0) + (n.children || []).reduce((a, c) => a + leafCount(c), 0);

/** A folder from folders.js bundle(): its subfolders, then its files. A folder with one file and nothing else is
 * that file, labelled with the folder's path, so it takes no extra click. */
export function folderModel(f, keyPrefix, fileLabel = (x) => x.name) {
  if (!f.folders.length && f.files.length === 1 && !f.name.startsWith('*')) {
    const x = f.files[0];
    return { label: f.name + '/' + fileLabel(x), title: x.label, sid: x.id, key: 's' + x.id };
  }
  return { label: f.name + '/', title: f.path, key: `${keyPrefix}:${f.path}`, count: f.count,
    children: [...f.folders.map((x) => folderModel(x, keyPrefix, fileLabel)),
      ...f.files.map((x) => ({ label: fileLabel(x), title: x.label, sid: x.id, key: 's' + x.id }))] };
}

function section(n) {
  const kids = (n.children || []).filter((c) => c.kind !== 'folder').map(section);
  return { label: shortLabel(n.name), title: n.name, sid: n.id, key: 'n' + n.id, children: kids.length ? kids : undefined };
}

function files(folder) {
  const out = [];
  const walk = (n) => {
    if (n.kind === 'file' && n.id !== null) out.push({ id: n.id, label: n.path || '/' + n.name });
    for (const c of n.children || []) walk(c);
  };
  walk(folder);
  const b = bundle(out);
  const children = [...b.folders.map((f) => folderModel(f, 'af')),
    ...b.plain.map((x) => ({ label: x.label, sid: x.id, key: 's' + x.id }))];
  return { label: folder.name, key: 'a:' + folder.name, children, count: out.length };
}

const group = (label, key, children) => {
  const node = { label, key, children };
  node.count = leafCount(node);
  return node;
};

/** The All sections tree. mode: 'topics' or 'cpinfo'. tree: the /api/tree nodes (already pruned to the scope). */
export function allSections(tree, mode = 'topics') {
  const top = tree.map((n) => (n.kind === 'folder' ? files(n) : section(n)));
  if (mode === 'cpinfo') return top;
  const out = [];
  const plain = [];
  const sources = [];
  const folders = [];
  tree.forEach((n, i) => {
    const m = top[i];
    if (n.kind === 'folder') folders.push(m);
    else if (SOURCE.test(n.name)) sources.push(m);
    else if (n.name === 'General Info' && !out.length) out.push(m);
    else plain.push({ id: n.id, label: n.name || '', m });
  });
  const t = groupTopics(plain);
  for (const g of t.groups) {
    out.push(group(g.name, 'ta:' + g.name, [...g.items.map((it) => it.m),
      ...g.subs.map((sub) => group(sub.name, `ta:${g.name}:${sub.name}`, sub.items.map((it) => it.m)))]));
  }
  if (t.groups.length && t.rest.length) out.push(group('Other', 'ta:__other', t.rest.map((it) => it.m)));
  else out.push(...t.rest.map((it) => it.m));
  if (sources.length) out.push(group('Logs added', 'ta:__sources', sources));
  out.push(...folders);
  return out;
}
