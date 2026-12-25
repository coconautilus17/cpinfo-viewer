// Performance tab: the rows read from the machine's own command output (acceleration, CoreXL, firewall memory,
// connections, licenses, identity, the management server from cpm_doctor) and the health check / cpm_doctor results,
// problems first. A row or a check opens the section it was read from.
import { api } from './api.js';
import { h, clear, debounce } from './util.js';

const STATUS = { bad: 'Bad', warn: 'Warn', info: 'Info', ok: 'OK' };
const RESULT = { error: 'Error', warning: 'Warning', info: 'Info', ok: 'OK', skipped: 'Skipped' };
const SK = (sk) => `https://support.checkpoint.com/results/sk/${sk}`;

/** Whether a check matches the filter text (test, tool, group, summary, fix, details). */
export function checkMatches(c, q) {
  if (!q) return true;
  const text = [c.test, c.tool, c.group, c.summary, c.fix, ...(c.details || []).flat()].join(' ').toLowerCase();
  return q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => text.includes(w));
}

// state: { q, all } (filter text; all = show passed and skipped checks too). openSection(sid) opens a section tab.
export async function perfView(container, entryId, state, openSection) {
  const root = h('div', { class: 'perf' });
  container.append(root);
  root.append(h('div', { class: 'empty' }, 'Reading performance data...'));
  let d;
  try { d = await api.perfSummary(entryId); } catch (e) { clear(root).append(h('div', { class: 'empty' }, e.message)); return; }
  clear(root);
  const snaps = d.snapshots || [];
  if (!d.rows.length && !d.checks.length && !snaps.length) {
    root.append(h('div', { class: 'empty' }, 'Nothing to show: this upload has none of the commands the Performance tab reads (fwaccel, fw ctl pstat, CoreXL, licenses) and no health check or cpm_doctor results.'));
    return;
  }
  const open = (sid) => (sid !== null && sid !== undefined ? openSection(sid) : null);

  if (d.rows.length) {
    const groups = [...new Set(d.rows.map((r) => r.group))];
    const list = h('div', { class: 'perf-rows' });
    for (const g of groups) {
      list.append(h('h3', { class: 'perf-group' }, g));
      for (const r of d.rows.filter((x) => x.group === g)) {
        list.append(h('button', { class: `perf-row s-${r.status}`, type: 'button', title: 'Open the section this was read from', onclick: () => open(r.source) },
          h('span', { class: 'perf-status' }, STATUS[r.status] || r.status), h('span', { class: 'perf-label' }, r.label),
          h('span', { class: 'perf-value mono' }, r.value)));
      }
    }
    root.append(list);
  }

  if (d.checks.length) {
    const problems = d.checks.filter((c) => c.result === 'error' || c.result === 'warning').length;
    const tools = [...new Set(d.checks.map((c) => c.tool))].join(' and ');
    const filter = h('input', { class: 'field', type: 'search', placeholder: 'Filter checks', 'aria-label': 'Filter checks', value: state.q || '' });
    const allBox = h('input', { type: 'checkbox', checked: !!state.all });
    const count = h('span', { class: 'muted small' });
    const body = h('div', { class: 'perf-checks' });
    const draw = () => {
      const shown = d.checks.filter((c) => (state.all || (c.result !== 'ok' && c.result !== 'skipped')) && checkMatches(c, state.q));
      count.textContent = `showing ${shown.length} of ${d.checks.length}`;
      clear(body).append(...shown.map((c) => h('div', { class: `perf-check r-${c.result}` },
        h('button', { class: 'perf-check-head', type: 'button', title: 'Open the section this was read from', onclick: () => open(c.source) },
          h('span', { class: 'perf-status' }, RESULT[c.result] || c.result), h('b', {}, c.test),
          h('span', { class: 'muted small' }, [c.tool, c.group].filter(Boolean).join(' · '))),
        c.summary ? h('div', { class: 'perf-sum' }, c.summary) : null,
        c.details && c.details.length ? h('dl', { class: 'perf-det mono' }, c.details.slice(0, 20).flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v || '')])) : null,
        c.fix ? h('div', { class: 'perf-fix' }, h('span', { class: 'muted' }, 'Suggested: '), c.fix) : null,
        c.sk && c.sk.length ? h('div', { class: 'small' }, ...c.sk.map((sk) => h('a', { href: SK(sk), target: '_blank', rel: 'noopener noreferrer' }, sk))) : null)));
      if (!shown.length) body.append(h('div', { class: 'muted', style: { padding: '8px 0' } }, state.all || state.q ? 'No check matches.' : 'No errors, warnings or notes. Tick "Show passed" for the rest.'));
    };
    filter.oninput = debounce(() => { state.q = filter.value; draw(); }, 200);
    allBox.onchange = () => { state.all = allBox.checked; draw(); };
    root.append(h('div', { class: 'perf-checks-head' },
      h('h3', { class: 'perf-group' }, `Check results (${tools})`),
      h('span', { class: problems ? 'perf-flag' : 'muted small' }, problems ? `${problems} error${problems === 1 ? '' : 's'} or warning${problems === 1 ? '' : 's'}` : 'no errors or warnings'),
      h('span', { style: { flex: 1 } }), filter, h('label', { class: 'small row' }, allBox, 'Show passed'), count), body);
    draw();
  }

  if (snaps.length) root.append(snapshotsView(snaps, state, open));
}

