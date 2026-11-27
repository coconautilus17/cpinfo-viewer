// Which series of a split chart to show: "0-3, 7" (cores), "eth*, mgmt" (names), "!2" (all but).
// Numbers and ranges match ids that are, or end in, that number ("3" or "CPU 3"). Names match exactly,
// case-insensitively; a trailing * matches a prefix. Empty text shows everything.
export function idFilter(text) {
  const include = [], exclude = [];
  for (let part of String(text || '').split(',')) {
    part = part.trim();
    if (!part) continue;
    const neg = part.startsWith('!');
    if (neg) part = part.slice(1).trim();
    const r = part.match(/^(\d+)\s*-\s*(\d+)$/);
    let test;
    if (r) {
      const [a, b] = [Number(r[1]), Number(r[2])].sort((x, y) => x - y);
      test = (id) => { const n = numOf(id); return n !== null && n >= a && n <= b; };
    } else if (/^\d+$/.test(part)) {
      test = (id) => numOf(id) === Number(part);
    } else if (part.endsWith('*')) {
      const p = part.slice(0, -1).toLowerCase();
      test = (id) => String(id).toLowerCase().startsWith(p);
    } else {
      test = (id) => String(id).toLowerCase() === part.toLowerCase();
    }
    (neg ? exclude : include).push(test);
  }
  return (id) => (!include.length || include.some((t) => t(id))) && !exclude.some((t) => t(id));
}

function numOf(id) {
  const m = String(id).match(/(\d+)\s*$/);
  return m ? Number(m[1]) : null;
}
