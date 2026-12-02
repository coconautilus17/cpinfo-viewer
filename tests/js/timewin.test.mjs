import assert from 'node:assert/strict';
import { clampWin, zoomAt, panBy, scrollTo, toInput, fromInput } from '../../cpinfo_viewer/web/js/timewin.js';
import { nearest } from '../../cpinfo_viewer/web/js/charts.js';

const full = [1000, 2000];
// a window keeps its width and stays inside the data
assert.deepEqual(clampWin([900, 1100], full), [1000, 1200]);
assert.deepEqual(clampWin([1950, 2150], full), [1800, 2000]);
assert.deepEqual(clampWin([500, 2500], full), [1000, 2000]);
assert.deepEqual(clampWin([1500, 1500], full), [1470, 1530]);       // never narrower than one minute
// zoom keeps the time under the pointer at the same place
assert.deepEqual(zoomAt([1000, 2000], full, 1500, 0.5), [1250, 1750]);
assert.deepEqual(zoomAt([1000, 2000], full, 1000, 0.5), [1000, 1500]);
assert.deepEqual(zoomAt([1250, 1750], full, 1500, 4), [1000, 2000]); // zooming out stops at the whole range
// pan by a fraction of the window, clamped at the ends
assert.deepEqual(panBy([1200, 1400], full, 0.5), [1300, 1500]);
assert.deepEqual(panBy([1700, 1900], full, 1), [1800, 2000]);
// the scrollbar: a fraction of the whole range becomes the window's start
assert.deepEqual(scrollTo([1200, 1400], full, 0), [1000, 1200]);
assert.deepEqual(scrollTo([1200, 1400], full, 0.5), [1400, 1600]);
assert.deepEqual(scrollTo([1200, 1400], full, 1), [1800, 2000]);
// the time picker shows local time to the minute and reads it back
const t = Date.UTC(2026, 10, 30, 21, 47) / 1000;
const s = toInput(t);
assert.match(s, /^\d{4}-\d\d-\d\dT\d\d:\d\d$/);
assert.equal(fromInput(s), t);
assert.equal(fromInput(''), null);
// hover lookup: nearest point by time, by binary search over sorted points
const pts = [[10, 'a'], [20, 'b'], [30, 'c'], [40, 'd']];
assert.deepEqual(nearest(pts, 24), [20, 'b']);
assert.deepEqual(nearest(pts, 26), [30, 'c']);
assert.deepEqual(nearest(pts, -5), [10, 'a']);
assert.deepEqual(nearest(pts, 99), [40, 'd']);
assert.equal(nearest([], 5), null);
