// Manual browser check: the Regex search button (Enter-only, file names, content hits, bad pattern, Ctrl+F).
//   node tests/browser/search_regex.mjs <cdp-port> "http://localhost:4434/#/entry/<id>"
const [port, url] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (k, v) => console.log(k.padEnd(30), typeof v === 'string' ? v : JSON.stringify(v));
const state = () => ev(`(() => {
  const q = document.querySelector('.nav-search input.field');
  const on = [...document.querySelectorAll('.nav-search button.on')].map((b) => b.textContent);
  const groups = [...document.querySelectorAll('.hit-group')].map((g) => g.textContent);
  const marks = [...document.querySelectorAll('.hits mark')].slice(0, 4).map((m) => m.textContent);
  return { on, mono: q.classList.contains('mono'), placeholder: q.placeholder,
    info: document.querySelector('.nav-search .row.between > span').textContent, groups, marks };
})()`);
const type = (v, enter) => ev(`(() => { const q = document.querySelector('.nav-search input.field'); q.value = ${JSON.stringify(v)};
  q.dispatchEvent(new Event('input')); ${enter ? "q.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));" : ''} return true; })()`);
const click = (t) => ev(`[...document.querySelectorAll('.nav-search button')].find((b) => b.textContent === ${JSON.stringify(t)}).click()`);
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 950, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url });
for (let i = 0; i < 60 && !(await ev(`!!document.querySelector('.nav-search')`)); i++) await sleep(250);
await sleep(600);
await click('Regex'); await sleep(300);
log('Regex mode, empty', await state());
await type('(?i)fwk.*start', false); await sleep(1200);
log('typed, no Enter (no search)', (await state()).info || '(nothing)');
await type('(?i)fwk.*start', true); await sleep(2500);
log('Enter', await state());
await type('cpstart_\\w+\\.log', true); await sleep(2500);
log('file-name regex', await state());
await type('(unclosed', true); await sleep(1500);
log('bad pattern', (await state()).info);
await type('(?i)fwk.*start', true); await sleep(2500);
await ev(`[...document.querySelectorAll('.hits .hit')].find((x) => !x.closest('.hit-group')).click()`); await sleep(1500);
await ev(`(() => { const f = document.querySelector('[aria-label="Find in section"]'); f.value = 'fwk_\\\\w+'; f.dispatchEvent(new Event('input')); f.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' })); return true; })()`); await sleep(2000);
log('Ctrl+F in regex mode', await ev(`({ pos: document.querySelector('[aria-label="Find in section"]').parentElement.querySelector('span.mono')?.textContent, marks: [...document.querySelectorAll('mark')].filter((m) => !m.closest('.hits')).slice(0, 3).map((m) => m.textContent) })`));
await click('Word'); await sleep(300);
log('back to Word', (await state()).on);
if (process.env.SHOTS) { await click('Regex'); await type('(?i)fwk.*start', true); await sleep(2500); const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/search-regex.png`, Buffer.from(r.result.data, 'base64')); }
console.log('errors', JSON.stringify(errs)); process.exit(0);
