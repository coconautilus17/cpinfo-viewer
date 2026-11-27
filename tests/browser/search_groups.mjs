// Manual browser check: search results in two groups (file name matches, files containing it).
//   node tests/browser/search_groups.mjs 9333 "http://localhost:8460/s/<code>?theme=panes" cpm
const [port, url, q = 'cpm'] = process.argv.slice(2);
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
await ev(`(() => { const q = document.querySelector('.nav-search input.field'); q.value = ${JSON.stringify(q)}; q.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' })); })()`);
await sleep(1500);
console.log(JSON.stringify(await ev(`(() => {
  const groups = [...document.querySelectorAll('.hit-group')].map((g) => g.textContent);
  const names = []; let cur = null;
  for (const el of document.querySelector('.hits').children) {
    if (el.classList.contains('hit-group')) cur = el.querySelector('.lbl').textContent;
    else if (cur === 'File name matches' && names.length < 8) names.push(el.querySelector('.lbl').textContent + ' [marks:' + el.querySelectorAll('mark').length + ']');
  }
  return { info: document.querySelector('.nav-search .row.between > span').textContent, groups, names };
})()`), null, 1));
await ev(`document.querySelector('.hits .hit').click()`); await sleep(800);
console.log('opened tab:', await ev(`document.querySelector('.tab.on')?.textContent`));
console.log('errors', JSON.stringify(errs)); process.exit(0);
