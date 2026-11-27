// Manual browser check: a browser remembering a removed profile falls back to global; shared note; buttons.
//   node tests/browser/global_profile.mjs 9333 /tmp/out.png
const [port, out] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result?.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1500, height: 900, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'http://localhost:8460/#/library' }); await sleep(1200);
// a browser still set to the old personal profile
await ev(`localStorage.setItem('cpv.prefs', JSON.stringify({ profile: 'alice' })); location.hash = '#/categories'; location.reload(); true`);
await sleep(2500);
console.log('selected profile:', await ev(`document.getElementById('pref-profile').selectedOptions[0].textContent`));
console.log('options:', await ev(`[...document.getElementById('pref-profile').options].map((o) => o.textContent).join(' | ')`));
console.log('note:', await ev(`document.querySelector('.cat-list .note')?.textContent`));
console.log('profile buttons:', await ev(`[...document.querySelectorAll('.cat-list .btn')].map((b) => b.textContent).join(', ')`));
await ev(`[...document.querySelectorAll('.cat-item')].find((x) => x.firstChild.textContent === 'SIC')?.click()`); await sleep(1200);
console.log('SIC whole words:', await ev(`document.querySelector('[aria-label="Whole words"]').value`), '| placeholder anywhere:', await ev(`document.querySelector('[aria-label="Anywhere in the name"]').placeholder`));
const shot = await cmd('Page.captureScreenshot', { format: 'png' });
(await import('node:fs')).writeFileSync(out, Buffer.from(shot.result.data, 'base64'));
console.log('errors', JSON.stringify(errs)); process.exit(0);
