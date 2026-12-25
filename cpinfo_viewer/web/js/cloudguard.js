// CloudGuard tab: every data center object the management holds (data centers, imported objects, data center
// queries, cloud applications), each with what identifies it (UIDs, feed and cloud IDs, addresses, properties) and how
// it shows up in cloud_proxy.elg: how often, its errors by type, since when. Opening an object gives its own log
// report, filtered on the server by words, problem, error type or how the line names it (all of history, every
// rotation); each line opens where it was read. Identifiers that only the log mentions are listed apart.
import { api } from './api.js';
import { h, clear, debounce, fmtBytes } from './util.js';

const KINDS = { datacenter: 'Data centers', imported: 'Imported objects', query: 'Data center queries', application: 'Cloud applications' };
const KIND1 = { datacenter: 'Data center', imported: 'Imported object', query: 'Data center query', application: 'Cloud application' };

const words = (q) => (q || '').toLowerCase().split(/\s+/).filter(Boolean);

/** Whether an object matches every word of the filter, in its name, type, data center, IDs, addresses, properties
 * or error types. */
export function objMatches(o, q) {
  const w = words(q);
  if (!w.length) return true;
  const text = [o.name, o.type, o.datacenter, o.uid, o.cloud_id, ...(o.ips || []), ...(o.props || []).flat(),
    ...(o.ids || []).map((i) => i.value), ...(o.log_ids || []).map((i) => i.value), ...(o.error_types || []).map((t) => t.text)]
    .join(' ').toLowerCase();
  return w.every((x) => text.includes(x));
}

/** Identifiers seen in the log, how many of each kind: those on lines naming the object (how 'named') or those its
 * data center's scanner logged (how 'thread'). */
export function idSummary(ids, how) {
  const n = new Map();
  for (const i of ids || []) if (i.how === how) n.set(i.label, (n.get(i.label) || 0) + 1);
  return [...n].map(([label, c]) => `${label} (${c})`).join(' · ');
}

/** Objects in the chosen order: errors (most first), name, last seen (newest first) or appearances (most first). */
export function sortObjects(list, by) {
  const name = (a, b) => a.name.localeCompare(b.name);
  const cmp = {
    errors: (a, b) => b.errors - a.errors || b.appearances - a.appearances || name(a, b),
    name,
    last: (a, b) => (b.last_seen || '').localeCompare(a.last_seen || '') || name(a, b),
    appearances: (a, b) => b.appearances - a.appearances || name(a, b),
  }[by] || ((a, b) => b.errors - a.errors || name(a, b));
  return [...list].sort(cmp);
}

const plural = (n, one, many) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const span = (first, last) => (!first ? '' : first === last ? first : `${first} to ${last}`);

// state: { q, kind, errorsOnly, sort, open (an object's key), lf: { q, problem, type, how } }. openSection(sid, line).
/** The note shown while an upload's CloudGuard log is read for the first time. */
function buildingNote(b) {
  return h('div', { class: 'cg-building' },
    h('h3', { class: 'cg-h' }, 'Reading the CloudGuard log for the first time'),
    h('p', {}, `${fmtBytes(b.bytes)} of cloud_proxy.elg in ${plural(b.files, 'file', 'files')}. This happens once for this upload `
      + `(it was indexed before the CloudGuard tab kept its own summary); it should take ${b.estimate}.`),
    h('progress', { max: 1, value: b.progress, 'aria-label': 'Read so far' }),
    h('p', { class: 'muted small' }, `Started ${b.started}. ${b.progress > 0 ? `${Math.round(b.progress * 100)}% read, ${b.remaining} left.` : 'Starting...'} `
      + 'You can leave this tab and come back; the reading goes on.'));
}

