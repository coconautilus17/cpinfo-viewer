// Manual browser check: several files chosen at once all get the nickname and case number typed before the choice.
//   node tests/browser/upload_batch.mjs 9333 http://127.0.0.1:4436 /path/a.info /path/b.info.gz
const [port, base, ...files] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result?.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await cmd('Runtime.enable'); await cmd('DOM.enable'); await cmd('Network.enable'); await cmd('Network.setCacheDisabled', { cacheDisabled: true });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(300); await cmd('Page.navigate', { url: base + '/#/library' }); await sleep(2500);
await ev(`(() => { for (const [l, v] of [['Nickname', 'batch nick'], ['Case number', '6-0001']]) { const f = document.querySelector('input[aria-label="' + l + '"]'); f.value = v; } })()`);
const doc = await cmd('DOM.getDocument', {});
const q = await cmd('DOM.querySelector', { nodeId: doc.result.root.nodeId, selector: 'input[type=file]' });
await cmd('DOM.setFileInputFiles', { nodeId: q.result.nodeId, files });
for (let i = 0; i < 60; i++) { await sleep(1000); const es = await (await fetch(base + '/api/entries')).json(); if (es.filter((e) => e.case_number === '6-0001').length >= files.length || i === 59) break; }
const es = await (await fetch(base + '/api/entries')).json();
for (const e of es) console.log(e.filename.padEnd(16), JSON.stringify(e.nickname), JSON.stringify(e.case_number));
console.log('fields after', await ev(`[...document.querySelectorAll('input[aria-label="Nickname"], input[aria-label="Case number"]')].map((f) => f.value).join('|')`));
console.log('errors', JSON.stringify(errs)); process.exit(0);
