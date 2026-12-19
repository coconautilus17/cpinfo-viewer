// "Decode" a heading: its characters scramble and resolve left to right, like a terminal redrawing.
// Adapted from ThreeUI's article-heading decode (https://github.com/MengTo/threeui, MIT, see vendor/README.md).
// Used by the Console theme only. Text nodes are restored exactly at the end; reduced motion skips it.
const POOL = '#%&@$/\\<>*+=~ABCDEFGHKMNPRSTUVWXYZ0123456789';
const running = new WeakMap();

const pick = () => POOL[(Math.random() * POOL.length) | 0];

export function decode(el, { duration = 420, scramble = 4, keep = 0.2 } = {}) {
  if (!el || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  cancelAnimationFrame(running.get(el));
  const nodes = [];
  const walk = (n) => {
    for (const c of n.childNodes) {
      if (c.nodeType === 3 && c.textContent.trim()) nodes.push({ node: c, text: c.textContent });
      else if (c.nodeType === 1) walk(c);
    }
  };
  walk(el);
  const total = nodes.reduce((s, x) => s + x.text.length, 0);
  if (!total) return;
  const start = performance.now();
  const frame = (now) => {
    const p = Math.min(1, (now - start) / duration);
    let budget = Math.floor((1 - (1 - p) ** 2) * total);
    for (const { node, text } of nodes) {
      const shown = Math.max(0, Math.min(budget, text.length));
      budget -= shown;
      if (shown >= text.length) { if (node.textContent !== text) node.textContent = text; continue; }
      let out = text.slice(0, shown);
      for (let i = shown; i < Math.min(text.length, shown + scramble); i++) out += text[i] === ' ' || Math.random() < keep ? text[i] : pick();
      out += text.slice(shown + scramble).replace(/\S/g, (ch) => (Math.random() < 0.08 ? pick() : ch));
      node.textContent = out;
    }
    if (p < 1) running.set(el, requestAnimationFrame(frame));
    else for (const { node, text } of nodes) node.textContent = text;
  };
  running.set(el, requestAnimationFrame(frame));
}
