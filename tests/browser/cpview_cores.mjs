// Manual browser check: CPView core filter and legend toggles on a per-core chart (share link with a split series).
//   node tests/browser/cpview_cores.mjs 9333 "http://localhost:4434/s/<code>" /tmp/out.png
const [port, url, out] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result?.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await cmd('Runtime.enable'); await cmd('Emulation.setDeviceMetricsOverride', { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url });
for (let i = 0; i < 40 && !(await ev(`!!document.querySelector('.cpv-filter:not(.hidden) input')`)); i++) await sleep(250);
const st = () => ev(`(() => { const c = document.querySelector('.cpv-filter:not(.hidden)').closest('.chart-card'); return { count: c.querySelector('.cpv-filter .muted').textContent, lines: c.querySelectorAll('svg path, svg polyline').length, off: [...c.querySelectorAll('.cpv-leg.off')].map((x) => x.textContent) }; })()`);
console.log('label  ', await ev(`document.querySelector('.cpv-filter:not(.hidden) label').textContent`));
console.log('start  ', JSON.stringify(await st()));
await ev(`(() => { const f = document.querySelector('.cpv-filter:not(.hidden) input'); f.value = '0-3'; f.dispatchEvent(new Event('input')); })()`); await sleep(600);
console.log('0-3    ', JSON.stringify(await st()));
await ev(`[...document.querySelectorAll('.cpv-leg')].find((x) => x.textContent === '2').click()`); await sleep(400);
console.log('hide 2 ', JSON.stringify(await st()));
await ev(`(() => { const f = document.querySelector('.cpv-filter:not(.hidden) input'); f.value = '!0'; f.dispatchEvent(new Event('input')); })()`); await sleep(600);
console.log('!0     ', JSON.stringify(await st()));
await ev(`(() => { const f = document.querySelector('.cpv-filter:not(.hidden) input'); f.value = '4-7'; f.dispatchEvent(new Event('input')); })()`); await sleep(600);
const shot = await cmd('Page.captureScreenshot', { format: 'png' });
(await import('node:fs')).writeFileSync(out, Buffer.from(shot.result.data, 'base64'));
console.log('errors ', JSON.stringify(errs)); process.exit(0);
