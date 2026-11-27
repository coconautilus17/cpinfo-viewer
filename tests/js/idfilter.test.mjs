import assert from 'node:assert/strict';
import { idFilter } from '../../cpinfo_viewer/web/js/idfilter.js';

const cores = ['0', '1', '2', '3', '4', '5', '6', '7'];
const pick = (text, ids = cores) => ids.filter(idFilter(text));
assert.deepEqual(pick(''), cores);                       // empty: everything
assert.deepEqual(pick('0-3, 7'), ['0', '1', '2', '3', '7']);
assert.deepEqual(pick('5'), ['5']);
assert.deepEqual(pick(' 6 - 4 '), ['4', '5', '6']);      // reversed range and spaces
assert.deepEqual(pick('!2'), ['0', '1', '3', '4', '5', '6', '7']);   // exclusion only: all but
assert.deepEqual(pick('0-3,!1'), ['0', '2', '3']);
// names (interfaces, processes): exact, case-insensitive; trailing * is a prefix
const ifs = ['eth0', 'eth1', 'eth10', 'lo', 'Mgmt'];
assert.deepEqual(pick('eth1', ifs), ['eth1']);
assert.deepEqual(pick('eth*, mgmt', ifs), ['eth0', 'eth1', 'eth10', 'Mgmt']);
// "CPU 3" style ids still match by their number
assert.deepEqual(pick('1-2', ['CPU 0', 'CPU 1', 'CPU 2']), ['CPU 1', 'CPU 2']);
console.log('idfilter ok');
