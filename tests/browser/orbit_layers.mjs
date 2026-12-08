// Manual browser check: Orbit with layered gateway rings (synthetic map drawn into the page). Hovering a layer
// highlights its machines, cluster members and lines and dims the other layers.
//   node tests/browser/orbit_layers.mjs <cdp-port> <base-url>   (SHOTS=<dir> saves screenshots)
const [port, base] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result.result.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shot = async (name) => { if (!process.env.SHOTS) return; const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from(r.result.data, 'base64')); };
const fail = (m) => { console.log('FAIL', m); process.exitCode = 1; };
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/howto` }); await sleep(1500);
await ev(`(async () => {
  const { drawOrbit } = await import('/js/orbit.js');
  const nodes = [{ id: 'mgmt', name: 'mgmt', roles: ['primary_management'] }, { id: 'log1', name: 'log1', roles: ['log_server'] }];
  const edges = [];
  for (let i = 0; i < 60; i++) { nodes.push({ id: 'gw' + i, name: 'gw-' + i, roles: ['gateway'] }); edges.push({ from: 'gw' + i, to: 'mgmt', kind: 'policy' }); }
  for (let c = 0; c < 6; c++) { nodes.push({ id: 'cl' + c, name: 'cluster-' + c, roles: ['cluster'], members: ['a' + c, 'b' + c] });
    nodes.push({ id: 'a' + c, name: 'a' + c, roles: ['cluster_member'], cluster: 'cl' + c }, { id: 'b' + c, name: 'b' + c, roles: ['cluster_member'], cluster: 'cl' + c });
    edges.push({ from: 'cl' + c, to: 'mgmt', kind: 'policy' }); }
  document.body.innerHTML = '<div class="tp-map orbit" id="m" style="position:fixed;inset:0"></div>';
  drawOrbit(document.getElementById('m'), { nodes, edges }, { hidden: [], selected: null }, { key: 'cpv.orbit.test-layers', select() {} });
  return true;
})()`);
await sleep(500);
const layers = await ev(`[...document.querySelectorAll('.tp-orbits circle[data-layer]')].map((c) => { const r = c.getBoundingClientRect(); return [c.dataset.layer, r.x + r.width / 2, r.y + r.height / 2, r.width / 2]; })`);
log('layers', layers.length);
if (layers.length < 3) fail('expected several gateway layers');
const [k, cx, cy, rad] = layers[1];
await cmd('Input.dispatchMouseEvent', { type: 'mouseMoved', x: cx, y: cy - rad });   // on layer k, straight up from the centre
await sleep(200);
const st = await ev(`(() => {
  const g = [...document.querySelectorAll('.tp-node')];
  const lay = (x) => x.classList.contains('in-layer') ? 'in' : x.classList.contains('out-layer') ? 'out' : 'none';
  const count = (sel, cls) => [...document.querySelectorAll(sel)].filter((x) => x.classList.contains(cls)).length;
  const sats = g.filter((x) => x.classList.contains('ring-satellite'));
  const clusterOf = (id) => id.replace(/^[ab]/, 'cl');
  return { focus: document.querySelector('.tp-orbit svg').classList.contains('layer-focus'), inNodes: count('.tp-node', 'in-layer'), outNodes: count('.tp-node', 'out-layer'),
    hotLines: count('.tp-link', 'hot'), dimLines: count('.tp-link', 'out-layer'), centre: lay(document.querySelector('.tp-node[data-id=mgmt]')),
    satMismatch: sats.filter((s) => lay(s) !== lay(document.querySelector('.tp-node[data-id=' + clusterOf(s.dataset.id) + ']'))).length,
    guideOn: document.querySelector('.tp-orbits circle.on')?.dataset.layer };
})()`);
log('hover layer ' + k, st);
if (!st.focus || !st.inNodes || !st.outNodes || !st.hotLines || !st.dimLines) fail('layer focus did not apply');
if (st.centre !== 'none') fail('the centre must not dim');
if (st.satMismatch) fail('cluster members not with their cluster');
if (st.guideOn !== k) fail('the hovered ring guide is not marked');
await shot('orbit-layer-focus');
await cmd('Input.dispatchMouseEvent', { type: 'mouseMoved', x: cx, y: cy });   // the centre: no layer
await sleep(200);
const off = await ev(`[document.querySelector('.tp-orbit svg').classList.contains('layer-focus'), document.querySelectorAll('.out-layer').length]`);
log('off a layer', off);
if (off[0] || off[1]) fail('focus did not clear');
console.log('errors', JSON.stringify(errs)); if (errs.length) process.exitCode = 1; process.exit();
function log(k2, v) { console.log(k2.padEnd(24), typeof v === 'string' ? v : JSON.stringify(v)); }
