import { api } from './api.js';
import { h, highlight } from './util.js';
import { tokenAt } from './mirror.js';

const ROW = 21;          // px, matches --row
const CHUNK = 1000;      // lines per fetch
const OVERSCAN = 60;     // rows above/below the viewport
const MAX_CHUNKS = 40;   // keep at most this many chunks in memory

// Virtualized, read-only view of one section. Line numbers follow DiagnosticsView (1 = opening marker).
export class TextView {
  constructor(container, { entryId, sid, total, highlightRange, onHighlight, onMark }) {
    this.entryId = entryId; this.sid = sid; this.total = total;
    this.chunks = new Map(); this.pending = new Map();
    this.findRe = null; this.current = null;
    this.hl = highlightRange || null; this.anchor = null;
    this.onHighlight = onHighlight || (() => {});
    this.markRe = null; this.diff = null; this.level = null;       // the marked word; changed lines; the line level with the other side
    this.el = h('div', { class: 'tv', tabindex: '0' });
    this.inner = h('div', { class: 'tv-inner', style: { height: total * ROW + 'px' } });
    this.el.append(this.inner);
    container.append(this.el);
    this.el.addEventListener('scroll', () => this.paint());
    if (onMark) this.el.addEventListener('dblclick', (e) => { const at = this.charAt(e); if (at) onMark(tokenAt(...at)); });
    this.ro = new ResizeObserver(() => this.paint());
    this.ro.observe(this.el);
    this.paint();
  }

  destroy() { this.ro.disconnect(); this.el.remove(); }

  topLine() { return Math.floor(this.el.scrollTop / ROW) + 1; }

  scrollToLine(n, center = true) {
    const y = (n - 1) * ROW - (center ? this.el.clientHeight / 2 - ROW : 0);
    this.el.scrollTop = Math.max(0, y);
    this.paint();
  }

  setFind(re, current) { this.findRe = re; this.current = current || null; this.paint(true); }

  // The line's text and the character a double-click landed on
  charAt(e) {
    const text = e.target.closest('.tv-text');
    const sel = getSelection();
    if (!text || !sel.anchorNode || !text.contains(sel.anchorNode)) return null;
    const r = document.createRange();
    r.setStart(text, 0);
    r.setEnd(sel.anchorNode, sel.anchorOffset);
    return [text.textContent, r.toString().length];
  }

  setMark(re) { this.markRe = re; this.paint(true); }

  /** ranges: [[from, to]] changed lines (to not included; [n, n]: lines missing before n), or null */
  setDiff(ranges) { this.diff = ranges; this.paint(true); }

  setLevel(n) { if (this.level !== n) { this.level = n; this.paint(true); } }

  diffClass(n) {
    if (!this.diff) return '';
    let lo = 0, hi = this.diff.length;                    // the first change that ends after line n
    while (lo < hi) { const mid = (lo + hi) >> 1; if (this.diff[mid][1] > n || (this.diff[mid][0] === n && this.diff[mid][1] === n)) hi = mid; else lo = mid + 1; }
    const d = this.diff[lo];
    return !d || d[0] > n ? '' : d[0] === d[1] ? ' gap' : ' df';
  }

  setHighlight(range) { this.hl = range; this.paint(true); }

  chunk(i) {
    if (this.chunks.has(i)) return this.chunks.get(i);
    if (!this.pending.has(i)) {
      const p = api.lines(this.entryId, this.sid, i * CHUNK + 1, CHUNK).then((r) => {
        this.chunks.set(i, r.lines);
        this.pending.delete(i);
        if (this.chunks.size > MAX_CHUNKS) {
          const keep = Math.floor(this.topLine() / CHUNK);
          for (const k of [...this.chunks.keys()]) if (Math.abs(k - keep) > MAX_CHUNKS / 2) this.chunks.delete(k);
        }
        this.paint(true);
      }).catch(() => this.pending.delete(i));
      this.pending.set(i, p);
    }
    return null;
  }

  line(n) {
    const c = this.chunk(Math.floor((n - 1) / CHUNK));
    return c ? (c[(n - 1) % CHUNK] ?? '') : null;
  }

  paint(force = false) {
    const first = Math.max(1, this.topLine() - OVERSCAN);
    const last = Math.min(this.total, this.topLine() + Math.ceil(this.el.clientHeight / ROW) + OVERSCAN);
    if (!force && this.painted && this.painted[0] === first && this.painted[1] === last) return;
    this.painted = [first, last];
    const frag = document.createDocumentFragment();
    for (let n = first; n <= last; n++) {
      const text = this.line(n);
      const inHl = this.hl && n >= this.hl[0] && n <= this.hl[1];
      const num = h('span', { class: 'n', title: 'Click to highlight, Shift+click to extend' }, String(n));
      num.addEventListener('click', (e) => this.clickLine(n, e.shiftKey));
      const row = h('div', { class: 'tv-row' + (inHl ? ' hl' : '') + (n === this.current ? ' cur' : '') + (n === this.level ? ' lvl' : '') + this.diffClass(n), style: { top: (n - 1) * ROW + 'px' } },
        num, h('span', { class: 'tv-text' }, text === null ? '' : highlight(text, this.findRe, this.markRe)));
      frag.append(row);
    }
    this.inner.replaceChildren(frag);
  }

  clickLine(n, extend) {
    if (extend && this.anchor) this.hl = [Math.min(this.anchor, n), Math.max(this.anchor, n)];
    else if (this.hl && this.hl[0] === n && this.hl[1] === n) { this.hl = null; this.anchor = null; }
    else { this.hl = [n, n]; this.anchor = n; }
    this.onHighlight(this.hl);
    this.paint(true);
  }
}
