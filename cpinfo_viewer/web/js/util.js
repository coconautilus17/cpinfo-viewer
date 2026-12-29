// DOM helpers. All data from cpinfo files goes in as text, never as HTML.
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'text') el.textContent = v;
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

// Append children, flattening arrays and skipping null/false (native append would print them as text).
export function put(el, ...kids) {
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

// Call every listener registered before this call. Iterates a copy: a listener that registers another one
// (a page re-rendering itself) would otherwise be visited by the same loop, forever.
export function emit(listeners, ...args) {
  for (const fn of [...listeners]) fn(...args);
}

export function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

export function fmtBytes(n) {
  if (!n) return '0 B';
  const u = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i ? n.toFixed(n < 10 ? 1 : 0) : n) + ' ' + u[i];
}

export function fmtDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

// Snippets from the server mark matches with \x02 ... \x03. Build text + <mark> nodes.
export function markedText(s) {
  const out = [];
  const parts = String(s).split(/(\x02[^\x03]*\x03)/);
  for (const p of parts) {
    if (p.startsWith('\x02')) out.push(h('mark', {}, p.slice(1, -1)));
    else if (p) out.push(document.createTextNode(p));
  }
  return out;
}

// Highlight every match of `re` in `text` as <mark> nodes.
export function highlight(text, re, marked) {      // marked: a second pattern, shown its own way outside re's matches
  if (!re) return marked ? highlight(text, marked).map((n) => { if (n.nodeType === 1) n.className = 'mk'; return n; }) : [document.createTextNode(text)];
  if (marked) return highlight(text, re).flatMap((n) => (n.nodeType === 1 ? [n] : highlight(n.data, null, marked)));
  const out = [];
  let last = 0;
  re.lastIndex = 0;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m[0] === '') { re.lastIndex++; continue; }
    if (m.index > last) out.push(document.createTextNode(text.slice(last, m.index)));
    out.push(h('mark', {}, m[0]));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(document.createTextNode(text.slice(last)));
  return out;
}

// A search regex (Python syntax) as a browser RegExp, for highlighting and matching file names. A leading (?i)
// becomes the i flag; a pattern the browser cannot read gives null (the server still answers the search).
export function jsRegex(q, flags = '') {
  let src = String(q || '');
  if (src.startsWith('(?i)')) { src = src.slice(4); flags += 'i'; }
  try { return new RegExp(src, flags); } catch { return null; }
}

export function queryRegex(q, mode) {
  q = (q || '').trim();
  if (!q) return null;
  if (mode === 'regex') return jsRegex(q, 'g');
  const esc = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  if (mode === 'contains') return new RegExp(esc, 'gi');
  return new RegExp('(?<![\\w])' + esc.split(/\s+/).join('\\s+') + '(?![\\w])', 'gi');
}

// action: optional [label, fn], a button in the toast (Undo); the toast then stays 10 s unless ms says otherwise
export function toast(msg, ms, action) {
  for (const old of document.querySelectorAll('.toast.has-action')) if (action) old.remove();   // one Undo at a time
  const t = h('div', { class: 'toast' + (action ? ' has-action' : ''), role: 'status' }, msg,
    action ? h('button', { class: 'btn small toast-action', type: 'button', onclick: () => { t.remove(); action[1](); } }, action[0]) : null);
  document.body.append(t);
  setTimeout(() => t.remove(), ms || (action ? 10000 : 2200));
}

// An error stays until it can be read: 12 s, paused while the pointer is on it, with a close button and, when the
// server sent a traceback (debug mode), Details. Several stack instead of covering each other.
export const ERROR_MS = 12000;
export function toastError(msg, detail) {
  let stack = document.querySelector('.toast-stack');
  if (!stack) { stack = h('div', { class: 'toast-stack' }); document.body.append(stack); }
  let timer = 0;
  const done = () => { clearTimeout(timer); t.remove(); if (!stack.children.length) stack.remove(); };
  const arm = (ms) => { clearTimeout(timer); timer = setTimeout(done, ms); };
  const t = h('div', { class: 'toast error', role: 'alert' },
    h('span', { class: 'toast-msg' }, msg),
    detail ? h('button', { class: 'btn small toast-action', type: 'button',
      onclick: () => { done(); dialog('Error details', h('pre', { class: 'error-detail' }, detail), [['Close', null]]); } }, 'Details') : null,
    h('button', { class: 'btn small toast-close', type: 'button', 'aria-label': 'Dismiss', title: 'Dismiss', onclick: done }, '\u00d7'));
  t.addEventListener('mouseenter', () => clearTimeout(timer));
  t.addEventListener('mouseleave', () => arm(4000));
  stack.append(t);
  arm(ERROR_MS);
  return t;
}

export function dialog(title, body, buttons) {
  return new Promise((resolve) => {
    const back = h('div', { class: 'dlg-back' });
    const close = (v) => { back.remove(); resolve(v); };
    const box = h('div', { class: 'dlg', role: 'dialog', 'aria-label': title },
      h('h2', {}, title), body,
      h('div', { class: 'row', style: { justifyContent: 'flex-end' } },
        buttons.map(([label, value, cls]) => h('button', { class: 'btn ' + (cls || ''), type: 'button', onclick: () => close(value) }, label))));
    back.addEventListener('click', (e) => { if (e.target === back) close(null); });
    back.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(null); });
    back.append(box);
    document.body.append(back);
    (box.querySelector('input, textarea, button.primary') || box.querySelector('button'))?.focus();
  });
}

export const prefs = {
  get() { try { return JSON.parse(localStorage.getItem('cpv.prefs') || '{}'); } catch { return {}; } },
  set(patch) { const p = { ...prefs.get(), ...patch }; try { localStorage.setItem('cpv.prefs', JSON.stringify(p)); } catch {} return p; },
};
