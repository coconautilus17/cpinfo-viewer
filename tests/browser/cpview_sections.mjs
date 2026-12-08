// Manual browser check: CPView sections. Predefined first, then User defined; Save charts as section, remove a
// chart (x) and Undo, delete a section and Undo, drag a section to reorder (kept by this browser, not the profile),
// Restore starter sections.
// Use a throwaway CPV_GLOBAL_DIR holding the shipped global profile: it saves into the global profile.
//   node tests/browser/cpview_sections.mjs <cdp-port> <entry-id> [base-url]
const [port, entry, base = 'http://localhost:4434'] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shot = async (name) => { if (!process.env.SHOTS) return; const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from(r.result.data, 'base64')); };
const log = (k, v) => console.log(k.padEnd(26), typeof v === 'string' ? v : JSON.stringify(v).slice(0, 700));
const btn = (t, scope = 'document') => `[...${scope}.querySelectorAll('button')].find((b) => b.textContent.trim().startsWith(${JSON.stringify(t)}))`;
const head = (n) => `[...document.querySelectorAll('.cpv-side .cpv-cat')].find((e) => e.querySelector('span:not(.cpv-grip)').textContent === ${JSON.stringify(n)})`;
const groups = () => ev(`[...document.querySelectorAll('.cpv-side > .group')].map((e) => e.firstChild.textContent)`);
const userCats = () => ev(`(() => { const out = []; let on = false; for (const e of document.querySelectorAll('.cpv-side > *')) { if (e.classList.contains('group')) on = e.firstChild.textContent === 'User defined'; else if (on && e.classList.contains('cpv-sec')) out.push(e.querySelector('.cpv-cat span:not(.cpv-grip)').textContent); } return out; })()`);
const profileCats = async () => (await (await fetch(`${base}/api/profiles/global`)).json()).overrides.cpview.map((c) => c.name);
const clickUndo = async () => { await ev(`document.querySelector('.toast .toast-action').click()`); await sleep(1500); };
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: `${base}/#/library` }); await sleep(1000);
await ev(`localStorage.setItem('cpv.prefs', JSON.stringify({ profile: 'global' })); location.hash = '#/entry/${entry}'; location.reload(); true`);
for (let i = 0; i < 40 && !(await ev(`!!${btn('CPView history')}`)); i++) await sleep(250);
await ev(`${btn('CPView history')}.click()`);
for (let i = 0; i < 40 && !(await ev(`!!document.querySelector('.cpv-side .cpv-save')`)); i++) await sleep(250);
await sleep(800);
log('groups', await groups());
log('user sections', await userCats());
await shot('1-start');
// chart two Disk I/O series, then save them as a new section
await ev(`(() => { const rows = [...document.querySelectorAll('.cpv-side label.trow')]; const pick = (n) => rows.find((r) => r.querySelector('.lbl').textContent === n); for (const n of ['Utilization %', 'Latency (await, ms)']) { const b = pick(n).querySelector('input'); if (!b.checked) { b.checked = true; b.dispatchEvent(new Event('change')); } } return true; })()`); await sleep(500);
await ev(`${btn('Save charts as section')}.click()`); await sleep(300);
await ev(`(() => { const i = document.querySelector('[aria-label="Section name"]'); i.value = 'QC disk'; i.dispatchEvent(new Event('input')); return true; })()`);
await ev(`${btn('Save', "document.querySelector('.dlg')")}.click()`); await sleep(1500);
log('after save', await userCats());
// x on a chart, then Undo
await ev(`${head('QC disk')}.parentElement.querySelector('label.trow button').click()`); await sleep(1500);
let sec = await (await fetch(`${base}/api/profiles/global/cpview/QC%20disk`)).json();
log('after x', sec.section?.series.map((s) => s.name));
log('toast', await ev(`document.querySelector('.toast')?.innerText`));
await clickUndo();
sec = await (await fetch(`${base}/api/profiles/global/cpview/QC%20disk`)).json();
log('after Undo of x', sec.section?.series.map((s) => s.name));
// delete a section in the middle, then Undo: it comes back in the same place
const before = await userCats();
const victim = before[2];
await ev(`${head(victim)}.querySelector('button').click()`); await sleep(1500);
log('deleted (no dialog?)', `${victim}; dialog open: ${await ev(`!!document.querySelector('.dlg')`)}`);
log('toast', await ev(`document.querySelector('.toast')?.innerText`));
await shot('2-undo-toast');
await clickUndo();
log('place kept after Undo', JSON.stringify(await userCats()) === JSON.stringify(before));
// drag the last user section onto the first one (upper half: lands above it)
const order0 = await userCats();
const [a, b] = [order0[order0.length - 1], order0[0]];
await ev(`(() => {
  const src = ${head(a)}, dst = ${head(b)}.parentElement, dt = new DataTransfer();
  src.dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: dt }));
  const r = dst.getBoundingClientRect(), y = r.top + 2;
  dst.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, clientY: y, dataTransfer: dt }));
  dst.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, clientY: y, dataTransfer: dt }));
  src.dispatchEvent(new DragEvent('dragend', { bubbles: true, dataTransfer: dt }));
  return true; })()`); await sleep(1800);
const order1 = await userCats();
log('drag last onto first', `${a} now first: ${order1[0] === a}; profile order unchanged: ${(await profileCats())[0] !== a}`);
await ev(`location.reload(); true`); await sleep(2500);
await ev(`${btn('CPView history')}.click()`);
for (let i = 0; i < 40 && !(await ev(`!!document.querySelector('.cpv-side .cpv-save')`)); i++) await sleep(250);
await sleep(600);
log('order after reload', `${a} still first in this browser: ${(await userCats())[0] === a}`);
// delete two starter sections, then Restore starter sections
const [s1, s2] = (await userCats()).filter((n) => n !== 'QC disk').slice(0, 2);
for (const n of [s1, s2]) { await ev(`${head(n)}.querySelector('button').click()`); await sleep(1500); }
log('restore button', await ev(`${btn('Restore starter sections')}?.textContent || 'missing'`));
await shot('3-restore-button');
await ev(`${btn('Restore starter sections')}.click()`); await sleep(1800);
log('after restore', `${s1}, ${s2} back: ${(await userCats()).includes(s1) && (await userCats()).includes(s2)}; button gone: ${!(await ev(`!!${btn('Restore starter sections')}`))}`);
await ev(`${head('QC disk')}.querySelector('button').click()`); await sleep(1500);
await shot('4-end');
log('page errors', errs);
process.exit(0);
