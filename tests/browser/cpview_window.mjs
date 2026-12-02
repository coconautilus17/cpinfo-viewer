// Manual browser check: CPView shared time window (picker, span, scrollbar, wheel) and the close-up.
//   node tests/browser/cpview_window.mjs 9333 http://127.0.0.1:4436 <cpview entry id> /tmp/shots-prefix
const [port, base, eid, shots] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; return r.exceptionDetails ? 'EXC ' + r.exceptionDetails.exception?.description : r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shot = async (name) => { const s = await cmd('Page.captureScreenshot', { format: 'png' }); (await import('node:fs')).writeFileSync(`${shots}-${name}.png`, Buffer.from(s.result.data, 'base64')); };
await cmd('Runtime.enable'); await cmd('Network.enable'); await cmd('Network.setCacheDisabled', { cacheDisabled: true });
await cmd('Emulation.setDeviceMetricsOverride', { width: 1500, height: 950, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(300);
await cmd('Page.navigate', { url: `${base}/#/entry/${eid}` });
for (let i = 0; i < 100 && !(await ev(`!!document.querySelector('.chart-box svg.chart')`)); i++) await sleep(100);
const win = () => ev(`(() => { const [f, t] = document.querySelectorAll('.cpv-time input[type=datetime-local]'); return f.value + ' .. ' + t.value + ' | ' + document.querySelector('.cpv-bar .mono.muted:last-child, .cpv-bar span:last-child').textContent; })()`);
const thumb = () => ev(`(() => { const t = document.querySelector('.cpv-thumb'); return t.style.left + ' w ' + t.style.width; })()`);
console.log('start   ', await win(), '| thumb', await thumb());
await ev(`(() => { const s = document.querySelector('.cpv-time select'); s.value = '86400'; s.dispatchEvent(new Event('change')); })()`); await sleep(1500);
console.log('1 day   ', await win(), '| thumb', await thumb());
await ev(`(() => { const [f, t] = document.querySelectorAll('.cpv-time input[type=datetime-local]'); f.value = f.min.slice(0, 11) + '06:00'; t.value = f.min.slice(0, 11) + '09:30'; t.dispatchEvent(new Event('change')); })()`); await sleep(1500);
console.log('picker  ', await win(), '| thumb', await thumb());
// scrollbar: drag the thumb 200 px to the right
const tb = await ev(`(() => { const r = document.querySelector('.cpv-thumb').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
await cmd('Input.dispatchMouseEvent', { type: 'mousePressed', x: tb[0], y: tb[1], button: 'left', clickCount: 1 });
await cmd('Input.dispatchMouseEvent', { type: 'mouseMoved', x: tb[0] + 200, y: tb[1], button: 'left' });
await cmd('Input.dispatchMouseEvent', { type: 'mouseReleased', x: tb[0] + 200, y: tb[1], button: 'left', clickCount: 1 });
await sleep(1500);
console.log('dragged ', await win(), '| thumb', await thumb());
// wheel on the first chart: plain wheel scrolls the page (window unchanged), Ctrl zooms, Shift pans
const cb = await ev(`(() => { const r = document.querySelector('.chart-box svg').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
await cmd('Input.dispatchMouseEvent', { type: 'mouseWheel', x: cb[0], y: cb[1], deltaX: 0, deltaY: 100 }); await sleep(900);
console.log('wheel   ', await win());
await cmd('Input.dispatchMouseEvent', { type: 'mouseWheel', x: cb[0], y: cb[1], deltaX: 0, deltaY: -100, modifiers: 2 }); await sleep(900);
console.log('ctrl+w  ', await win());
await cmd('Input.dispatchMouseEvent', { type: 'mouseWheel', x: cb[0], y: cb[1], deltaX: 0, deltaY: 200, modifiers: 8 }); await sleep(1500);
console.log('shift+w ', await win());
await shot('page');
// close-up
await ev(`document.querySelector('.chart-card button[aria-label="Close-up"]').click()`); await sleep(2000);
console.log('closeup ', await ev(`(() => { const c = document.querySelector('.cpv-close'); return c ? c.querySelector('svg.chart').getAttribute('height') + 'px tall, legend ' + c.querySelectorAll('.cpv-leg').length : 'none'; })()`));
const ob = await ev(`(() => { const r = document.querySelector('.cpv-close svg').getBoundingClientRect(); return [r.left + r.width * 0.3, r.top + r.height / 2]; })()`);
await cmd('Input.dispatchMouseEvent', { type: 'mouseWheel', x: ob[0], y: ob[1], deltaX: 0, deltaY: -100 }); await sleep(1500);
console.log('cu wheel', await ev(`(() => { const [f, t] = document.querySelectorAll('.cpv-close input[type=datetime-local]'); return f.value + ' .. ' + t.value; })()`), '| page', await win());
await ev(`(() => { const f = document.querySelector('.cpv-close .cpv-filter input'); f.value = '0-3'; f.dispatchEvent(new Event('input')); })()`); await sleep(800);
await shot('closeup');
await cmd('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }); await sleep(500);
console.log('after esc', await ev(`!!document.querySelector('.cpv-close')`), '| page filter', await ev(`document.querySelector('.chart-card .cpv-filter input').value`), await ev(`document.querySelector('.chart-card .cpv-filter .muted').textContent`));
console.log('errors', JSON.stringify(errs)); process.exit(0);
