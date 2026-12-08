// Manual browser check: a VSX entry from cpinfo_collect.sh (or a tar of full VS cpinfos). The Show list (box + every VS), choosing a VS limits the
// navigator and search, the Topology tab draws the inside of the box (devices, see-through foreign VS, WRP lines),
// the VS chosen in Show is selected on the map, and the panel's "Show the VS n capture" switches Show.
//   node tests/browser/vsx.mjs <cdp-port> <base-url> <entry-id>   (SHOTS=<dir> saves screenshots)
const [port, base, entry] = process.argv.slice(2);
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
const pick = (v) => ev(`(() => { const s = document.querySelector('.nav-domain select'); s.value = ${JSON.stringify(v)}; s.dispatchEvent(new Event('change')); return true; })()`);
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: 'about:blank' }); await sleep(200);
await cmd('Page.navigate', { url: `${base}/#/entry/${entry}` });
for (let i = 0; i < 80 && !(await ev(`!!document.querySelector('.nav-domain select')`)); i++) await sleep(250);

// the Show list: everything, the box, and every device; collected ones enabled
const options = await ev(`[...document.querySelectorAll('.nav-domain option')].map((o) => [o.value, o.textContent, o.disabled])`);
log('Show options', options);
if (!options || options.length !== 6 || options[1][0] !== '0') fail('expected Everything, Box (VS0) and VS 1..4');
if (options && options.slice(2).some(([, , dis]) => dis)) fail('a collected VS is greyed');

// VS 4: the navigator and search only show its sections
await pick('4'); await sleep(600);
const expandAll = `(async () => { for (let k = 0; k < 12; k++) { const closed = [...document.querySelectorAll('.nav-scroll .trow .tw')].filter((x) => x.textContent === '▸'); if (!closed.length) break; closed.forEach((x) => x.click()); await new Promise((r) => setTimeout(r, 120)); } return true; })()`;
await ev(expandAll);
const files = await ev(`[...document.querySelectorAll('.nav-scroll .trow')].map((r) => r.title).filter((t) => t && t.startsWith('/'))`);
const outside = files.filter((t) => !t.startsWith('/vs/4'));
log('VS 4 file rows', { files: files.length, outside: outside.slice(0, 3) });
if (!files.length || outside.length) fail('VS 4 tree shows files of other parts');
await ev(`(() => { const q = document.querySelector('.nav-search input.field'); q.value = 'wrp256'; q.dispatchEvent(new Event('input')); return true; })()`);
await sleep(2500);
const hits = await ev(`[...document.querySelectorAll('.hits .hit .sec .lbl')].map((x) => x.textContent)`);
const status = await ev(`document.body.textContent.includes('showing: VS 4')`);
const own = (n) => /^\[VS 4 |^\/vs\/4\//.test(n);
log('search in VS 4', { hits: hits.length, sample: hits.slice(0, 3), other: hits.filter((n) => !own(n)).slice(0, 3), status });
if (!hits.length) fail('no search hits in VS 4');
if (hits.some((n) => !own(n))) fail('search hit outside VS 4');
if (!status) fail('status line does not say showing: VS 4');
await shot('vs4-navigator');

// Topology: the inside of the box, with VS 4 selected
await ev(`${btn('Topology')}.click()`); await sleep(1500);
await ev(`${btn('Tiers')}.click()`); await sleep(900);
const map = await ev(`(() => {
  const nodes = [...document.querySelectorAll('svg.tp-svg .tp-node')];
  return { nodes: nodes.map((g) => g.dataset.id), foreign: nodes.filter((g) => g.classList.contains('foreign')).map((g) => g.dataset.id),
    selected: nodes.filter((g) => g.classList.contains('selected')).map((g) => g.dataset.id), wrp: document.querySelectorAll('svg.tp-svg .tp-edge.wrp').length };
})()`);
log('Tiers map', map);
if (map.nodes.length !== 5) fail('expected 5 machines');
if (map.foreign.join() !== 'vs-b') fail('vs-b should be the only see-through device');
if (map.wrp !== 2) fail('expected two WRP lines');
if (map.selected.join() !== 'vs-b') fail('VS 4 chosen in Show should be selected on the map');
await shot('vsx-tiers');
await ev(`${btn('Orbit')}.click()`); await sleep(1200);
const orbit = await ev(`[...document.querySelectorAll('.tp-orbit .tp-node')].length`);
log('Orbit nodes', orbit);
if (orbit !== 5) fail('Orbit should draw 5 machines');
await shot('vsx-orbit');
await ev(`${btn('Tiers')}.click()`); await sleep(900);

// the panel's button switches Show to that VS
await ev(`(() => { document.querySelector('svg.tp-svg .tp-node[data-id="vr-core"]').dispatchEvent(new MouseEvent('click', { bubbles: true })); return true; })()`); await sleep(600);
const panel = await ev(`document.querySelector('.tp-panel').textContent`);
log('vr-core panel', { wrpless: panel.includes('eth5'), button: panel.includes('Show the VS 2 capture') });
if (!panel.includes('eth5')) fail('vr-core panel should list eth5');
if (panel.includes('Show the VS 2 capture')) {
  await ev(`${btn('Show the VS 2 capture')}.click()`); await sleep(800);
  const v = await ev(`document.querySelector('.nav-domain select').value`);
  log('Show after button', v);
  if (v !== '2') fail('the button did not switch Show to VS 2');
} else fail('no Show the VS 2 capture button');

if (errs.length) fail('page errors: ' + errs.join(' | '));
console.log(process.exitCode ? 'FAILED' : 'OK');
ws.close();
