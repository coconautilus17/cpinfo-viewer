// CPView console view: CPView's own screen, as `cpview -t` shows it on the machine. The menus and screens come from
// the machine's cpview_conf.xml (or, without one, a screen per table); the rows show the cursor's level and the chain
// of first items below it down to a view, whose screen fills the window. Keys are CPView's: arrows move in the menus
// (Enter scrolls the screen, Esc goes back), - and + step a minute, Page Down and Page Up an hour, < and > go to the
// oldest and newest sample, t picks a time. The mouse works too: click an item, wheel the screen.
import { api } from './api.js';
import { h, clear, debounce } from './util.js';
import { wallParts, fromInput, toInput } from './timewin.js';

const p2 = (x) => String(x).padStart(2, '0');
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Charts or the console view: the browser's choice once made, else the console view in the Console theme. */
export const cpvViewOf = (pref, theme) => pref || (theme === 'console' ? 'console' : 'charts');

/** "YYYY-MM-DD HH:MM:SS" of t in the display zone. */
export function fmtMoment(t, tz) {
  if (t === null || t === undefined) return '';
  const w = wallParts(t, tz);
  return `${w.y}-${p2(w.mo)}-${p2(w.d)} ${p2(w.h)}:${p2(w.mi)}:${p2(w.s)}`;
}

/** CPView's own time stamp: 25Dec2026 12:49:05. */
export function fmtCpview(t, tz) {
  if (t === null || t === undefined) return '';
  const w = wallParts(t, tz);
  return `${p2(w.d)}${MON[w.mo - 1]}${w.y} ${p2(w.h)}:${p2(w.mi)}:${p2(w.s)}`;
}

/** The menu rows shown for a path (selected index per level): each level's items and its selected index, down the
 * chain of selected (or first) items to a view. */
export function chain(menus, path) {
  const rows = [];
  let items = menus;
  for (let l = 0; items && items.length; l++) {
    const sel = Math.min(Math.max(path[l] ?? 0, 0), items.length - 1);
    rows.push({ items, sel });
    items = items[sel].children;
  }
  return rows;
}

/** The view at the end of the chain (its key), or null. */
export function leafOf(menus, path) {
  const rows = chain(menus, path);
  const last = rows[rows.length - 1];
  return last ? last.items[last.sel].view ?? null : null;
}

/** CPVIEW.Network.Interfaces: the names down to the cursor's level. */
export function headerPath(menus, path, depth) {
  return ['CPVIEW', ...chain(menus, path).slice(0, depth + 1).map((r) => r.items[r.sel].name)].join('.');
}

/** One key in the menus: { path, depth, mode } -> the new one. In view mode the arrows scroll the screen (the
 * caller does that) and only Tab / Shift-Tab still move sideways. */
export function navigate(menus, nav, key) {
  const rows = chain(menus, nav.path);
  const path = rows.map((r) => r.sel);
  const mode = nav.mode || 'menu';
  let depth = Math.min(nav.depth, rows.length - 1);
  if (key === 'Enter') return { path, depth, mode: 'view' };
  if (key === 'Escape') return { path, depth, mode: 'menu' };
  if (key === 'Home') return { path: [0], depth: 0, mode: 'menu' };
  if (mode === 'view' && key !== 'Tab' && key !== 'ShiftTab') return nav;
  const side = key === 'Tab' ? 'ArrowRight' : key === 'ShiftTab' ? 'ArrowLeft' : key;
  const row = rows[depth];
  if (!row) return { path, depth: 0, mode };
  if (side === 'ArrowRight' || side === 'ArrowLeft') {
    const n = row.items.length;
    const sel = (row.sel + (side === 'ArrowRight' ? 1 : -1) + n) % n;
    return { path: [...path.slice(0, depth), sel], depth, mode };
  }
  if (side === 'ArrowDown' && row.items[row.sel].children) depth += 1;
  else if (side === 'ArrowUp' && depth > 0) depth -= 1;
  return { path, depth, mode };
}

/** The path (indices) of a list of item names, as far as they still exist. */
export function pathOf(menus, names) {
  const out = [];
  let items = menus;
  for (const n of names || []) {
    const i = (items || []).findIndex((x) => x.name === n);
    if (i < 0) break;
    out.push(i);
    items = items[i].children;
  }
  return out;
}

const NUM = /^-?[\d,.]+ ?(%|[KMGT]?B|[KMGT]b?|Mb)?$/;
const BLANK = new Set(['', '-', 'N/A']);

