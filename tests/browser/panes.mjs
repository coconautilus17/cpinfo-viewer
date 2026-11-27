// Manual browser check (needs a running server and headless Chrome with --remote-debugging-port):
//   chrome --headless=new --remote-debugging-port=9333 --user-data-dir=/tmp/x about:blank &
//   node tests/browser/panes.mjs 9333 "http://localhost:8460/s/<share code with a policy tab>?theme=panes"
// Drive headless Chrome over CDP: drag splitters, resize the window, check sizes follow.
const [port, url] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map();
const pageErrors = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') pageErrors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expr) => (await cmd('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true })).result.result.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const size = async (w, h = 950) => { await cmd('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false }); await sleep(400); };
const rect = (sel) => ev(`(() => { const r = document.querySelector(${JSON.stringify(sel)})?.getBoundingClientRect(); return r && { x: r.x, w: Math.round(r.width) }; })()`);
const drag = async (sel, dx) => {
  const r = await ev(`(() => { const r = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
  const m = (type, x) => cmd('Input.dispatchMouseEvent', { type, x, y: r.y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1 });
  await m('mousePressed', r.x); for (let i = 1; i <= 10; i++) await m('mouseMoved', r.x + dx * i / 10); await m('mouseReleased', r.x + dx); await sleep(200);
};
const out = [];
const check = (name, ok, info) => { out.push(`${ok ? 'PASS' : 'FAIL'} ${name}  ${JSON.stringify(info)}`); };
await cmd('Page.enable'); await cmd('Runtime.enable');
await ev(`localStorage.removeItem('cpv.prefs')`);
await size(1440); await cmd('Page.navigate', { url });
for (let i = 0; i < 60 && !(await ev(`!!document.querySelector('.nav-pane')`)); i++) await sleep(250);
await sleep(800);
// 1. defaults are fluid: nav at 1440 vs 2400
const n1440 = await rect('.nav-pane'); await size(2400); const n2400 = await rect('.nav-pane');
check('nav default grows with window', n2400.w > n1440.w, { n1440: n1440.w, n2400: n2400.w });
await size(1440);
// 2. drag nav +200, then the saved fraction scales with the window
await drag('.viewer > .splitter', 200); const nd = await rect('.nav-pane');
check('nav drag', Math.abs(nd.w - (n1440.w + 200)) <= 3, { before: n1440.w, after: nd.w });
await size(2160); const nScaled = await rect('.nav-pane');
check('dragged nav keeps its proportion', Math.abs(nScaled.w / 2160 - nd.w / 1440) < 0.01, { at1440: nd.w, at2160: nScaled.w });
// 3. cannot squeeze the main pane below its minimum
await size(1440); await drag('.viewer > .splitter', 2000); const main = await rect('.main-pane'); const nav = await rect('.nav-pane');
const rest = Math.round(main.x + main.w - (nav.x + nav.w));
check('everything right of the navigator keeps 360px', rest >= 359, { rest, main: main.w });
// 4. double-click resets to default
await ev(`document.querySelector('.viewer > .splitter').dispatchEvent(new MouseEvent('dblclick', { bubbles: true }))`); await sleep(200);
const nr = await rect('.nav-pane'); check('double-click resets', Math.abs(nr.w - n1440.w) <= 2, { reset: nr.w, default: n1440.w });
// 5. policy panes: drag the object-list handle, layout stacks when narrow
await drag('.pol > .pol-h2', -120); const pl = await rect('.pol-list'); const pd = await rect('.pol-detail');
check('policy list drag', pl && pd && pd.w > 300, { list: pl?.w, detail: pd?.w });
await size(1000); const narrow = await ev(`document.querySelector('.pol').classList.contains('narrow')`);
const pl2 = await rect('.pol-list'), pd2 = await rect('.pol-detail');
check('policy stacks when narrow', narrow && Math.abs(pl2.x - pd2.x) < 2, { narrow, list: pl2, detail: pd2 });
await size(2400); const wide = await ev(`document.querySelector('.pol').classList.contains('narrow')`);
check('policy side by side when wide', !wide, { wide: !wide });
// 6. keyboard
await size(1440); const k0 = await rect('.nav-pane');
await ev(`document.querySelector('.viewer > .splitter').focus()`);
await cmd('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 }); await sleep(150);
const k1 = await rect('.nav-pane'); check('arrow key resizes', k1.w > k0.w, { before: k0.w, after: k1.w });
check('no page errors', !pageErrors.length, pageErrors.slice(0, 3));
console.log(out.join('\n'));
ws.close(); process.exit(out.some((l) => l.startsWith('FAIL')) ? 1 : 0);
