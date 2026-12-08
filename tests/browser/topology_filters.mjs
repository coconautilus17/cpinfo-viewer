// Manual browser check: Topology Show checkboxes, find field, select / unselect focus, the management alone, and the
// problems view, in Tiers and in Orbit. Best on a map with clusters and SIC problems (the fake 60-gateway cpinfo).
//   node tests/browser/topology_filters.mjs <cdp-port> <base-url> <entry-id> <management id> <a gateway id>   (SHOTS=<dir>)
const [port, base, entry, mgmt, gw] = process.argv.slice(2);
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
const btn = (t) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/entry/${entry}` });
for (let i = 0; i < 80 && !(await ev(`!!${btn('Topology')}`)); i++) await sleep(250);
await ev(`${btn('Topology')}.click()`); await sleep(1500);
const state = () => ev(`(() => {
  const nodes = [...document.querySelectorAll('svg.tp-svg .tp-node')];
  return { nodes: nodes.length, lit: nodes.filter((g) => !g.classList.contains('dim')).length, seeds: nodes.filter((g) => g.classList.contains('seed')).map((g) => g.dataset.id),
    clusters: nodes.filter((g) => g.classList.contains('cluster') || g.classList.contains('cluster_member')).length,
    litEdges: document.querySelectorAll('svg.tp-svg .tp-edge.lit').length, focusing: document.querySelector('svg.tp-svg').classList.contains('focusing'),
    problems: document.querySelectorAll('.tp-problems li').length };
})()`);
const box = (label) => `[...document.querySelectorAll('.tp-types label')].find((l) => l.textContent.startsWith(${JSON.stringify(label)})).querySelector('input')`;
const clickNode = (nid) => ev(`(() => { const g = document.querySelector('svg.tp-svg .tp-node[data-id=' + ${JSON.stringify(JSON.stringify(nid))} + ']'); g.scrollIntoView({ block: "center", inline: "center" }); const r = g.querySelector('rect, .tp-dot').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`)
  .then(async ([x, y]) => { for (const type of ['mousePressed', 'mouseReleased']) await cmd('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mousePressed' ? 1 : 0, clickCount: 1 }); await sleep(400); });
for (const view of ['Tiers', 'Orbit']) {
  await ev(`${btn(view)}.click()`); await sleep(900);
  const s0 = await state();
  log(view + ' start', s0);
  if (s0.focusing) fail('focus at start');
  if (!s0.problems) fail('the panel should list the problems');
  await ev(`${box('Clusters')}.click()`); await sleep(600);
  const s1 = await state();
  log('  clusters hidden', { nodes: s1.nodes, clusters: s1.clusters });
  if (s1.clusters || s1.nodes >= s0.nodes) fail('clusters still drawn');
  await ev(`${box('Clusters')}.click()`); await sleep(600);
  if ((await state()).nodes !== s0.nodes) fail('clusters did not come back');
  await ev(`(() => { const q = document.querySelector('.tp-search'); q.value = ${JSON.stringify(gw)}; q.dispatchEvent(new Event('input')); return true; })()`); await sleep(300);
  const s2 = await state();
  log('  search ' + gw, { lit: s2.lit, seeds: s2.seeds, litEdges: s2.litEdges });
  if (!s2.focusing || s2.seeds.join() !== gw || s2.lit >= s2.nodes || !s2.litEdges) fail('search focus');
  await shot(`filters-${view}-search`);
  await ev(`(() => { const q = document.querySelector('.tp-search'); q.value = ''; q.dispatchEvent(new Event('input')); return true; })()`); await sleep(300);
  if ((await state()).focusing) fail('clearing the search did not clear the focus');
  await clickNode(gw);
  const s3 = await state();
  if (!s3.focusing || s3.seeds.join() !== gw) fail('selecting did not focus');
  await clickNode(gw);
  const s4 = await state();
  log('  select, then again', { first: s3.seeds, second: s4.focusing });
  if (s4.focusing) fail('clicking again did not unselect');
  await clickNode(mgmt);
  const s5 = await state();
  log('  management selected', { lit: s5.lit, litEdges: s5.litEdges });
  if (s5.lit !== 1 || s5.litEdges) fail('the management should stand alone');
  await clickNode(mgmt);
  await ev(`document.querySelector('button.tp-summary').click()`); await sleep(400);
  const s6 = await state();
  log('  problems view', { lit: s6.lit, listed: s6.problems });
  if (!s6.focusing || s6.lit !== s6.problems) fail('problems view should light exactly the listed machines');
  await shot(`filters-${view}-problems`);
  await ev(`document.querySelector('button.tp-summary').click()`); await sleep(300);
}
await ev(`${btn('Tiers')}.click()`);
console.log('errors', JSON.stringify(errs)); if (errs.length) process.exitCode = 1; process.exit();
