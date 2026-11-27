import assert from 'node:assert/strict';
import { paneWidth, toFraction } from '../../cpinfo_viewer/web/js/split.js';

// a drag stores a fraction of the container, never pixels
assert.equal(toFraction(300, 1200), 0.25);
// the fraction scales with the container
assert.equal(paneWidth(0.25, 1200, 180, 360), 300);
assert.equal(paneWidth(0.25, 2400, 180, 360), 600);
// never below the pane's own minimum
assert.equal(paneWidth(0.05, 1200, 180, 360), 180);
// never squeezes the rest below its minimum
assert.equal(paneWidth(0.9, 1200, 180, 360), 840);
// container too small for both minimums: the rest wins, pane keeps what is left (but not negative)
assert.equal(paneWidth(0.5, 400, 180, 360), 40);
assert.equal(paneWidth(0.5, 100, 180, 360), 0);
console.log('split ok');