export async function cloudguardView(container, entryId, state, openSection) {
  const root = h('div', { class: 'cg' });
  container.append(root);
  root.append(h('div', { class: 'empty' }, 'Reading the data center objects and the CloudGuard Controller log...'));
  let objs, rep;
  for (;;) {                       // an upload indexed before this version reads its log the first time it is opened
    try {
      [objs, rep] = await Promise.all([api.cloudguardObjects(entryId), api.cloudguard(entryId)]);
    } catch (e) { clear(root).append(h('div', { class: 'empty' }, e.message)); return; }
    const b = objs.building || rep.building;
    if (!b) break;
    if (!root.isConnected) return;
    clear(root).append(buildingNote(b));
    await new Promise((r) => setTimeout(r, 3000));
  }
  if (!objs.available && !rep.available) {
    clear(root).append(h('div', { class: 'empty' }, 'No data center objects, cpstat vsec output or cloud_proxy.elg in this upload.'));
    return;
  }
  const all = objs.objects || [];
  const status = new Map((rep.datacenters || []).map((d) => [d.name, d]));   // a data center's state now (cpstat vsec)
  const src = (sid, label, line) => (sid !== null && sid !== undefined
    ? h('button', { class: 'linkish', type: 'button', title: 'Open the section this was read from', onclick: () => openSection(sid, line ?? null) }, label) : null);

  const draw = () => (state.open && all.some((o) => o.key === state.open) ? drawObject(all.find((o) => o.key === state.open)) : drawList());

  // ---------- the list ----------
  function drawList() {
    clear(root);
    const c = rep.controller || { status: '', counts: {}, starts: [] };
    const withErr = all.filter((o) => o.errors).length;
    const kinds = Object.keys(KINDS).filter((k) => objs.counts?.[k]);
    const proxy = (rep.sources?.proxy || []).at(-1);
    root.append(h('p', { class: 'cg-sum' },
      all.length ? `${plural(all.length, 'object', 'objects')}: ${kinds.map((k) => plural(objs.counts[k], KIND1[k].toLowerCase(), KINDS[k].toLowerCase())).join(', ')}. `
        : 'No data center objects in the dumps. ',
      withErr ? h('b', { class: 'cg-bad' }, `${plural(withErr, 'has', 'have')} errors in the log.`) : all.length ? 'None has an error in the log.' : null,
      c.status ? h('span', { class: 'muted' }, ` Controller ${c.status}${c.starts?.length ? `, started ${plural(c.starts.length, 'time', 'times')}, last ${c.starts.at(-1)}` : ''}.`) : null,
      ' ', h('span', { class: 'small' }, ...[src(rep.sources?.cpstat, 'cpstat vsec'), src(proxy, 'cloud_proxy.elg')].filter(Boolean).flatMap((b, i) => (i ? [' · ', b] : [b])))));

    const filter = h('input', { class: 'field', type: 'search', placeholder: 'Find by name, ID, address, property or error', 'aria-label': 'Find objects', value: state.q || '' });
    const kindSel = h('select', { class: 'field', 'aria-label': 'Kind of object' },
      new Option('All kinds', ''), ...kinds.map((k) => new Option(KINDS[k], k, false, state.kind === k)));
    const sortSel = h('select', { class: 'field', 'aria-label': 'Order' },
      ...[['errors', 'Most errors first'], ['appearances', 'Most appearances first'], ['last', 'Last seen first'], ['name', 'By name']]
        .map(([v, l]) => new Option(l, v, false, (state.sort || 'errors') === v)));
    const errBox = h('input', { type: 'checkbox', checked: !!state.errorsOnly });
    const count = h('span', { class: 'muted small' });
    const list = h('div', { class: 'cg-objs' });
    root.append(h('div', { class: 'row cg-tools' }, filter, kindSel, sortSel, h('label', { class: 'small row' }, errBox, 'With errors only'), h('span', { style: { flex: 1 } }), count), list);

    const fill = () => {
      const shown = sortObjects(all.filter((o) => (!state.kind || o.kind === state.kind) && (!state.errorsOnly || o.errors) && objMatches(o, state.q)), state.sort);
      count.textContent = `${shown.length} of ${all.length}`;
      clear(list).append(...shown.map(row));
      if (!shown.length) list.append(h('div', { class: 'muted cg-none' }, all.length ? 'No object matches.' : 'Nothing to list.'));
    };
    filter.oninput = debounce(() => { state.q = filter.value; fill(); }, 150);
    kindSel.onchange = () => { state.kind = kindSel.value; fill(); };
    sortSel.onchange = () => { state.sort = sortSel.value; fill(); };
    errBox.onchange = () => { state.errorsOnly = errBox.checked; fill(); };
    fill();

    if (rep.gateways?.length) {
      root.append(h('h3', { class: 'cg-h' }, 'Gateways enforcing data center objects'),
        h('table', { class: 'cg-table' }, h('thead', {}, h('tr', {}, ...['Name', 'IP', 'Version', 'Update status'].map((x) => h('th', {}, x)))),
          h('tbody', {}, ...rep.gateways.map((g) => h('tr', {}, h('td', {}, g.name), h('td', { class: 'mono' }, g.ip), h('td', {}, g.version), h('td', {}, g.update_status))))));
    }
  }

  const KEYPROP = /url|host|server|address|region|project|subscription|tenant|account|user/i;   // what identifies a data center
  function ident(o, max = 6) {
    const pairs = [...o.ids.map((i) => [i.label, i.value]), ...(o.ips.length ? [['Addresses', o.ips.join(', ')]] : []),
      ...(o.kind === 'datacenter' ? o.props.filter(([k]) => KEYPROP.test(k)) : [])];
    const shown = pairs.slice(0, max);
    return h('dl', { class: 'cg-ids' }, ...shown.flatMap(([k, v]) => [h('dt', {}, k), h('dd', { class: 'mono' }, v)]),
      pairs.length > max ? [h('dt', {}, ''), h('dd', { class: 'muted' }, `${pairs.length - max} more in the object`)] : []);
  }

  function seenLine(o) {
    const named = idSummary(o.log_ids, 'named'), scan = idSummary(o.log_ids, 'thread');
    if (!named && !scan) return null;
    return h('div', { class: 'small cg-seen' },
      named ? h('div', {}, h('span', { class: 'muted' }, 'Seen in the log: '), named) : null,
      scan ? h('div', {}, h('span', { class: 'muted' }, 'Seen while scanning: '), scan) : null);
  }

  // Identifiers only the log mentions, with how often and when; a value searches the object's log for it.
  function seenTable(o, search) {
    const ids = o.log_ids || [];
    if (!ids.length) return null;
    const LIMIT = 500;
    const flt = h('input', { class: 'field', type: 'search', placeholder: 'Filter identifiers', 'aria-label': 'Filter identifiers' });
    const body = h('tbody');
    const more = h('p', { class: 'muted small' });
    function fillIds() {
      const w = words(flt.value);
      const shown = ids.filter((i) => w.every((x) => `${i.label} ${i.value}`.toLowerCase().includes(x)));
      clear(body).append(...shown.slice(0, LIMIT).map((i) => h('tr', {},
        h('td', {}, i.label),
        h('td', { class: 'mono' }, h('button', { class: 'linkish mono', type: 'button', title: 'Show the log lines that mention it', onclick: () => search(i.value) }, i.value)),
        h('td', { class: 'small muted' }, i.how === 'thread' ? 'while scanning' : 'named with it'),
        h('td', { class: 'num mono' }, i.count.toLocaleString()),
        h('td', { class: 'mono small nowrap' }, i.first), h('td', { class: 'mono small nowrap' }, i.last))));
      more.textContent = [shown.length > LIMIT ? `Showing ${LIMIT} of ${shown.length.toLocaleString()}: filter to narrow.` : '',
        o.log_ids_more ? `${o.log_ids_more.toLocaleString()} more sightings past the first 5,000 identifiers were only counted.` : ''].filter(Boolean).join(' ');
    }
    flt.oninput = debounce(fillIds, 150);
    fillIds();
    const kinds = [idSummary(ids, 'named'), idSummary(ids, 'thread')].filter(Boolean).join(' · ');
    return h('section', {}, h('h3', { class: 'cg-h' }, 'Seen in the log'),
      h('p', { class: 'muted small' }, 'Identifiers the objects database does not hold for it: from lines that name only this object, or for a data center, from its scanner\'s lines that name no object.'),
      h('details', { class: 'cg-seenall', open: ids.length <= 12 },
        h('summary', {}, `${plural(ids.length, 'identifier', 'identifiers')}: `, h('span', { class: 'muted' }, kinds)),
        ids.length > 8 ? h('div', { class: 'row cg-tools' }, flt) : null,
        h('table', { class: 'cg-table' }, h('thead', {}, h('tr', {}, ...['Kind', 'Value', 'How', 'Lines', 'First', 'Last'].map((x) => h('th', {}, x)))), body), more));
  }

  function row(o) {
    const st = o.kind === 'datacenter' ? status.get(o.name) : null;
    const open = () => { state.open = o.key; state.lf = {}; draw(); root.scrollTop = 0; };
    return h('article', { class: 'cg-obj' + (o.errors ? ' bad' : '') },
      h('div', { class: 'cg-who' },
        h('button', { class: 'cg-name linkish', type: 'button', onclick: open, title: 'Open this object and its log report' }, o.name),
        h('div', { class: 'small muted' }, [KIND1[o.kind] || o.kind, o.type, o.datacenter ? `in ${o.datacenter}` : '',
          o.kind === 'datacenter' && o.children ? plural(o.children, 'imported object', 'imported objects') : '',
          o.only_in_log ? 'named in the log only' : ''].filter(Boolean).join(' · ')),
        st ? h('div', { class: 'small' + (st.health === 'bad' ? ' cg-bad' : '') }, st.status, st.since ? h('span', { class: 'muted' }, ` since ${st.since}`) : null) : null,
        ident(o), seenLine(o)),
      h('div', { class: 'cg-act' },
        o.appearances
          ? h('div', {}, h('b', {}, plural(o.appearances, 'line', 'lines')), ' in the log',
            o.errors ? [', ', h('b', { class: 'cg-bad' }, plural(o.errors, 'error', 'errors'))] : null,
            o.warnings ? [', ', h('b', { class: 'cg-warn' }, plural(o.warnings, 'warning', 'warnings'))] : null)
          : h('div', { class: 'muted' }, 'Not in the log.'),
        o.appearances ? h('div', { class: 'small muted mono' }, span(o.first_seen, o.last_seen)) : null,
        o.error_types.length ? h('ul', { class: 'cg-types' }, ...o.error_types.slice(0, 3).map((t) => h('li', {},
          h('span', { class: 'mono cg-n ' + (t.problem === 'warning' ? 'cg-warn' : 'cg-bad') }, `${t.count}×`), h('span', {}, t.text),
          h('span', { class: 'small muted mono' }, span(t.first, t.last))))) : null,
        o.error_types.length > 3 ? h('div', { class: 'small muted' }, `${o.error_types.length - 3} more error types`) : null,
        h('button', { class: 'btn small', type: 'button', onclick: open }, o.appearances ? 'Open log report' : 'Open')));
  }

  // ---------- one object ----------
  async function drawObject(o) {
    clear(root);
    const f = state.lf = state.lf || {};
    const st = o.kind === 'datacenter' ? status.get(o.name) : null;
    const back = h('button', { class: 'btn small', type: 'button', onclick: () => { state.open = null; draw(); } }, '← All objects');
    root.append(h('div', { class: 'row cg-tools' }, back, h('span', { style: { flex: 1 } }), src(o.source, 'Open the dump it came from')),
      h('h2', { class: 'cg-title' }, o.name),
      h('p', { class: 'muted' }, [KIND1[o.kind] || o.kind, o.type, o.datacenter ? `in data center ${o.datacenter}` : '',
        o.kind === 'datacenter' && o.children ? plural(o.children, 'imported object', 'imported objects') : ''].filter(Boolean).join(' · '),
      st ? h('span', { class: st.health === 'bad' ? 'cg-bad' : '' }, ` · ${st.status}${st.since ? ` since ${st.since}` : ''}`) : null));
    const props = o.props.length ? h('dl', { class: 'cg-ids' }, ...o.props.flatMap(([k, v]) => [h('dt', {}, k), h('dd', { class: 'mono' }, v)])) : null;
    root.append(h('div', { class: 'cg-detail' },
      h('section', {}, h('h3', { class: 'cg-h' }, 'Identifiers'),
        o.ids.length || o.ips.length || o.props.length ? ident(o, 99) : h('p', { class: 'muted' }, o.only_in_log ? 'None: the objects database does not hold this data center, only the log names it.' : 'None in the objects database.')),
      props ? h('section', {}, h('h3', { class: 'cg-h' }, 'Properties'), props) : null));
    const seen = seenTable(o, (v) => { f.q = v; q.value = v; load(); q.scrollIntoView({ block: 'center' }); });
    if (seen) root.append(seen);

    const typeRows = o.error_types.length ? h('table', { class: 'cg-table' },
      h('thead', {}, h('tr', {}, ...['Count', 'Error', 'First', 'Last'].map((x) => h('th', {}, x)))),
      h('tbody', {}, ...o.error_types.map((t) => h('tr', { class: 'cg-click' + (f.type === t.text ? ' on' : ''), title: 'Show only these lines',
        onclick: () => { f.type = f.type === t.text ? '' : t.text; typeSel.value = f.type; load(); for (const r of typeRows.querySelectorAll('tr.cg-click')) r.classList.toggle('on', r.dataset.t === f.type); },
        'data-t': t.text },
      h('td', { class: 'num mono ' + (t.problem === 'warning' ? 'cg-warn' : 'cg-bad') }, String(t.count)), h('td', {}, t.text),
      h('td', { class: 'mono small nowrap' }, t.first), h('td', { class: 'mono small nowrap' }, t.last))))) : null;
    root.append(h('h3', { class: 'cg-h' }, 'Errors by type'), typeRows || h('p', { class: 'muted' }, o.appearances ? 'No errors or warnings in its lines.' : 'It does not appear in the log.'));
    if (!o.appearances) return;

    root.append(h('h3', { class: 'cg-h' }, 'In the log'));
    const q = h('input', { class: 'field', type: 'search', placeholder: 'Words in the line, its trace or thread', 'aria-label': 'Filter lines', value: f.q || '' });
    const probSel = h('select', { class: 'field', 'aria-label': 'Problem' },
      ...[['', 'All lines'], ['problems', 'Errors and warnings'], ['error', 'Errors'], ['warning', 'Warnings']].map(([v, l]) => new Option(l, v, false, (f.problem || '') === v)));
    const typeSel = h('select', { class: 'field cg-typesel', 'aria-label': 'Error type' }, new Option('Any error type', ''),
      ...o.error_types.map((t) => new Option(`${t.count}× ${t.text}`, t.text, false, f.type === t.text)));
    const howSel = h('select', { class: 'field', 'aria-label': 'How the line names it' },
      ...[['', 'Named or its scanner'], ['named', 'Lines that name it'], ['thread', 'Its scanner thread only']].map(([v, l]) => new Option(l, v, false, (f.how || '') === v)));
    const count = h('span', { class: 'muted small' });
    const box = h('div', { class: 'cg-log' }, h('div', { class: 'muted' }, 'Reading its lines...'));
    root.append(h('div', { class: 'row cg-tools' }, q, probSel, typeSel, o.kind === 'datacenter' ? howSel : null, h('span', { style: { flex: 1 } }), count), box);
    const SHOW = 2000;
    let asked = 0;
    async function load() {
      const mine = ++asked;
      count.textContent = 'Reading...';
      let log;
      try { log = await api.cloudguardLog(entryId, o.key, { ...f, limit: SHOW }); } catch (e) { clear(box).append(h('div', { class: 'empty' }, e.message)); return; }
      if (state.open !== o.key || mine !== asked) return;
      const filtered = f.q || f.problem || f.type || f.how;
      count.textContent = (filtered ? `${log.lines.length.toLocaleString()} matching lines` : `${log.total.toLocaleString()} lines`)
        + (log.lines.length >= SHOW ? ` (the newest ${SHOW.toLocaleString()} shown)` : '');
      clear(box).append(h('table', { class: 'cg-table cg-lines' },
        h('thead', {}, h('tr', {}, ...['Time', 'Level', 'Thread', 'Line', ''].map((x) => h('th', {}, x)))),
        h('tbody', {}, ...log.lines.map((l) => h('tr', { class: l.problem ? `p-${l.problem}` : '' },
          h('td', { class: 'mono small nowrap' }, l.time), h('td', { class: 'mono small' }, l.level),
          h('td', { class: 'mono small cg-th', title: l.logger }, l.thread, l.how === 'thread' ? h('span', { class: 'muted', title: 'The line does not name the object: it comes from its data center\'s scanner thread' }, ' (scanner)') : null),
          h('td', { class: 'mono small cg-msg' }, l.text,
            l.detail.length ? h('details', {}, h('summary', { class: 'muted' }, plural(l.detail.length, 'trace line', 'trace lines')), h('pre', {}, l.detail.join('\n'))) : null),
          h('td', {}, src(l.sid, 'Open', l.line)))))));
      if (log.lines.length >= SHOW) box.prepend(h('div', { class: 'muted small' }, `Showing the newest ${SHOW.toLocaleString()}: narrow the filter to reach older lines. Every error and warning is kept; of the other lines, the newest 20,000.`));
      if (!log.lines.length) box.append(h('div', { class: 'muted cg-none' }, 'No line matches.'));
    }
    q.oninput = debounce(() => { f.q = q.value; load(); }, 300);
    probSel.onchange = () => { f.problem = probSel.value; load(); };
    typeSel.onchange = () => { f.type = typeSel.value; load(); for (const r of (typeRows?.querySelectorAll('tr.cg-click') || [])) r.classList.toggle('on', r.dataset.t === f.type); };
    howSel.onchange = () => { f.how = howSel.value; load(); };
    load();
  }

  draw();
}
