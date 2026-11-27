import assert from 'node:assert/strict';
import { groupTopics, TOPIC_MIN_SECTIONS } from '../../cpinfo_viewer/web/js/topics.js';

let id = 1;
const it = (label) => ({ id: id++, label });
const health = ['ethtool', 'ethtool lo', 'ethtool -i lo', 'ethtool -S eth0', 'ethtool eth0', 'ifconfig -a', 'ipsctl -a',
  'df -k', 'df -ahT', 'du -shL /opt', 'smartctl --all /dev/sda', 'Free Memory Information - free -k -t',
  'Additional Memory Information (meminfo)', 'Additional Cpu Information (cpuinfo)', 'OS Assets', 'show version all',
  'List PCI devices -lspci -vv', 'FireWall-1 Version Information', 'uname -a', 'something odd'].map(it);
const g = groupTopics(health);
const names = g.groups.map((x) => x.name);
assert.deepEqual(names, ['Interfaces', 'Disk and storage', 'Memory', 'Hardware and platform']);
const ifs = g.groups[0];
assert.deepEqual(ifs.items.map((x) => x.label), ['ethtool', 'ifconfig -a']);          // no interface named
assert.deepEqual(ifs.subs.map((s) => [s.name, s.items.length]), [['eth0', 2], ['lo', 2]]);
const hw = g.groups[3];
assert.deepEqual(hw.items.map((x) => x.label), ['OS Assets', 'show version all', 'List PCI devices -lspci -vv', 'uname -a']);
// single-section topics fall into "rest" (CPU, Versions, Firewall here), plus the unmatched one
assert.deepEqual(g.rest.map((x) => x.label).sort(),
  ['Additional Cpu Information (cpuinfo)', 'FireWall-1 Version Information', 'ipsctl -a', 'something odd'].sort());
// small categories are not grouped
assert.equal(TOPIC_MIN_SECTIONS, 7);
const small = groupTopics(health.slice(0, 6));
assert.equal(small.groups.length, 0);
assert.equal(small.rest.length, 6);
console.log('topics.test: ok');
