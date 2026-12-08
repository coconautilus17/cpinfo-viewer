// Manual browser check: an MDS cpinfo from the collection script (domain picker, scoped sections, search and
// topology), plus SmartEvent attachments in the library and the viewer header.
//   node tests/browser/mds_domains.mjs <cdp-port> <base-url> <entry-id> <domain>   (SHOTS=<dir> saves screenshots)
const [port, base, entry, domain] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (k, v) => console.log(k.padEnd(24), typeof v === 'string' ? v : JSON.stringify(v));
const shot = async (name) => { if (!process.env.SHOTS) return; const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from(r.result.data, 'base64')); };
const fail = (msg) => { console.log('FAIL', msg); process.exitCode = 1; };
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 950, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/entry/${entry}` });
for (let i = 0; i < 80 && !(await ev(`!!document.querySelector('.nav-domain select')`)); i++) await sleep(250);
const options = await ev(`[...document.querySelectorAll('.nav-domain option')].map((o) => [o.value, o.disabled])`);
log('picker options', options);
if (!options || !options.some(([v, dis]) => v === domain && !dis)) fail('domain not offered');
const sections = () => ev(`(async () => { const r = await fetch('/api/entries/${entry}/tree'); const t = await r.json(); const m = new Map();
  const walk = (ns) => { for (const n of ns) { if (n.id !== null) m.set(n.id, n.path || n.name); walk(n.children || []); } }; walk(t); return [...m]; })()`);
const all = new Map(await sections());
// pick the domain
await ev(`(() => { const s = document.querySelector('.nav-domain select'); s.value = ${JSON.stringify(domain)}; s.dispatchEvent(new Event('change')); return true; })()`);
await sleep(500);
// open every folder of All sections so all leaf rows render, then check each row's section
const expandAll = `(async () => { for (let k = 0; k < 12; k++) { const closed = [...document.querySelectorAll('.nav-scroll .trow .tw')].filter((x) => x.textContent === '▸'); if (!closed.length) break; closed.forEach((x) => x.click()); await new Promise((r) => setTimeout(r, 120)); } return true; })()`;
await ev(expandAll);
const titles = await ev(`[...document.querySelectorAll('.nav-scroll .trow')].map((r) => r.title).filter((t) => t && t.startsWith('/'))`);
const outside = titles.filter((t) => !t.includes(`/customers/${domain}/`) && !t.endsWith(`/customers/${domain}`));   // folder rows end at the domain
log('domain tree rows', { files: titles.length, outside: outside.slice(0, 3) });
if (!titles.length) fail('no rows in the domain tree');
if (outside.length) fail('rows outside the domain');
await shot('domain-tree');
// search inside the domain: every content hit is in the domain
await ev(`(() => { const q = document.querySelector('.nav-search input.field'); q.value = 'started'; q.dispatchEvent(new Event('input')); return true; })()`);
await sleep(2500);
const info = await ev(`document.querySelector('.nav-search .muted')?.textContent`);
const hitApi = await ev(`(async () => { const ids = ${JSON.stringify([...all].filter(([, n]) => n.includes(`/customers/${domain}/`)).map(([i]) => i))};
  const r = await fetch('/api/entries/${entry}/search?' + new URLSearchParams({ q: 'started', mode: 'word', sections: ids.join(',') })); return (await r.json()).hits.map((h) => h.section); })()`);
log('search', { info, hits: hitApi.length, outside: hitApi.filter((s) => !s.includes(`/customers/${domain}/`)).length });
if (!/domain/.test(info || '')) fail('search info does not name the domain');
// topology follows the domain
const btn = (t) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
for (let i = 0; i < 40 && !(await ev(`!!${btn('Topology')}`)); i++) await sleep(250);
await ev(`${btn('Topology')}.click()`); await sleep(1500);
const title = await ev(`document.querySelector('.tp-top b')?.textContent`);
log('topology title', title);
if (!(title || '').includes(domain)) fail('topology is not the domain map');
await shot('domain-topology');
// back to the MDS level: topology redraws as the MDS map
await ev(`(() => { const s = document.querySelector('.nav-domain select'); s.value = ''; s.dispatchEvent(new Event('change')); return true; })()`);
await sleep(1500);
const mdsTitle = await ev(`document.querySelector('.tp-top b')?.textContent`);
log('MDS level title', mdsTitle);
if ((mdsTitle || '').includes(domain)) fail('topology did not go back to the MDS map');
// attachments: header chip and library chip (when the entry has one)
log('header attachments', await ev(`[...document.querySelectorAll('.gi-attached .chip')].map((c) => c.textContent)`));
log('attach button', await ev(`!!${btn('Attach SmartEvent logs')}`));
await cmd('Page.navigate', { url: `${base}/#/library` }); await sleep(1500);
log('library chips', await ev(`[...document.querySelectorAll('.lib-sme')].map((c) => c.textContent + ' | ' + c.title)`));
await shot('library');
console.log('errors', JSON.stringify(errs));
if (errs.length) process.exitCode = 1;
process.exit();
