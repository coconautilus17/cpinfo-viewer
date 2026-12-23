import assert from 'node:assert/strict';
import { offsetAt, toInput, fromInput, fmtOffset, zoneChoices } from '../../cpinfo_viewer/web/js/timewin.js';
import { fmtTime, timeTicks, byPeak } from '../../cpinfo_viewer/web/js/charts.js';

const J = 'Asia/Jerusalem';
const winter = Date.UTC(2026, 0, 15, 12, 0) / 1000;      // UTC+2
const summer = Date.UTC(2026, 6, 15, 12, 0) / 1000;      // UTC+3
assert.equal(offsetAt(winter, J), 7200);
assert.equal(offsetAt(summer, J), 10800);
assert.equal(offsetAt(winter, 'UTC'), 0);
assert.equal(offsetAt(winter, 'Etc/GMT+3'), -10800);       // Etc names: the sign is reversed
assert.equal(offsetAt(winter, 'UTC+05:30'), 19800);        // a bare offset, as machine_zone gives it
assert.equal(toInput(winter, 'UTC-03:00'), '2026-01-15T09:00');
assert.equal(fromInput('2026-01-15T09:00', 'UTC-03:00'), winter);
assert.equal(fmtOffset(7200), 'UTC+02:00');
assert.equal(fmtOffset(-10800), 'UTC-03:00');
assert.equal(fmtOffset(19800), 'UTC+05:30');

// inputs and labels in the chosen zone, not the browser's
assert.equal(toInput(winter, J), '2026-01-15T14:00');
assert.equal(toInput(winter, 'UTC'), '2026-01-15T12:00');
assert.equal(fromInput('2026-01-15T14:00', J), winter);
assert.equal(fromInput('2026-07-15T15:00', J), summer);
assert.equal(fromInput('2026-01-15T12:00', 'UTC'), winter);
for (const t of [winter, summer, Date.UTC(2026, 2, 27, 0, 30) / 1000]) assert.equal(fromInput(toInput(t, J), J), t - (t % 60));
assert.equal(fmtTime(winter, 3600, J), '14:00');
assert.equal(fmtTime(winter, 3 * 86400, 'UTC'), '15/01 12:00');
assert.equal(fmtTime(winter + 5, 30, J), '14:00:05');

// day ticks land on the chosen zone's midnight
const days = timeTicks(winter, winter + 5 * 86400, 6, offsetAt(winter, J));
assert.ok(days.every((t) => toInput(t, J).endsWith('T00:00')), days.map((t) => toInput(t, J)).join());

// zone list: machine first (with its offset and where it was read), then browser, UTC, the rest
const z = zoneChoices({ zone: 'Etc/GMT+3', from: 'Show Configuration' }, winter, ['Asia/Tokyo', 'UTC', 'Etc/GMT+3']);
assert.deepEqual(z.slice(0, 3).map((x) => x.value), ['machine', 'browser', 'UTC']);
assert.equal(z[0].label, 'Machine · Etc/GMT+3 (UTC-03:00, Show Configuration)');
assert.ok(z.some((x) => x.value === 'Asia/Tokyo') && z.filter((x) => x.value === 'UTC').length === 1);
assert.deepEqual(zoneChoices(null, winter, []).map((x) => x.value), ['browser', 'UTC']);

// series by their peak inside the window, largest first; text series keep their order
const s = [{ id: 'a', points: [[0, 5], [10, 1], [20, 50]] }, { id: 'b', points: [[0, 9], [10, 7]] }, { id: 'c', points: [[10, 3]] }];
assert.deepEqual(byPeak(s, 0, 15).map((x) => [x.id, x.peak]), [['b', 9], ['a', 5], ['c', 3]]);
assert.deepEqual(byPeak(s, 0, 30).map((x) => x.id), ['a', 'b', 'c']);
const txt = [{ id: 'x', points: [[0, 'up']] }, { id: 'y', points: [[0, 'down']] }];
assert.deepEqual(byPeak(txt, 0, 10).map((x) => x.id), ['x', 'y']);
console.log('zones ok');
