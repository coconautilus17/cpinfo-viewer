// Manual browser check: General info > Lines (show hidden lines with tick boxes, untick hides, tick shows again).
// Runs against the global profile, which ships Management Version hidden; use a throwaway CPV_GLOBAL_DIR.
//   node tests/browser/general_info_lines.mjs <cdp-port> <entry-id> [base-url]
const [port, entry, base = 'http://localhost:4434'] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (k, v) => console.log(k.padEnd(26), typeof v === 'string' ? v : JSON.stringify(v).slice(0, 600));
const btn = (t) => `[...document.querySelectorAll('.gi-head button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
const device = () => ev(`[...document.querySelectorAll('.gi-col')].find((c) => c.querySelector('h3').textContent === 'Device') ? [...[...document.querySelectorAll('.gi-col')].find((c) => c.querySelector('h3').textContent === 'Device').querySelectorAll('.lead')].map((l) => (l.querySelector('input') ? (l.querySelector('input').checked ? '[x] ' : '[ ] ') : '') + l.querySelector('span').textContent + '=' + l.querySelector('.v').textContent) : null`);
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: `${base}/#/library` }); await sleep(1200);
await ev(`localStorage.setItem('cpv.prefs', JSON.stringify({ profile: 'global', giOpen: true })); location.hash = '#/entry/${entry}'; location.reload(); true`);
for (let i = 0; i < 40 && !(await ev(`!!document.querySelector('.gi-col')`)); i++) await sleep(250);
await sleep(500);
log('device (normal)', await device());
await ev(`${btn('Lines')}.click()`); await sleep(800);
log('device (Lines)', await device());
log('hint', await ev(`document.querySelector('.gi-head').parentElement.querySelector('.muted[style]')?.textContent`));
await cmd('Page.captureScreenshot').then((r) => import('node:fs').then((fs) => fs.writeFileSync(process.env.SHOT || '/dev/null', Buffer.from(r.result.data, 'base64'))));
await ev(`(() => { const b = document.querySelector('[aria-label="Show Management Version"]'); b.checked = true; b.dispatchEvent(new Event('change')); return true; })()`); await sleep(1000);
await ev(`(() => { const b = document.querySelector('[aria-label="Show Kernel"]'); b.checked = false; b.dispatchEvent(new Event('change')); return true; })()`); await sleep(1000);
log('after show MV, hide Kernel', await device());
await ev(`${btn('Done')}.click()`); await sleep(400);
log('device (Done)', await device());
const p = await (await fetch(`${base}/api/profiles/global`)).json();
log('global info overrides', p.overrides.info.map((i) => `${i.label}${i.hidden ? ' (hidden)' : ''}`));
log('page errors', errs);
process.exit(0);
