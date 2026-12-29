// The mirror view's arithmetic: which line of one side belongs beside a line of the other, and what a double-click
// marks. Pure functions, tested in tests/js/mirror.test.mjs.

/** The line of the other side beside `line`. blocks: /api/mirror/diff's [[a from, a to, b from, b to]] (lines from 1,
 * `to` not included); side: the side `line` is on, 0 (a) or 1 (b). Inside a change it stays within the other part. */
export function beside(blocks, line, side) {
  const f = side * 2, o = 2 - f;
  let delta = 0;
  for (const b of blocks) {
    if (line < b[f]) break;
    if (line < b[f + 1]) return Math.min(b[o] + (line - b[f]), Math.max(b[o], b[o + 1] - 1));
    delta = b[o + 1] - b[f + 1];
  }
  return line + delta;
}

/** One side's changed lines, as [from, to]; a change with no lines on this side is [n, n]: something is missing before n. */
export const sideRanges = (blocks, side) => blocks.map((b) => [b[side * 2], b[side * 2 + 1]]);

/** The word at a character of a line: an address, id, path or name whole ("10.1.1.5", "vpc-0a1b", "/var/log"). */
export function tokenAt(text, at) {
  const ok = /[\w.:@/-]/;
  let a = at, b = at;
  while (a > 0 && ok.test(text[a - 1])) a -= 1;
  while (b < text.length && ok.test(text[b])) b += 1;
  return text.slice(a, b).replace(/^[.:@-]+|[.:/@-]+$/g, '');
}

/** What to follow by when two sections go side by side: logs by time, anything else by line. */
export const followFor = (name) => (/\.elg|messages|\.log(\.|$)|\/log\/|secure|dmesg/i.test(name || '') ? 'time' : 'line');
