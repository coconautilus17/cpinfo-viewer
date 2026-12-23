import assert from 'node:assert/strict';
import { tooltipRows, seriesColor, seriesDash, splitGaps, timeTicks, showDots } from '../../cpinfo_viewer/web/js/charts.js';

// tooltip: numbers largest first, at most 12, and the rest counted
const rows = Array.from({ length: 40 }, (_, i) => [String(i), i === 16 ? 100 : i % 7, '#000']);
const t = tooltipRows(rows, 12);
assert.equal(t.shown.length, 12);
assert.equal(t.shown[0][0], '16');                    // the core at 100% is first, never dropped
assert.equal(t.more, 28);
assert.deepEqual(tooltipRows([['a', 'x', 'c'], ['b', 'y', 'c']], 12).shown.map((r) => r[0]), ['a', 'b']);  // text keeps order

// 20 distinct colours, then the same colours dashed
const cols = new Set(Array.from({ length: 20 }, (_, i) => seriesColor(i)));
assert.equal(cols.size, 20);
assert.equal(seriesDash(3), null);
assert.ok(seriesDash(23));

// a gap over twice the usual interval breaks the line
const pts = [[0, 1], [60, 1], [120, 1], [180, 1], [900, 1], [960, 1]];
assert.deepEqual(splitGaps(pts).map((s) => s.length), [4, 2]);
assert.deepEqual(splitGaps([[0, 1]]).map((s) => s.length), [1]);

// time ticks: whole time steps, never two equal labels
const z = 0;   // offset in seconds of the display zone (UTC here)
const ticks21m = timeTicks(1000 * 60, 1000 * 60 + 21 * 60, 6, z);
const step = ticks21m[1] - ticks21m[0];
assert.ok([60, 120, 300, 600].includes(step), `step ${step}`);
assert.ok(ticks21m.every((x) => x % 60 === 0));
const day = timeTicks(86400 * 3 + 3600, 86400 * 10, 6, z);
assert.ok(day.every((x) => x % 86400 === 0));          // day steps start at midnight
const shifted = timeTicks(86400 * 3, 86400 * 10, 6, 2 * 3600);
assert.ok(shifted.every((x) => (x + 2 * 3600) % 86400 === 0));   // midnight of the display zone, not UTC

// dots on sparse data only
assert.equal(showDots(40), true);
assert.equal(showDots(500), false);
