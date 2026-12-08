// Watchdog pop-up: when the server hung or crashed and was restarted automatically, say so once in each browser.
import { api } from './api.js';
import { h, dialog } from './util.js';

const KEY = 'cpv.incidents.seen';
const SHOW_FOR_MS = 24 * 3600 * 1000;    // older incidents are only in watchdog.log
const POLL_MS = 30 * 1000;

function seen() { try { return new Set(JSON.parse(localStorage.getItem(KEY) || '[]')); } catch { return new Set(); } }
function remember(ids) { try { localStorage.setItem(KEY, JSON.stringify([...ids].slice(-100))); } catch {} }

const decode = (s) => { try { return decodeURIComponent(s); } catch { return s; } };
const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const day = (iso) => new Date(iso).toLocaleDateString();

export function describe(inc) {
  const hung = new Date(new Date(inc.time).getTime() - (inc.kind === 'hang' ? inc.seconds * 1000 : 0)).toISOString();
  const at = `${day(hung)} ${clock(hung)}`;
  const what = inc.kind === 'hang'
    ? `At ${at} the server stopped responding. After ${inc.seconds} s it was restarted automatically.`
    : `At ${at} the server stopped unexpectedly (exit code ${inc.exit_code}) and was restarted automatically.`;
  const back = inc.back_at ? ` It was answering again at ${clock(inc.back_at)}${inc.down_s != null ? ` (down about ${inc.down_s} s)` : ''}.` : '';
  return what + back;
}

let open = false;

async function check() {
  if (open) return;
  let list;
  try { list = (await api.health()).incidents || []; } catch { return; }
  const done = seen();
  const now = Date.now();
  const fresh = list.filter((i) => !done.has(i.id) && now - new Date(i.time).getTime() < SHOW_FOR_MS
    && (i.back_at || now - new Date(i.time).getTime() > 3 * 60 * 1000));   // wait until it is back, or 3 min
  if (!fresh.length) return;
  const inc = fresh[0];
  const reqs = inc.requests || [];
  const body = h('div', { class: 'incident' },
    h('p', {}, describe(inc)),
    reqs.length
      ? h('div', {}, h('p', {}, inc.kind === 'hang' ? 'Requests that were running when it hung:' : 'Requests that were running:'),
        h('ul', { class: 'incident-reqs' }, reqs.slice(0, 8).map((r) => h('li', {}, h('code', {}, `${r.method} ${decode(r.target)}`)))))
      : null,
    h('p', {}, 'Anything that was loading then (a search, a section, a chart) needs to be run again. Index builds continue by themselves.'),
    h('p', { class: 'muted' }, 'Details, including where the server was stuck, are in ', h('code', {}, inc.log || 'watchdog.log'),
      fresh.length > 1 ? `. ${fresh.length - 1} earlier restart${fresh.length > 2 ? 's are' : ' is'} in the same log.` : '.'));
  open = true;
  await dialog('The server was restarted', body, [['OK', true, 'primary']]);
  open = false;
  for (const i of fresh) done.add(i.id);
  remember(done);
}

export function watchIncidents() {
  check();
  setInterval(check, POLL_MS);
}
