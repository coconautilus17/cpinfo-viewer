// Manual browser check: CPView load and hover cost with many cores (a 64-core, month-long DB uploaded as an entry).
//   node tests/browser/cpview_perf.mjs 9333 http://127.0.0.1:4436 <entry id>
const [port, base, eid] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; return r.exceptionDetails ? 'EXC ' + r.exceptionDetails.exception?.description : r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await cmd('Runtime.enable'); await cmd('Network.enable'); await cmd('Network.setCacheDisabled', { cacheDisabled: true });
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(300);
const t0 = Date.now();
await cmd('Page.navigate', { url: `${base}/#/entry/${eid}` });
// tick every per-core preset, then wait until every chart has drawn
for (let i = 0; i < 80 && !(await ev(`!!document.querySelector('.cpv-side input[type=checkbox]')`)); i++) await sleep(100);
await ev(`[...document.querySelectorAll('.cpv-side label.trow')].filter((l) => /Overall|User|System|Disk/.test(l.textContent)).forEach((l) => { const b = l.querySelector('input'); if (!b.checked) b.click(); })`);
const t1 = Date.now();
let n = 0;
for (let i = 0; i < 300; i++) { n = await ev(`document.querySelectorAll('.chart-box svg.chart').length`); const want = await ev(`document.querySelectorAll('.chart-box').length`); if (n && n === want) break; await sleep(100); }
console.log('charts', n, 'first paint after tick', Date.now() - t1, 'ms (page', t1 - t0, 'ms)');
console.log('points drawn', await ev(`[...document.querySelectorAll('svg.chart polyline')].reduce((a, p) => a + p.points.numberOfItems, 0)`));
// hover: 40 pointer moves across the first chart, timed inside the page
console.log('hover 40 moves', await ev(`(() => { const svg = document.querySelector('svg.chart'); const r = svg.getBoundingClientRect(); const t = performance.now();
  for (let i = 0; i < 40; i++) svg.dispatchEvent(new PointerEvent('pointermove', { clientX: r.left + 80 + i * 20, clientY: r.top + 50, bubbles: true }));
  return Math.round(performance.now() - t) + ' ms'; })()`));
console.log('errors', JSON.stringify(errs)); process.exit(0);
