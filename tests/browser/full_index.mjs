// Manual browser check: Library > Full index (explanation dialog, build progress, size, Remove full index),
// and that every theme shows the buttons and the status.
//   node tests/browser/full_index.mjs <cdp-port> <entry-id> [base-url]
const [port, entry, base = 'http://localhost:4434'] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (k, v) => console.log(k.padEnd(28), typeof v === 'string' ? v : JSON.stringify(v).slice(0, 700));
const shot = async (name) => { if (!process.env.SHOTS) return; const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from(r.result.data, 'base64')); };
const buttons = (t) => `[...document.querySelectorAll('button')].filter((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
const fullSpans = () => ev(`[...document.querySelectorAll('.lib-full')].map((s) => s.textContent)`);
const entryApi = async () => (await fetch(`${base}/api/entries/${entry}`)).json();
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1500, height: 950, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: `${base}/#/library` }); await sleep(1500);

// every theme: buttons and status are there (selecting a cpinfo where a theme shows actions only for the selection)
for (const theme of ['panes', 'studio', 'cards', 'workbench', 'report', 'console', 'columns']) {
  await ev(`(() => { const s = document.getElementById('pref-theme'); s.value = '${theme}'; s.dispatchEvent(new Event('change')); return true; })()`);
  await sleep(500);
  await ev(`(() => { const l = document.querySelector('.lib-line, .lib-card, tr.trow, .lib-row'); l && l.click(); return true; })()`); await sleep(300);
  log(`theme ${theme}`, { remove: await ev(`${buttons('Remove full index')}.length`), build: await ev(`${buttons('Full index')}.length`), status: (await fullSpans()).slice(0, 2) });
}
await ev(`(() => { const s = document.getElementById('pref-theme'); s.value = 'panes'; s.dispatchEvent(new Event('change')); return true; })()`); await sleep(600);

// remove it on the chosen cpinfo through the UI
const rowBtn = (t) => `[...document.querySelectorAll('tr')].find((r) => r.innerHTML.includes(${JSON.stringify(entry)}) || r.querySelector('a[href*="${entry}"]'))?.querySelectorAll('button')`;
const clickIn = (t) => ev(`(() => { const bs = ${rowBtn()}; const b = bs && [...bs].find((x) => x.textContent.trim() === ${JSON.stringify(t)}); if (!b) return false; b.click(); return true; })()`);
log('click Remove full index', await clickIn('Remove full index')); await sleep(400);
log('remove dialog', await ev(`document.querySelector('.dlg')?.innerText`));
await ev(`${buttons('Remove full index')}.find((b) => b.closest('.dlg')).click()`); await sleep(1200);
log('api after remove', (({ full_status, full_bytes }) => ({ full_status, full_bytes }))(await entryApi()));
log('row buttons now', await ev(`[...${rowBtn()}].map((b) => b.textContent)`));

// build it again
log('click Full index', await clickIn('Full index')); await sleep(400);
log('build dialog', await ev(`document.querySelector('.dlg')?.innerText`));
await shot('build-dialog');
await ev(`${buttons('Build full index')}[0].click()`);
const seen = new Set();
for (let i = 0; i < 80; i++) { (await fullSpans()).forEach((s) => seen.add(s.replace(/\d+%/, 'N%'))); if ((await entryApi()).full_status !== 'building') break; await sleep(150); }
await sleep(1800);
log('status texts seen', [...seen]);
log('api after build', (({ full_status, full_bytes }) => ({ full_status, full_bytes }))(await entryApi()));
log('row buttons now', await ev(`[...${rowBtn()}].map((b) => b.textContent)`));
log('status tooltip', await ev(`document.querySelector('.lib-full')?.title`));
await shot('library');
log('page errors', errs);
process.exit(0);
