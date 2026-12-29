import { api } from './api.js';
import { watch as watchMotion } from './motion.js';
import { prefs, toast, toastError, emit } from './util.js';
import * as library from './library.js';
import * as viewer from './viewer.js';
import * as categories from './categories.js';
import * as howto from './howto.js';
import * as apidoc from './apidoc.js';
import * as dev from './dev.js';
import { watchIncidents } from './incidents.js';
import { mountOwl, wink, spin } from './owl.js';

const SCHEMES = [['paper', 'Paper'], ['cobalt', 'Cobalt'], ['classic', 'Classic'], ['phosphor', 'Phosphor'],
  ['blueprint', 'Blueprint'], ['swiss', 'Swiss'], ['solar', 'Solar'], ['graphite', 'Graphite']];
// Themes change structure and visual language only; every theme has the same functions.
const THEMES = [['panes', 'Panes', true], ['studio', 'Studio', true], ['cards', 'Cards', true],
  ['workbench', 'Workbench', true], ['report', 'Report', true], ['console', 'Console', true], ['columns', 'Columns', true]];

const root = document.documentElement;
const app = document.getElementById('app');
let current = null;
let devOn = false;          // the server runs with CPV_DEV_PAGE=1 (from /api/health)

export const ctx = {
  get profile() { return prefs.get().profile || 'global'; },   // the shared, shipped profile
  set profile(v) { prefs.set({ profile: v }); },
  onProfileChange: new Set(),
  setEntryLabel(text) { document.getElementById('entry-label').textContent = text || ''; },
  setStatus(text) { document.getElementById('statusbar').textContent = text || ''; },
  shareButton: document.getElementById('share-btn'),
};

function setupPrefs() {
  const p = prefs.get();
  const scheme = document.getElementById('pref-scheme');
  for (const [v, l] of SCHEMES) scheme.append(new Option(l, v, false, v === (p.scheme || 'paper')));
  scheme.onchange = () => { root.dataset.scheme = scheme.value; prefs.set({ scheme: scheme.value }); };
  const theme = document.getElementById('pref-theme');
  for (const [v, l, ok] of THEMES) { const o = new Option(l, v, false, v === (p.theme || 'panes')); o.disabled = !ok; theme.append(o); }
  theme.onchange = () => {
    root.dataset.theme = theme.value;
    document.getElementById('theme-css').setAttribute('href', `/themes/${theme.value}.css`);
    prefs.set({ theme: theme.value });
    window.dispatchEvent(new CustomEvent('cpv-theme', { detail: theme.value }));
  };
  const mode = document.getElementById('pref-mode');
  const showMode = () => { mode.textContent = root.dataset.mode === 'night' ? 'Night' : 'Day'; };
  mode.onclick = () => { root.dataset.mode = root.dataset.mode === 'night' ? 'day' : 'night'; prefs.set({ mode: root.dataset.mode }); showMode(); };
  showMode();
  document.getElementById('pref-profile').onchange = (e) => {
    ctx.profile = e.target.value;
    emit(ctx.onProfileChange, ctx.profile);
  };
}

export async function refreshProfiles(select) {
  const sel = document.getElementById('pref-profile');
  const list = await api.profiles();
  const want = select || ctx.profile;
  sel.textContent = '';
  const label = (p) => (p.shared ? `${p.name} (shared)` : p.name === 'default' ? 'default (built-in, read-only)' : p.readonly ? `${p.name} (read-only)` : p.name);
  for (const p of list) sel.append(new Option(label(p), p.name));
  sel.value = list.some((p) => p.name === want) ? want : 'global';
  ctx.profile = sel.value;
  return list;
}

function route() {
  const before = current;
  if (current && current.destroy) current.destroy();
  app.textContent = '';
  ctx.setEntryLabel('');
  ctx.setStatus('');
  ctx.shareButton.classList.add('hidden');
  ctx.onProfileChange.clear();
  const share = location.pathname.match(/^\/s\/([a-z0-9]+)$/i);
  if (share) return openShare(share[1]);
  const hash = location.hash || '#/library';
  const [, page, arg, tail] = hash.match(/^#\/([a-z]+)\/?([^/]*)\/?(.*)/) || [, 'library', '', ''];
  for (const a of document.querySelectorAll('[data-nav]')) a.classList.toggle('on', a.dataset.nav === (page === 'entry' ? 'viewer' : page));
  if (page === 'entry' || page === 'viewer') {
    const id = page === 'entry' ? arg : prefs.get().lastEntry;
    if (!id) { location.hash = '#/library'; return; }
    current = viewer;
    if (before !== viewer) wink();       // the owl winks as the Viewer opens
    viewer.render(app, ctx, id, null, { all: tail === 'all' });   // #/entry/<id>/all: every entry of its case
  } else if (page === 'categories') {
    current = categories;
    categories.render(app, ctx);
  } else if (page === 'howto') {
    current = howto;
    howto.render(app, ctx, arg);
  } else if (page === 'api') {
    current = apidoc;
    apidoc.render(app, ctx);
  } else if (page === 'dev' && devOn) {
    current = dev;
    dev.render(app, ctx);
  } else {
    current = library;
    library.render(app, ctx);
  }
}

async function openShare(code) {
  try {
    const sh = await api.share(code);
    if (!sh.entry_exists) { app.textContent = 'This shared cpinfo was deleted from the library.'; return; }
    history.replaceState(null, '', '/#/entry/' + sh.entry + (sh.state && sh.state.case ? '/all' : ''));
    current = viewer;
    for (const a of document.querySelectorAll('[data-nav]')) a.classList.toggle('on', a.dataset.nav === 'viewer');
    viewer.render(app, ctx, sh.entry, sh.state);
  } catch (e) {
    toastError(e.message, e.debug);
    location.hash = '#/library';
  }
}

setupPrefs();
// Settle the profile first: a browser may remember one that was renamed or deleted (it falls back to global),
// and every page loads rules for ctx.profile.
try { await refreshProfiles(); } catch { /* server unreachable: the page shows its own error */ }
watchMotion(app);
mountOwl(document.querySelector('.brand .owl'));
// The owl (and the name) spin and go to the Library; no reload of the Library when it is already showing
document.querySelector('.brand').addEventListener('click', (e) => {
  e.preventDefault();
  spin();
  if (location.pathname !== '/') location.href = '/#/library';          // a shared view's /s/<code> page
  else if (current !== library) location.hash = '#/library';
});
api.health().then((h) => {
  const v = document.getElementById('app-ver');
  if (v && h.version) v.textContent = `v${h.version} · © Tamir Balva`;
  if (h.dev) {
    devOn = true;
    document.querySelector('header .nav').append(Object.assign(document.createElement('a'), { href: '#/dev', textContent: 'Dev' }));
    document.querySelector('header .nav a[href="#/dev"]').dataset.nav = 'dev';
    dev.startHeartbeat();
    if (location.hash.startsWith('#/dev')) route();
  }
}).catch(() => {});
window.addEventListener('hashchange', route);
route();
watchIncidents();
