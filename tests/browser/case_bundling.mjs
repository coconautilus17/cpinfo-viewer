// Manual browser check: in the Library, choose a cpinfo and several log collections at once with one case number.
// The cpinfo becomes one entry and the log collections join it (one entry in the Library, every log listed).
// Put the cpinfo first in the file list.
//   node tests/browser/case_bundling.mjs <cdp-port> <base-url> <case number> <cpinfo> <log archive> [...]   (SHOTS=<dir>)
const [port, base, caseNo, ...files] = process.argv.slice(2);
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
await cmd('Runtime.enable');
await cmd('DOM.enable');
await cmd('Network.setCacheDisabled', { cacheDisabled: true });
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/library` });
for (let i = 0; i < 40 && !(await ev(`!!document.querySelector('input[type=file][multiple]')`)); i++) await sleep(250);
// type the case number into the upload form, then give the file input every file at once
await ev(`(() => { const c = document.querySelector('input[aria-label="Case number"]');
  c.value = ${JSON.stringify(caseNo)}; c.dispatchEvent(new Event('input', { bubbles: true })); })()`);
const doc = await cmd('DOM.getDocument', { depth: -1 });
const node = await cmd('DOM.querySelector', { nodeId: doc.result.root.nodeId, selector: 'input[type=file][multiple]' });
const labels = new Set();
await cmd('DOM.setFileInputFiles', { files, nodeId: node.result.nodeId });
for (let i = 0; i < 400; i++) {
  const t = await ev(`(document.querySelector('.progress') || {}).parentElement ? document.querySelector('.progress').parentElement.textContent : ''`);
  if (t) labels.add(t.replace(/\s+/g, ' ').trim());
  const es = await (await fetch(`${base}/api/entries`)).json();
  if (es.length && es.every((e) => e.status === 'ready') && (es[0].attachments || []).length >= files.length - 1) break;
  await sleep(250);
}
const es = await (await fetch(`${base}/api/entries`)).json();
log('entries', es.map((e) => `${e.kind} ${e.case_number} ${e.filename}`));
log('attachments', (es[0] && es[0].attachments || []).map((a) => `${a.n} ${a.kind}`));
log('upload labels', [...labels].filter((l) => /added to|uploaded/.test(l)));
if (es.length !== 1) fail('expected one entry for the case');
if ((es[0].attachments || []).length !== files.length - 1) fail('not every log collection joined');
if (![...labels].some((l) => /logs added to/.test(l))) fail('no "logs added to" message');
await shot('library');
log('page errors', errs);
if (errs.length) fail('page errors');
ws.close();
