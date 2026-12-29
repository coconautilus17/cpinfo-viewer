// All case files: several entries of one case open together. Each keeps its own index on the server; here their
// sections share one id space. A section of machine m has the id m * GAP + its own id, so the first machine's ids (and
// a single open entry's) are unchanged. Pure functions, tested in tests/js/casefiles.test.mjs.
const GAP = 1e8;

export const gid = (m, sid) => m * GAP + sid;
export const split = (id) => [Math.floor(id / GAP), id % GAP];

export function offsetTree(nodes, m) {
  return nodes.map((n) => ({ ...n, id: n.id === null || n.id === undefined ? n.id : gid(m, n.id), children: offsetTree(n.children || [], m) }));
}

/** "Thu Dec 24 19:52:08 IST 2026" or "2026-12-24 20:32:40" -> "Dec 24 19:52" / "2026-12-24 20:32". */
export function shortDate(d) {
  const m = /^\w{3} (\w{3}) +(\d+) (\d\d:\d\d)/.exec(d || '') || /^(\d{4}-\d\d-\d\d)()[ T](\d\d:\d\d)/.exec(d || '');
  return m ? [m[1], m[2], m[3]].filter(Boolean).join(' ') : d || '';
}

/** What to call each machine: its hostname (else its name), with the date when two share one, then a number. */
export function machineLabels(entries) {
  const base = entries.map((e) => e.hostname || e.name);
  const many = (list, x) => list.filter((y) => y === x).length > 1;
  const dated = base.map((b, i) => (many(base, b) && entries[i].date ? `${b} ${entries[i].date}` : b));
  const seen = new Map();
  return dated.map((d) => {
    const n = (seen.get(d) || 0) + 1;
    seen.set(d, n);
    return n > 1 ? `${d} (${n})` : d;
  });
}

export function prefixKeys(nodes, p) {
  return nodes.map((n) => ({ ...n, key: p + n.key, children: n.children ? prefixKeys(n.children, p) : undefined }));
}

/** The section of `to` that is the same file (by path) or the same command (by name, under the same parent) as
 * section id of `from`; null when there is none. machine: look only in that machine of a merged case. */
export function matchSection(from, id, to, machine = null) {
  const key = (nodes, n) => {
    if (n.path) return n.path;
    const p = n.parent !== null && n.parent !== undefined ? nodes.get(n.parent) : null;
    return `${p ? p.path || p.name : ''}\n${n.name}`;
  };
  const n = from.get(id);
  if (!n) return null;
  const want = key(from, n);
  for (const [k, x] of to) if ((machine === null || split(k)[0] === machine) && key(to, x) === want) return k;
  return null;
}
