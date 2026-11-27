// Manual browser check: replays clicks/ticks in the Columns theme and prints each column, the tabs and every click target.
//   node tests/browser/columns.mjs 9333 "http://localhost:8460/s/<code>?theme=columns" '[[0,"Health",1],[1,"Interfaces"],[2,"ethtool"],[1,"Disk and storage"]]'  (third item 1 = click the tick circle)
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
for (let i = 0; i < 60 && !(await ev(`!!document.querySelector('.cols')`)); i++) await sleep(250);
await sleep(600);
const state = () => ev(`[...document.querySelectorAll('.cols > .col')].map((c) => [...c.querySelectorAll('.trow')].map((r) => (r.classList.contains('sel') ? '*' : '') + (r.classList.contains('on') ? '+' : '') + r.querySelector('.lbl')?.textContent).slice(0, 8).join(' | '))`);
// real mouse click on a row by label, in column n
const click = async (n, label, box) => {
  const p = await ev(`(() => { const c = document.querySelectorAll('.cols > .col')[${n}]; const r = [...c.querySelectorAll('.trow')].find((r) => r.querySelector('.lbl')?.textContent === ${JSON.stringify(label)}); if (!r) return null; r.scrollIntoView({block:'center'}); const b = (${box ? 'true' : 'false'} ? r.querySelector('input') : r.querySelector('.lbl')).getBoundingClientRect(); return { x: b.x + 5, y: b.y + b.height / 2 }; })()`);
  if (!p) { console.log(`  (no row "${label}" in column ${n})`); return; }
  console.log('   at', JSON.stringify(p), 'hit:', await ev(`(() => { const e = document.elementFromPoint(${p.x}, ${p.y}); return e ? e.tagName + '.' + e.className + ' "' + (e.textContent||'').slice(0,30) + '" in col ' + [...document.querySelectorAll('.cols > .col')].indexOf(e.closest('.col')) : 'none'; })()`));
  for (const type of ['mousePressed', 'mouseReleased']) await cmd('Input.dispatchMouseEvent', { type, x: p.x, y: p.y, button: 'left', buttons: 1, clickCount: 1 });
  await sleep(500);
  console.log('   log:', JSON.stringify(await ev('__log.splice(0)')));
};
const steps = JSON.parse(process.argv[4]);
await ev(`window.__log = []; for (const t of ['mousedown','mouseup','click']) document.addEventListener(t, (e) => __log.push(t + ':' + (e.target.className||e.target.tagName) + ':' + (e.target.textContent||'').slice(0,20)), true);
new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) if (n.classList && n.classList.contains('cols')) __log.push('REBUILD cols'); }).observe(document.body, { childList: true, subtree: true }); true`);
console.log('start', JSON.stringify(await state()));
for (const [n, label, box] of steps) { const tabBefore = 0; await click(n, label, box); console.log(`${box ? 'TICK' : 'click'} [${n}] ${label}  ticked=` + JSON.stringify(await ev(`[...document.querySelectorAll('.cols > .col')[0].querySelectorAll('input:checked')].map((i) => i.closest('.trow').querySelector('.lbl').textContent)`))); (await state()).forEach((c, i) => console.log(`   col${i}: ${c}`)); console.log('   tabs: ' + await ev(`[...document.querySelectorAll('.tab')].map((t) => (t.classList.contains('on')||t.getAttribute('aria-selected')==='true' ? '*' : '') + t.textContent).join(' | ')`) + '   toolbar: ' + await ev(`document.querySelector('.toolbar')?.textContent.slice(0,80)`)); }
console.log('errors', JSON.stringify(errs));
process.exit(0);
