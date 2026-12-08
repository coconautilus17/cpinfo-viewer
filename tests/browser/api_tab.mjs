// Manual browser check: the API tab (built from /api/openapi.json, filter), How to still renders, and the
// Categories editor saving through PUT /api/profiles/{name}/categories/{category} with base_version (and the
// 409 when another client saved in between).
// Needs a personal profile qc-api (POST /api/profiles {"name":"qc-api"}) and a library entry; delete it afterwards.
//   node tests/browser/api_tab.mjs <cdp-port> <entry-id> [base-url]
const [port, entry, base = 'http://localhost:4434'] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (k, v) => console.log(k.padEnd(28), typeof v === 'string' ? v : JSON.stringify(v).slice(0, 500));
const btnByText = (t) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
const setVal = (label, v) => ev(`(() => { const i = document.querySelector('[aria-label=${JSON.stringify(label)}]'); i.value = ${JSON.stringify(v)}; i.dispatchEvent(new Event('input')); return true; })()`);
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/api` }); await sleep(2000);
log('nav on', await ev(`document.querySelector('[data-nav].on')?.textContent`));
log('heading', await ev(`document.querySelector('.howto-body h1')?.textContent`));
log('contents', await ev(`[...document.querySelectorAll('.howto-toc a')].map((a) => a.textContent)`));
log('endpoints', await ev(`document.querySelectorAll('.api-op').length`));
log('start-here bullets', await ev(`document.querySelectorAll('#howto-api-start li').length`));
await setVal('Filter endpoints', 'categories base_version'); await sleep(200);
log('filter "categories base_version"', await ev(`[...document.querySelectorAll('.api-op:not(.hidden) .api-path')].map((x) => x.closest('.api-op').querySelector('.api-method').textContent + ' ' + x.textContent)`));
log('put category body', await ev(`[...document.querySelectorAll('.api-op')].find((o) => o.querySelector('.api-method').textContent === 'PUT' && o.querySelector('.api-path').textContent.endsWith('{category}'))?.querySelector('pre')?.textContent.split('\\n').slice(0, 6).join(' | ')`));
await cmd('Page.captureScreenshot').then((r) => import('node:fs').then((fs) => fs.writeFileSync(process.env.SHOT || '/dev/null', Buffer.from(r.result.data, 'base64'))));
await ev(`location.hash = '#/howto'; true`); await sleep(800);
log('howto heading', await ev(`document.querySelector('.howto-body h1')?.textContent`));
// categories editor: save through the per-category endpoint, then a stale save gets the 409
await ev(`localStorage.setItem('cpv.prefs', JSON.stringify({ profile: 'qc-api', lastEntry: ${JSON.stringify(entry)} })); location.hash = '#/categories'; location.reload(); true`);
for (let i = 0; i < 40 && !(await ev(`!!document.querySelector('.cat-list')`)); i++) await sleep(250);
await sleep(500);
await ev(`${btnByText('+ New category')}.click()`); await sleep(400);
await setVal('Category name', 'QC API'); await setVal('Whole words', 'sic'); await sleep(800);
await ev(`${btnByText('Save')}.click()`); await sleep(1200);
let p = await (await fetch(`${base}/api/profiles/qc-api`)).json();
log('saved', { version: p.version, cats: p.overrides.categories.map((c) => c.name) });
await fetch(`${base}/api/profiles/qc-api/categories/Other`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Other' }) });
await setVal('Whole words', 'sic, cpca'); await sleep(500);
await ev(`${btnByText('Save')}.click()`); await sleep(1000);
log('stale save toast', await ev(`[...document.querySelectorAll('.toast, [class*=toast]')].map((t) => t.textContent).join(' / ')`));
p = await (await fetch(`${base}/api/profiles/qc-api`)).json();
log('after stale save', { version: p.version, words: p.overrides.categories.find((c) => c.name === 'QC API').auto.words });
log('page errors', errs);
process.exit(0);
