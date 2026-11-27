// Manual browser check: builds a category in the editor (both pickers, Exclude, add-by-hand search, Save).
// Needs a profile named qc-cat-test (POST /api/profiles {"name":"qc-cat-test","copy_from":"default"}) and a library entry; delete the profile afterwards.
//   node tests/browser/category_editor.mjs 9333
const [port] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1500, height: 950, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'http://localhost:8460/#/library' }); await sleep(1500);
await ev(`localStorage.setItem('cpv.prefs', JSON.stringify({ profile: 'qc-cat-test', lastEntry: '' + (process.argv[3] || '') + '' })); location.hash = '#/categories'; location.reload(); true`);
for (let i = 0; i < 40 && !(await ev(`!!document.querySelector('.cat-list')`)); i++) await sleep(250);
await sleep(500);
const btnByText = (t) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
const setVal = (label, v) => ev(`(() => { const i = document.querySelector('[aria-label=${JSON.stringify(label)}]'); i.value = ${JSON.stringify(v)}; i.dispatchEvent(new Event('input')); return true; })()`);
const preview = () => ev(`(() => { const p = [...document.querySelectorAll('.cat-edit > .preview')].filter((x) => !x.classList.contains('pv-suggest'))[0]; return [...p.querySelectorAll('.pv-row')].map((r) => r.querySelector('.pv-name').textContent + ' [' + r.querySelector('.pv-why').textContent + ']'); })()`);
const count = () => ev(`document.querySelector('.cat-edit .row.between .mono.muted')?.textContent`);
const log = (k, v) => console.log(k.padEnd(34), typeof v === 'string' ? v : JSON.stringify(v).slice(0, 400));
log('New button', await ev(`(() => { const b = ${btnByText('+ New category')}; const r = b.getBoundingClientRect(); return b ? 'found, primary=' + b.classList.contains('primary') + ', y=' + Math.round(r.y) : 'missing'; })()`));
await ev(`${btnByText('+ New category')}.click()`); await sleep(500);
await setVal('Category name', 'QC SIC');
await setVal('Anywhere in the name', 'sic'); await sleep(900);
const anyw = await preview(); log('anywhere "sic"', `${await count()}: ` + anyw.filter((x) => /basic|xsd/i.test(x)).join(' ; '));
await setVal('Anywhere in the name', ''); await setVal('Whole words', 'sic'); await sleep(900);
const ww = await preview(); log('whole word "sic"', `${await count()}: has basic_types? ` + ww.some((x) => /basic_types/.test(x)));
log('whole word sample', ww.slice(0, 4));
// exclude the first auto pick
const first = ww[0];
await ev(`[...document.querySelectorAll('.pv-row')].find((r) => r.querySelector('.pv-name').textContent === ${JSON.stringify(first.split(' [')[0])}).querySelector('button').click()`); await sleep(900);
log('after Exclude', `${await count()}; excluded box: ` + JSON.stringify(await ev(`[...document.querySelectorAll('.cat-edit h2')].map((h) => h.textContent)`)));
// add by hand via search
await setVal('Search sections to add', 'cpca'); await sleep(700);
log('hand search "cpca"', await ev(`document.querySelector('.pv-suggest .pv-head b').textContent`));
await ev(`document.querySelector('.pv-suggest .pv-row button').click()`); await sleep(900);
log('after Add', `${await count()}; hand rules: ` + JSON.stringify(await ev(`[...document.querySelectorAll('.members .m span:first-child')].map((s) => s.textContent)`)));
await ev(`${btnByText('Save')}.click()`); await sleep(1200);
const saved = await (await fetch('http://localhost:8460/api/profiles/qc-cat-test')).json();
log('saved override', saved.overrides.categories.find((c) => c.name === 'QC SIC'));
log('page errors', errs);
process.exit(0);
