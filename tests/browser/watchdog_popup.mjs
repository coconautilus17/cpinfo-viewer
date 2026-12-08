// Manual browser check: the "server was restarted" pop-up. Start a server with CPV_WATCHDOG_SECONDS=3, open the
// Library in Chrome (remote debugging on DEBUG_PORT), make the server hang, and the pop-up must appear once.
//   node tests/browser/watchdog_popup.mjs DEBUG_PORT SERVER_PORT HANG_PATH [SCREENSHOT.png]
// HANG_PATH: a request that hangs the server, e.g. a table preview_rule with regex (a+)+$ on a line of 34 a's and a "!".
import { writeFileSync } from 'node:fs';
const [port, server, hangPath, shot] = process.argv.slice(2);
const base = `http://127.0.0.1:${server}`;
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const dlg = () => ev(`document.querySelector('.dlg')?.innerText || ''`);
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1300, height: 850, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: base + '/#/library' }); await sleep(1500);
await ev(`localStorage.removeItem('cpv.incidents.seen'); true`);
console.log('before hang, dialog:', JSON.stringify(await dlg()));
fetch(base + hangPath).catch(() => {});
let text = '';
for (let i = 0; i < 90 && !(text = await dlg()); i++) await sleep(1000);   // the page checks every 30 s
console.log('pop-up:\n' + text);
if (shot) writeFileSync(shot, Buffer.from((await cmd('Page.captureScreenshot', { format: 'png' })).result.data, 'base64'));
await ev(`[...document.querySelectorAll('.dlg button')].find((b) => b.textContent === 'OK').click(); true`);
await cmd('Page.reload'); await sleep(2500);
console.log('after OK and reload, dialog:', JSON.stringify(await dlg()));
console.log('page errors:', errs.length ? errs : 'none');
process.exit(0);
