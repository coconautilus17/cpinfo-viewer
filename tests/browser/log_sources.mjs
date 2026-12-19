// Manual browser check: log collections. The Library shows "Add logs" and the source chips; the Viewer lists the added
// logs (with × except on a collection's own upload) and finds a source's manifest section in the navigator.
//   node tests/browser/log_sources.mjs <cdp-port> <base-url> <cpinfo entry with sources> <collection entry>   (SHOTS=<dir>)
const [port, base, entry, coll] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shot = async (name) => { if (!process.env.SHOTS) return; const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from(r.result.data, 'base64')); };
const log = (k, v) => console.log(k.padEnd(26), typeof v === 'string' ? v : JSON.stringify(v));
const fail = (m) => { console.log('FAIL', m); process.exitCode = 1; };
const btns = (t) => `[...document.querySelectorAll('button')].filter((b) => b.textContent.trim() === ${JSON.stringify(t)}).length`;
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });

await cmd('Page.navigate', { url: `${base}/#/library` });
for (let i = 0; i < 40 && !(await ev(btns('Add logs'))); i++) await sleep(250);
const lib = await ev(`({ add: ${btns('Add logs')}, chips: [...document.querySelectorAll('.chip.lib-sme')].map((c) => c.textContent.trim()),
  drop: (document.querySelector('.lib-upload, .lib-hero, .lib-add') || document.body).textContent.includes('log collection') })`);
log('library', lib);
if (lib.add < 2) fail('Add logs missing on an entry');
if (!lib.chips.includes('Logs only') || !lib.chips.some((c) => /^\+4 log sources$/.test(c))) fail('source chips');
if (!lib.drop) fail('drop zone does not mention log collections');
await shot('library');

await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/entry/${entry}` });
for (let i = 0; i < 80 && !(await ev(`!!document.querySelector('.gi-logs')`)); i++) await sleep(250);
const v = await ev(`({ chips: [...document.querySelectorAll('.gi-logs .gi-log')].map((c) => c.querySelector('.gi-log-text').textContent),
  removes: document.querySelectorAll('.gi-logs .gi-log-x').length, add: ${btns('Add logs')},
  src: [...document.querySelectorAll('.nav .label, .tree .label, [class*=nav] span')].some((n) => n.textContent.startsWith('Source 2: CPUSE')) })`);
log('viewer, cpinfo', v);
if (v.chips.length !== 4 || v.removes !== 4 || v.add !== 1) fail('viewer source list');
await shot('viewer');

await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/entry/${coll}` });
for (let i = 0; i < 80 && !(await ev(`!!document.querySelector('.gi-logs')`)); i++) await sleep(250);
const c = await ev(`({ chips: [...document.querySelectorAll('.gi-logs .gi-log')].map((c) => c.querySelector('.gi-log-text').textContent),
  removes: document.querySelectorAll('.gi-logs .gi-log-x').length, label: document.querySelector('.gi-logs h3').textContent,
  host: document.querySelector('.gi-host').textContent })`);
log('viewer, collection', c);
if (c.chips.length !== 1 || c.removes !== 0 || c.label !== 'Logs in this entry') fail('collection source list');
await shot('collection');
log('page errors', errs);
if (errs.length) fail('page errors');
ws.close();