/** Columns that hold numbers (right aligned, as CPView prints them). */
export function numericColumns(columns, rows) {
  return columns.map((_, i) => {
    const vals = rows.map((r) => r[i]?.text ?? '').filter((v) => !BLANK.has(v));
    return vals.length > 0 && vals.every((v) => NUM.test(v));
  });
}

// opts: { entryId, source, full: [lo, hi], tz(), state (keeps .at, .cpvNav), onChange() }
export function consoleView(opts) {
  const { entryId, state } = opts;
  const at = h('input', { type: 'datetime-local', class: 'field mono', step: 1, 'aria-label': 'Moment (t)' });
  const slider = h('input', { type: 'range', class: 'cpv-moment-range', 'aria-label': 'Moment within the history', step: 60 });
  const when = h('span', { class: 'mono small muted' });
  const btn = (label, title, fn) => h('button', { class: 'btn small', type: 'button', title, 'aria-label': title, onclick: fn }, label);
  const bar = h('div', { class: 'cpv-moment' },
    h('div', { class: 'row' },
      btn('|<', 'Oldest sample (<)', () => go(opts.full[0])),
      btn('-1h', 'One hour earlier (Page Down)', () => by(-3600)), btn('-1m', 'One minute earlier (-)', () => by(-60)),
      at,
      btn('+1m', 'One minute later (+)', () => by(60)), btn('+1h', 'One hour later (Page Up)', () => by(3600)),
      btn('>|', 'Newest sample (>)', () => go(opts.full[1])), when),
    slider);
  const head = h('div', { class: 'cpvx-head' });
  const menuBox = h('div', { class: 'cpvx-menus' });
  const body = h('div', { class: 'cpvx-body' });
  const keys = h('div', { class: 'cpvx-keys small muted' },
    'Arrows: menus · Enter: scroll the screen, Esc: back to the menus · - +: one minute · Page Down, Page Up: one hour · < >: oldest, newest · t: pick a time');
  const screen = h('div', { class: 'cpvx', tabindex: '0', role: 'application', 'aria-label': 'CPView console' }, head, menuBox, body);
  const root = h('div', { class: 'cpv-console' }, bar, screen, keys);

  let menus = null, from = null, last = null, seq = 0;
  let nav = { path: [], depth: 0, mode: 'menu' };

  async function load() {
    clear(body).append(h('div', { class: 'empty' }, 'Loading CPView screens...'));
    try {
      const r = await api.cpviewScreens(entryId, opts.source);
      menus = r.menus; from = r.from;
    } catch (e) { clear(body).append(h('div', { class: 'empty' }, e.message)); return; }
    const saved = state.cpvNav;
    const path = pathOf(menus, saved?.names);
    nav = { path, depth: Math.max(0, Math.min(saved?.depth ?? 0, chain(menus, path).length - 1)), mode: 'menu' };
    go(state.at ?? opts.full[1]);
  }

  async function go(t, forward = 0) {
    if (!menus) return;
    const view = leafOf(menus, nav.path);
    if (!view) { draw(); body.append(h('div', { class: 'empty' }, 'No CPView screens for this database.')); return; }
    const n = ++seq;
    let r;
    try {
      r = await api.cpviewScreen(entryId, { source: opts.source, view, t: Math.round(t) });
      // a step forward that lands on the same sample (samples further apart than the step): take the next one
      if (forward > 0 && last && r.at !== null && r.at <= last.at && r.next !== null) r = await api.cpviewScreen(entryId, { source: opts.source, view, t: r.next });
    } catch (e) { if (n === seq) clear(body).append(h('div', { class: 'empty' }, e.message)); return; }
    if (n !== seq) return;
    last = r;
    if (r.at !== null && r.at !== undefined) state.at = r.at;
    state.cpvNav = { names: chain(menus, nav.path).map((x) => x.items[x.sel].name), depth: nav.depth };
    opts.onChange();
    draw();
  }
  const by = (d) => go((last?.at ?? state.at ?? opts.full[1]) + d, d);

  function drawMenus() {
    clear(menuBox);
    chain(menus, nav.path).forEach((row, l) => {
      menuBox.append(h('div', { class: 'cpvx-row' }, ...row.items.map((it, i) => h('button', {
        type: 'button', tabindex: '-1',
        class: 'cpvx-item' + (i === row.sel ? (l === nav.depth ? ' on' : ' sel') : ''),
        onclick: () => { nav = { path: [...nav.path.slice(0, l), i], depth: l, mode: 'menu' }; body.scrollTop = 0; go(state.at ?? opts.full[1]); screen.focus(); },
      }, it.name))));
    });
  }

  function draw() {
    const tz = opts.tz();
    const [lo, hi] = opts.full;
    slider.min = String(Math.floor(lo)); slider.max = String(Math.ceil(hi));
    const t = last?.at ?? state.at ?? hi;
    slider.value = String(Math.min(Math.max(t, lo), hi));
    at.value = t !== null ? `${toInput(t, tz)}:${p2(wallParts(t, tz).s)}` : '';
    when.textContent = last && last.at !== null ? (last.prev === null ? 'oldest sample' : last.next === null ? 'newest sample' : '') : '';
    clear(head).append(h('span', {}, menus ? headerPath(menus, nav.path, nav.depth) : 'CPVIEW'), h('span', {}, fmtCpview(last?.at, tz)));
    if (menus) drawMenus();
    screen.classList.toggle('viewing', nav.mode === 'view');
    clear(body);
    if (from === 'tables') body.append(h('div', { class: 'cpvx-note muted' }, 'No cpview_conf.xml came with this entry: each screen is one table of the database.'));
    for (const b of last?.blocks || []) {
      const blk = h('section', { class: 'cpvx-block' }, b.heading && b.heading.trim() ? h('div', { class: 'cpvx-h' }, b.heading.trim()) : null);
      const stats = b.items.filter((x) => x.kind === 'stat');
      if (stats.length) {
        blk.append(h('table', { class: 'cpvx-stats' }, h('tbody', {}, ...stats.map((s) =>
          h('tr', {}, h('td', {}, s.name), h('td', { class: 'num' + (s.hot ? ' hot' : '') }, s.epoch ? fmtMoment(s.epoch, tz) : s.value))))));
      }
      for (const it of b.items) {
        if (it.kind !== 'table') continue;
        const num = numericColumns(it.columns, it.rows);
        blk.append(h('div', { class: 'cpvx-tscroll' }, h('table', { class: 'cpvx-table' },
          h('thead', {}, h('tr', {}, ...it.columns.map((c, i) => h('th', { class: num[i] ? 'num' : '' }, c.trim())))),
          h('tbody', {}, ...it.rows.map((r) => h('tr', {}, ...r.map((c, i) =>
            h('td', { class: (num[i] ? 'num' : '') + (c.hot ? ' hot' : '') }, c.epoch ? fmtMoment(c.epoch, tz) : c.text))))))));
      }
      body.append(blk);
    }
  }

  slider.oninput = debounce(() => go(Number(slider.value)), 120);
  at.onchange = () => { const t = fromInput(at.value, opts.tz()); if (t !== null) go(t + (Number((at.value.split(':')[2]) || 0))); };
  screen.addEventListener('keydown', (e) => {
    if (!menus || e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key === 'Tab' && e.shiftKey ? 'ShiftTab' : e.key;
    if (k === '-' || k === '+' || k === '=') { e.preventDefault(); by(k === '-' ? -60 : 60); return; }
    if (k === 'PageDown' || k === 'PageUp') { e.preventDefault(); by(k === 'PageDown' ? -3600 : 3600); return; }
    if (k === '<' || k === '>') { e.preventDefault(); go(opts.full[k === '<' ? 0 : 1]); return; }
    if (k === 't') { e.preventDefault(); at.focus(); try { at.showPicker?.(); } catch { /* not allowed here */ } return; }
    if (nav.mode === 'view' && k.startsWith('Arrow')) {                          // view mode: arrows scroll the screen
      e.preventDefault();
      const v = k === 'ArrowDown' ? 40 : k === 'ArrowUp' ? -40 : 0, x = k === 'ArrowRight' ? 60 : k === 'ArrowLeft' ? -60 : 0;
      body.scrollBy({ top: v, left: x }); return;
    }
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Enter', 'Escape', 'Home', 'Tab', 'ShiftTab'].includes(k)) return;
    e.preventDefault();
    const before = leafOf(menus, nav.path);
    nav = navigate(menus, nav, k);
    if (leafOf(menus, nav.path) !== before) { body.scrollTop = 0; go(state.at ?? opts.full[1]); }
    else { state.cpvNav = { names: chain(menus, nav.path).map((x) => x.items[x.sel].name), depth: nav.depth }; opts.onChange(); draw(); }
  });

  load();
  return {
    el: root,
    refresh() { if (menus) go(state.at ?? opts.full[1]); },
    redraw() { draw(); },     // the zone changed
    focus() { screen.focus({ preventScroll: true }); },
  };
}