/** One moment's values (cpview -p, vmstat, top, cpm_doctor test times): one collapsible block each, filterable. */
export function snapshotsView(snaps, state, open) {
  const wrap = h('div', { class: 'perf-snaps' });
  const filter = h('input', { class: 'field', type: 'search', placeholder: 'Filter snapshots', 'aria-label': 'Filter snapshots', value: state.sq || '' });
  const body = h('div');
  const cell = (v) => (typeof v === 'number' ? v.toLocaleString() : String(v ?? ''));
  const block = (s) => {
    const det = h('details', { class: 'perf-snap', open: s.kind === 'bars' || s.group !== 'CPView now' || !!state.sq });
    det.append(h('summary', {}, h('b', {}, s.title), h('span', { class: 'muted small' }, ` ${s.rows.length} ${s.kind === 'bars' ? 'bars' : 'rows'}`),
      h('button', { class: 'btn tiny', type: 'button', title: 'Open the section this was read from', onclick: (e) => { e.preventDefault(); open(s.source); } }, 'Open section')));
    if (s.note) det.append(h('pre', { class: 'perf-snap-note mono' }, s.note));
    if (s.kind === 'bars') {
      const max = Math.max(...s.rows.map((r) => r[1]), 1);
      det.append(h('div', { class: 'perf-bars' }, ...s.rows.map(([k, v]) => h('div', { class: 'perf-bar-row' },
        h('span', { class: 'perf-bar-label', title: k }, k), h('span', { class: 'perf-bar' }, h('i', { style: { width: `${(100 * v) / max}%` } })),
        h('span', { class: 'mono small' }, cell(v))))));
    } else {
      det.append(h('div', { class: 'perf-snap-scroll' }, h('table', { class: 'perf-snap-table mono' },
        h('thead', {}, h('tr', {}, ...s.columns.map((c) => h('th', {}, c)))),
        h('tbody', {}, ...s.rows.map((r) => h('tr', {}, ...r.map((v) => h('td', { class: typeof v === 'number' ? 'num' : '' }, cell(v)))))))));
    }
    return det;
  };
  const draw = () => {
    const q = (state.sq || '').toLowerCase();
    const shown = snaps.filter((s) => !q || (s.title + ' ' + s.columns.join(' ') + ' ' + s.rows.map((r) => r[0]).join(' ')).toLowerCase().includes(q));
    clear(body);
    for (const g of [...new Set(shown.map((s) => s.group))]) {
      body.append(h('h4', { class: 'perf-snap-group' }, g), ...shown.filter((s) => s.group === g).map(block));
    }
    if (!shown.length) body.append(h('div', { class: 'muted', style: { padding: '8px 0' } }, 'No snapshot matches.'));
  };
  filter.oninput = debounce(() => { state.sq = filter.value; draw(); }, 200);
  wrap.append(h('div', { class: 'perf-checks-head' }, h('h3', { class: 'perf-group' }, 'Snapshots (one moment, when the capture ran)'),
    h('span', { style: { flex: 1 } }), filter), body);
  draw();
  return wrap;
}
