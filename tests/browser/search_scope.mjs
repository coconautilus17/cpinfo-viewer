// Manual browser check: the search-scope checkbox (label, disabled state, placeholder, hit counts).
//   node tests/browser/search_scope.mjs 9333 "http://localhost:4434/s/<code>?theme=panes"
const [port, url] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 950, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url });
for (let i = 0; i < 60 && !(await ev(`!!document.querySelector('.nav-search')`)); i++) await sleep(250);
await sleep(600);
const show = async (step) => console.log(step.padEnd(28), JSON.stringify(await ev(`({ label: document.querySelector('.nav-search label.check').textContent, disabled: document.querySelector('.nav-search input[type=checkbox]').disabled, placeholder: document.querySelector('.nav-search input.field').placeholder, info: document.querySelector('.nav-search .row.between > span').textContent })`)));
const type = async (text) => { await ev(`(() => { const q = document.querySelector('.nav-search input.field'); q.value = ${JSON.stringify(text)}; q.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' })); })()`); await sleep(900); };
const tick = async (name) => { await ev(`[...document.querySelectorAll('.trow')].find((r) => r.querySelector('.lbl')?.textContent === ${JSON.stringify(name)}).querySelector('input').click()`); await sleep(900); };
await show('nothing ticked');
await type('eth0'); await show('search eth0, none ticked');
await tick('Health'); await show('ticked Health');
await ev(`document.querySelector('.nav-search input[type=checkbox]').click()`); await sleep(900); await show('scope switched off');
await ev(`document.querySelector('.nav-search input[type=checkbox]').click()`); await sleep(900); await show('scope back on');
console.log('errors', JSON.stringify(errs)); process.exit(0);
