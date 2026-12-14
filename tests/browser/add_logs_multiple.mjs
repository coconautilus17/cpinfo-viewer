// Manual browser check: Add logs with several files picked at once, from the Viewer header. The entry re-indexes once
// and lists every file. Takes the files through the real file chooser (CDP file-chooser interception).
//   node tests/browser/add_logs_multiple.mjs <cdp-port> <base-url> <entry-id> <file> [<file>...]   (SHOTS=<dir>)
const [port, base, entry, ...files] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = []; let chooser = null;
ws.addEventListener('message', (m) => {
  const d = JSON.parse(m.data);
  if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description);
  if (d.method === 'Page.fileChooserOpened') chooser = d.params;
  if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); }
});
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shot = async (name) => { if (!process.env.SHOTS) return; const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from(r.result.data, 'base64')); };
const log = (k, v) => console.log(k.padEnd(26), typeof v === 'string' ? v : JSON.stringify(v));
const fail = (m) => { console.log('FAIL', m); process.exitCode = 1; };
const btn = (t) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
await cmd('Runtime.enable');
await cmd('Page.enable');
await cmd('DOM.enable');
await cmd('Page.setInterceptFileChooserDialog', { enabled: true });
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: `${base}/#/entry/${entry}` });
for (let i = 0; i < 80 && !(await ev(`!!${btn('Add logs')}`)); i++) await sleep(250);
const reindexes = [];
const t0 = Date.now();
// a real click: a file chooser needs a user gesture
const at = await ev(`(() => { const r = ${btn('Add logs')}.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
for (const type of ['mousePressed', 'mouseReleased']) await cmd('Input.dispatchMouseEvent', { type, x: at.x, y: at.y, button: 'left', clickCount: 1 });
for (let i = 0; i < 40 && !chooser; i++) await sleep(100);
if (!chooser) { fail('no file chooser opened'); process.exit(); }
log('chooser mode', chooser.mode);
if (chooser.mode !== 'selectMultiple') fail('the picker takes one file only');
await cmd('DOM.setFileInputFiles', { files, backendNodeId: chooser.backendNodeId });
// watch the entry: it should go indexing once, then ready with every file listed
let last = 'ready';
for (let i = 0; i < 600; i++) {
  const e = await (await fetch(`${base}/api/entries/${entry}`)).json();
  if (e.status !== last) { reindexes.push(e.status); last = e.status; }
  if (e.status === 'ready' && (e.attachments || []).length >= files.length) break;
  if (e.status === 'failed') { fail('entry failed: ' + e.error); break; }
  await sleep(250);
}
const e = await (await fetch(`${base}/api/entries/${entry}`)).json();
log('status changes', reindexes);
log('attachments', (e.attachments || []).map((a) => `${a.n} ${a.kind}`));
log('seconds', Math.round((Date.now() - t0) / 1000));
if ((e.attachments || []).length !== files.length) fail('not every file was added');
if (reindexes.filter((s) => s === 'indexing').length !== 1) fail('expected exactly one re-index');
for (let i = 0; i < 80 && (await ev(`document.querySelectorAll('.gi-attached .chip').length`)) < files.length; i++) await sleep(250);
log('viewer chips', await ev(`document.querySelectorAll('.gi-attached .chip').length`));
await shot('after');
log('page errors', errs);
if (errs.length) fail('page errors');
ws.close();
