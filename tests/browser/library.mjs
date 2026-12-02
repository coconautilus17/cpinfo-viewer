// Manual browser check: Library page functions in one theme (actions, Edit dialog, search, open, no sideways scroll incl. inner scroll boxes).
// Needs 4 entries incl. two named "QC gateway A/B" and one failed upload. node tests/browser/library.mjs 9333 <theme>
const [port, theme] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) return 'EXC ' + r.exceptionDetails.exception?.description; return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const size = async (w) => { await cmd('Emulation.setDeviceMetricsOverride', { width: w, height: 900, deviceScaleFactor: 1, mobile: false }); await sleep(300); };
await cmd('Runtime.enable'); await size(1440);
await cmd('Page.navigate', { url: `http://localhost:4434/?theme=${theme}#/library` });
for (let i = 0; i < 40 && !(await ev(`document.querySelectorAll('.lib .status').length >= 4`)); i++) await sleep(250);
const res = [];
const check = (name, ok, info = '') => res.push(`${ok ? 'PASS' : 'FAIL'} ${name}${ok ? '' : '  ' + JSON.stringify(info)}`);
const btns = (label) => ev(`[...document.querySelectorAll('.lib .btn')].filter((b) => b.textContent.trim() === ${JSON.stringify(label)}).length`);
check('4 entries shown', (await ev(`document.querySelectorAll('.lib .status').length`)) >= 4 || theme === 'workbench' || theme === 'columns', await ev(`document.querySelectorAll('.lib .status').length`));
// actions: list layouts show per-row actions; split/columns show them for the selected one
const perRow = !['workbench', 'columns'].includes(theme);
const dl = await btns('Download'), ed = await btns('Edit'), de = await btns('Delete'), ri = await btns('Re-index');
check('actions present', perRow ? (dl === 4 && ed === 4 && de === 4 && ri === 1) : (dl === 1 && ed === 1 && de === 1), { dl, ed, de, ri });
check('download link points at the original', /\/api\/entries\/[0-9a-f]+\/original/.test(await ev(`document.querySelector('.lib a.btn').getAttribute('href')`)), await ev(`document.querySelector('.lib a.btn').getAttribute('href')`));
await ev(`[...document.querySelectorAll('.lib .btn')].find((b) => b.textContent.trim() === 'Edit').click()`); await sleep(300);
check('Edit opens the label dialog', await ev(`!!document.querySelector('.dlg') && document.querySelector('.dlg').textContent.includes('Edit labels')`));
await ev(`[...document.querySelectorAll('.dlg .btn')].find((b) => b.textContent.trim() === 'Cancel').click()`); await sleep(200);
for (const w of [1440, 1100]) { await size(w); const o = await ev(`(() => { const p = document.querySelector('.page.lib'); const inner = [...document.querySelectorAll('.lib .scroll, .lib-ls, .lib-split-list, .lib-cols .col')].filter((x) => x.scrollWidth > x.clientWidth + 1).map((x) => x.className + ' ' + x.scrollWidth + '>' + x.clientWidth); return [p.scrollWidth, p.clientWidth, document.documentElement.scrollWidth, innerWidth, inner]; })()`);
  check(`no sideways scroll at ${w}px`, o[0] <= o[1] + 1 && o[2] <= o[3] + 1 && !o[4].length, o); }
await size(1440);
// in split/columns pick QC gateway A first
if (!perRow) { await ev(`[...document.querySelectorAll('.lib .lib-line, .lib-cols .col:nth-child(2) .trow')].find((r) => r.textContent.includes('QC gateway A')).click()`); await sleep(300);
  check('selecting shows its details', (await ev(`document.querySelector('.lib-split-detail, .lib-col-detail').textContent`)).includes('QC gateway A')); }
// search
await ev(`(() => { const s = document.querySelector('.lib-search'); s.focus(); s.value = 'gateway'; s.dispatchEvent(new Event('input')); })()`); await sleep(900);
const nameSel = theme === 'columns' ? '.lib-cols .col:nth-child(2) .lbl' : '.lib .lib-line .lib-name, .lib .lib-item .lib-name, .lib .lib-card .lib-name, .lib li .lib-name, .lib .lib-ls-row .lib-name, .lib .lib-title';
const n = await ev(`[...document.querySelectorAll(${JSON.stringify(nameSel)})].filter((x) => /QC gateway|sandbox|broken/.test(x.textContent)).map((x) => x.textContent.trim().slice(0, 14))`);
check('search narrows to 2', n.filter((x) => x.startsWith('QC gateway')).length === 2 && !n.some((x) => /sandbox|broken/.test(x)), n);
check('search keeps focus', await ev(`document.activeElement && document.activeElement.classList.contains('lib-search')`));
await ev(`(() => { const s = document.querySelector('.lib-search'); s.value = 'zzzz-nothing'; s.dispatchEvent(new Event('input')); })()`); await sleep(900);
check('no match message', (await ev(`document.querySelector('.lib').textContent`)).includes('Nothing matches that search.'));
await ev(`(() => { const s = document.querySelector('.lib-search'); s.value = ''; s.dispatchEvent(new Event('input')); })()`); await sleep(900);
// open: rows/cards/items open on click; split/columns via Open button
if (perRow) await ev(`[...document.querySelectorAll('.lib .click')].find((r) => r.textContent.includes('QC gateway A')).click()`);
else await ev(`[...document.querySelectorAll('.lib .btn')].find((b) => b.textContent.trim() === 'Open').click()`);
await sleep(600);
check('opens the cpinfo in the viewer', /#\/entry\/[0-9a-f]+/.test(await ev('location.hash')), await ev('location.hash'));
check('no page errors', !errs.length, errs);
console.log(res.join('\n')); process.exit(res.some((r) => r.startsWith('FAIL')) ? 1 : 0);
