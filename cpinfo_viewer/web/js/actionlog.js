// Action log: what the server did (uploads, added logs, indexing, re-index, deletes, retention) and why something
// failed, newest at the bottom; the Debug mode switch makes failures verbose (file name, place, traceback).
import { api } from './api.js';
import { h, dialog, toastError } from './util.js';

const STAMP = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/;

// One record per log entry: a stamped line plus the traceback lines that follow it.
export function records(lines) {
  const out = [];
  for (const line of lines) {
    if (STAMP.test(line) || !out.length) out.push({ head: line, more: [] });
    else out[out.length - 1].more.push(line);
  }
  for (const r of out) r.failed = / FAILED /.test(r.head) || /^\S+ \S+ (ERROR|WARNING)/.test(r.head);
  return out;
}

export async function showActionLog() {
  const pre = h('div', { class: 'actionlog-lines mono', role: 'log', tabindex: '0' });
  const where = h('div', { class: 'muted small' });
  const onlyBad = h('input', { type: 'checkbox' });
  const debug = h('input', { type: 'checkbox' });
  let data = { lines: [], debug: false, file: '' };

  const draw = () => {
    const rs = records(data.lines).filter((r) => !onlyBad.checked || r.failed);
    pre.replaceChildren(...(rs.length ? rs.map((r) => h('div', { class: 'actionlog-rec' + (r.failed ? ' failed' : '') },
      h('div', {}, r.head), r.more.length ? h('pre', { class: 'actionlog-trace' }, r.more.join('\n')) : null))
      : [h('div', { class: 'muted' }, onlyBad.checked ? 'No failures logged.' : 'Nothing logged yet.')]));
    pre.scrollTop = pre.scrollHeight;
  };
  const load = async () => {
    try { data = await api.actions(1000); } catch (e) { toastError(e.message, e.debug); return; }
    debug.checked = data.debug;
    where.textContent = `Also in the server's console (docker logs) and in ${data.file}.`;
    draw();
  };
  onlyBad.onchange = draw;
  debug.onchange = async () => {
    try { await api.setDebug(debug.checked); } catch (e) { debug.checked = !debug.checked; toastError(e.message, e.debug); return; }
    load();
  };

  const body = h('div', { class: 'actionlog' },
    h('div', { class: 'row actionlog-bar' },
      h('label', { class: 'row' }, onlyBad, ' Failures only'),
      h('label', { class: 'row', title: 'Failures name the file, where the error was raised and the full traceback; error pop-ups get a Details button. Stays on after a restart.' },
        debug, ' Debug mode (verbose failures)'),
      h('button', { class: 'btn small', type: 'button', onclick: load }, 'Refresh')),
    pre, where);
  const shown = dialog('Action log', body, [['Close', null]]);
  document.querySelector('.dlg:last-of-type')?.classList.add('dlg-wide');
  await load();
  return shown;
}
