// Manual browser check: a shared view whose Show was on a VS the entry no longer has comes back on Everything.
//   node tests/browser/vsx_stale_part.mjs <cdp-port> <base-url> <vsx-entry-id>
// A shared view whose Show was on VS 9 (not in the entry): the navigator must not come up empty.
const [port, base, entry] = process.argv.slice(2);
const r = await (await fetch(`${base}/api/shares`, { method: 'POST', headers: { 'content-type': 'application/json' },
  body: JSON.stringify({ entry, state: { tabs: [], active: 0, ticked: [], part: 9, domain: null } }) })).json();
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((ok) => ws.addEventListener('open', ok));
let id = 0; const wait = new Map();
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((ok) => { const i = ++id; wait.set(i, ok); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true })).result.result.value;
await cmd('Page.navigate', { url: 'about:blank' }); await new Promise((ok) => setTimeout(ok, 200));
await cmd('Page.navigate', { url: `${base}${r.url}` });
await new Promise((ok) => setTimeout(ok, 5000));
const rows = await ev(`document.querySelectorAll('.nav-scroll .trow').length`);
const sel = await ev(`document.querySelector('.nav-domain select') && document.querySelector('.nav-domain select').value`);
console.log({ rows, sel });
console.log(rows > 0 && sel === '*' ? 'OK' : 'FAIL');
ws.close();
