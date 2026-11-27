// Every browser module must parse as an ES module (node --check on a .js file does not guarantee that).
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { join } from 'node:path';

const dir = new URL('../../cpinfo_viewer/web/js/', import.meta.url).pathname;
let n = 0;
for (const f of readdirSync(dir).filter((x) => x.endsWith('.js'))) {
  try {
    execFileSync(process.execPath, ['--input-type=module', '--check'], { input: readFileSync(join(dir, f)), stdio: ['pipe', 'pipe', 'pipe'] });
  } catch (e) { assert.fail(`${f}: ${String(e.stderr).split('\n').find((l) => l.includes('Error')) || e.message}`); }
  n++;
}
console.log(`syntax ok (${n} modules)`);
