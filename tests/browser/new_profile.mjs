// Manual browser check: New profile copies any profile (Start from). Use a throwaway server: it creates profiles.
//   node tests/browser/new_profile.mjs <cdp-port> [base-url]
const [port, base = 'http://localhost:4434'] = process.argv.slice(2);
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r));
let id = 0; const wait = new Map(); const errs = [];
ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => { const r = (await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result; if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (k, v) => console.log(k.padEnd(26), typeof v === 'string' ? v : JSON.stringify(v));
const btn = (t) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(t)})`;
const make = async (name, from) => {
  await ev(`${btn('New profile')}.click()`); await sleep(500);
  const opts = await ev(`[...document.querySelector('[aria-label="Start from"]').options].map((o) => o.text)`);
  await ev(`(() => { const n = document.querySelector('[aria-label="Profile name"]'); n.value = ${JSON.stringify(name)}; const f = document.querySelector('[aria-label="Start from"]'); f.value = ${JSON.stringify(from)}; return true; })()`);
  if (process.env.SHOTS && name === 'qc-a') { const r = await cmd('Page.captureScreenshot'); (await import('node:fs')).writeFileSync(`${process.env.SHOTS}/new-profile.png`, Buffer.from(r.result.data, 'base64')); }
  await ev(`${btn('Create')}.click()`); await sleep(1500);
  return opts;
};
const cpv = async (n) => ((await (await fetch(`${base}/api/profiles/${n}`)).json()).overrides.cpview || []).map((c) => c.name);
await cmd('Runtime.enable');
await cmd('Emulation.setDeviceMetricsOverride', { width: 1300, height: 850, deviceScaleFactor: 1, mobile: false });
await cmd('Page.navigate', { url: `${base}/#/library` }); await sleep(800);
await ev(`localStorage.setItem('cpv.prefs', JSON.stringify({ profile: 'global' })); location.hash = '#/categories'; location.reload(); true`); await sleep(2500);
log('options from global', await make('qc-a', 'global'));
log('qc-a = copy of global', `${(await cpv('qc-a')).length} CPView sections (global has ${(await cpv('global')).length})`);
log('options from qc-a', await make('qc-b', 'qc-a'));
log('qc-b = copy of qc-a', `${(await cpv('qc-b')).length} CPView sections`);
await make('qc-c', 'default');
log('qc-c = empty', `${(await cpv('qc-c')).length} CPView sections`);
log('current profile', await ev(`document.getElementById('pref-profile').value`));
log('page errors', errs.length ? errs : 'none');
process.exit(0);
