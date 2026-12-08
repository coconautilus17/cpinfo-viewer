// Manual browser check: the Topology tab (button, map, legend toggles, details panel, page errors).
//   node tests/browser/topology.mjs <cdp-port> <base-url> <entry-id> [machine to click]   (SHOTS=<dir> saves screenshots)
const [port, base, entry, pick = "lab-gw"] = process.argv.slice(2);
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
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 950, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/entry/${entry}` });
const btn = (t) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
for (let i = 0; i < 80 && !(await ev(`!!${btn('Topology')}`)); i++) await sleep(250);
log('button', await ev(`!!${btn('Topology')}`));
await ev(`${btn('Topology')}.click()`); await sleep(1200);
const state = () => ev(`(() => {
  const kinds = {}; for (const p of document.querySelectorAll('.tp-svg path.tp-edge')) kinds[p.dataset.kind] = (kinds[p.dataset.kind] || 0) + 1;
  return { title: document.querySelector('.tp-top b')?.textContent, summary: document.querySelector('.tp-summary')?.textContent,
    nodes: document.querySelectorAll('.tp-svg .tp-node').length, edges: kinds, tab: document.querySelector('.tab.on')?.textContent,
    notes: [...document.querySelectorAll('.tp-note')].map((n) => n.textContent.slice(0, 60)) };
})()`);
log('map', await state());
await shot('topology-' + entry.slice(0, 6));
await ev(`(() => { const l = [...document.querySelectorAll('.tp-legend label')].find((x) => x.textContent.includes('sends logs to')); if (l) l.querySelector('input').click(); return true; })()`); await sleep(300);
log('logs hidden', (await state()).edges);
await ev(`(() => { const l = [...document.querySelectorAll('.tp-legend label')].find((x) => x.textContent.includes('sends logs to')); if (l) l.querySelector('input').click(); return true; })()`); await sleep(300);
const clicked = await ev(`(() => { const g = document.querySelector('.tp-node[data-id=${JSON.stringify(pick)}]'); if (!g) return false; g.dispatchEvent(new MouseEvent('click', { bubbles: true })); return true; })()`);
await sleep(400);
log('clicked ' + pick, clicked);
log('panel', await ev(`(() => { const p = document.querySelector('.tp-panel'); return { head: p.querySelector('h3')?.textContent,
  sic: [...p.querySelectorAll('.tp-facts')].at(-1)?.innerText.split('\\n').slice(0, 5), findings: [...p.querySelectorAll('.tp-findings li')].map((li) => li.innerText.split('\\n')[0]) }; })()`));
await shot('topology-' + entry.slice(0, 6) + '-panel');
const src = await ev(`(() => { const b = document.querySelector('.tp-panel .tp-src'); if (!b) return null; const t = b.textContent; b.click(); return t; })()`);
await sleep(900);
log('source link opens', { src, tab: await ev(`document.querySelector('.tab.on')?.textContent`) });
// ---------- Orbit view ----------
const fail = (m) => { console.log('FAIL', m); process.exitCode = 1; };
await ev(`${btn('Topology')}.click()`); await sleep(600);
await ev(`${btn('Orbit')}.click()`); await sleep(800);
const orbit = () => ev(`(async () => {
  const { orbitLayout } = await import('/js/orbit.js');
  const data = await (await fetch('/api/entries/${entry}/topology')).json();
  const svg = document.querySelector('.tp-orbit svg');
  const dot = (id) => { const c = document.querySelector('.tp-orbit .tp-node[data-id=' + JSON.stringify(id) + '] circle.tp-dot'); return c && [+c.getAttribute('cx'), +c.getAttribute('cy')]; };
  return { nodes: data.nodes.length, circles: document.querySelectorAll('.tp-orbit .tp-node circle.tp-dot').length,
    links: orbitLayout(data, { w: 1000, h: 700 }).links.length, paths: document.querySelectorAll('.tp-orbit path.tp-link').length,
    labels: [...document.querySelectorAll('.tp-orbit .tp-ol-label')].filter((l) => getComputedStyle(l).display !== 'none').length,
    viewBox: svg && svg.getAttribute('viewBox'), pick: dot(${JSON.stringify(pick)}), pickLinks: [...document.querySelectorAll('.tp-orbit path.tp-link')]
      .filter((p) => p.dataset.from === ${JSON.stringify(pick)} || p.dataset.to === ${JSON.stringify(pick)}).map((p) => p.getAttribute('d')) };
})()`);
const o1 = await orbit();
log('orbit', { nodes: o1.nodes, circles: o1.circles, links: o1.links, paths: o1.paths, labels: o1.labels });
if (o1.circles !== o1.nodes) fail('one circle per node');
if (o1.paths !== o1.links) fail('one path per merged link');
if (o1.nodes <= 15 && o1.labels !== o1.paths) fail('labels always shown on small maps');
await shot('orbit-' + entry.slice(0, 6));
// drag the picked node 80 px right
const at = await ev(`(() => { const r = document.querySelector('.tp-orbit .tp-node[data-id=${JSON.stringify(pick)}] circle.tp-dot').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
const mouse = (type, x, y, extra = {}) => cmd('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1, ...extra });
await mouse('mousePressed', at[0], at[1]);
for (let i = 1; i <= 8; i++) await mouse('mouseMoved', at[0] + i * 10, at[1]);
await mouse('mouseReleased', at[0] + 80, at[1]); await sleep(300);
const o2 = await orbit();
log('dragged', { from: o1.pick, to: o2.pick });
if (!(o2.pick[0] > o1.pick[0] + 20)) fail('node did not move');
if (JSON.stringify(o2.pickLinks) === JSON.stringify(o1.pickLinks) && o1.pickLinks.length) fail('links did not follow');
// reload: the view and the position persist
await cmd('Page.reload'); await sleep(500);
for (let i = 0; i < 80 && !(await ev(`!!${btn('Topology')}`)); i++) await sleep(250);
await ev(`${btn('Topology')}.click()`); await sleep(1200);
const o3 = await orbit();
log('after reload', { view: !!o3.viewBox, pick: o3.pick });
if (!o3.pick || Math.abs(o3.pick[0] - o2.pick[0]) > 0.5) fail('position not kept');
// wheel zoom changes the viewBox
const mid = await ev(`(() => { const r = document.querySelector('.tp-orbit svg').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
await cmd('Input.dispatchMouseEvent', { type: 'mouseWheel', x: mid[0], y: mid[1], deltaX: 0, deltaY: -300 }); await sleep(300);
const vb = (await orbit()).viewBox;
log('zoom', { before: o3.viewBox, after: vb });
if (vb === o3.viewBox) fail('wheel did not zoom');
// Reset layout puts it back
await ev(`${btn('Reset layout')}.click()`); await sleep(400);
const o4 = await orbit();
log('reset', o4.pick);
if (Math.abs(o4.pick[0] - o1.pick[0]) > 0.5 || Math.abs(o4.pick[1] - o1.pick[1]) > 0.5) fail('reset did not restore');
await ev(`${btn('Tiers')}.click()`); await sleep(400);     // leave the browser's default as it was
console.log('errors', JSON.stringify(errs)); if (errs.length) process.exitCode = 1; process.exit();
