// Which sections the Viewer shows in an MDS cpinfo that holds domain files (the MDS collection script, or
// cpinfo -c): everything (null), the MDS level (''), or one domain server's own files ('<server>').
// Pure functions, tested in tests/js/scope.test.mjs.
export const SME_ROOT = '/SmartEventCollectLogs/';

export function inScope(name, domain) {
  if (domain === null || domain === undefined) return true;
  const own = name.startsWith('/') && !name.startsWith(SME_ROOT);
  if (domain === '') return !(own && name.includes('/customers/'));
  return own && name.includes(`/customers/${domain}/`);
}

// The tree with only the sections keep(id) accepts, and the folders that still hold one. keep null: the tree itself.
export function pruneTree(nodes, keep) {
  if (!keep) return nodes;
  const out = [];
  for (const n of nodes) {
    const kids = pruneTree(n.children || [], keep);
    const self = n.id !== null && n.id !== undefined && keep(n.id);
    if (self || kids.length) out.push({ ...n, children: kids });
  }
  return out;
}

// "1-5,9-10,12": section ids as the search API's sections parameter, short enough for any scope.
export function idRanges(ids) {
  const s = [...new Set(ids)].sort((a, b) => a - b);
  const out = [];
  for (let i = 0; i < s.length; i++) {
    let j = i;
    while (j + 1 < s.length && s[j + 1] === s[j] + 1) j++;
    out.push(j > i ? `${s[i]}-${s[j]}` : `${s[i]}`);
    i = j;
  }
  return out.join(',');
}

// Which sections belong to a VSX box's part: everything (null), the box's own capture, VS0 (0), or one virtual
// system's capture (n), whose titles start "[VS n name] " and whose files "/vs/n/".
const PART = /^\[VS (\d+) |^\/vs\/(\d+)\//;
export function inPart(name, part) {
  if (part === null || part === undefined) return true;
  const m = PART.exec(name);
  const of = m ? Number(m[1] || m[2]) : 0;
  return of === part;
}
