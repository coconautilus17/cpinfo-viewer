import { test } from 'node:test';
import assert from 'node:assert/strict';
import { tableLabel, columnLabel } from '../../cpinfo_viewer/web/js/cpvnames.js';

test('known tables get their written names', () => {
  assert.equal(tableLabel('UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE'), 'System: CPU, per core');
  assert.equal(tableLabel('fw_network_stats'), 'Firewall: network traffic');
});

test('other tables are read word by word, with the feature area and instance', () => {
  assert.equal(tableLabel('ppak_2_drops_category'), 'SecureXL, instance 2: drops');
  assert.equal(tableLabel('vpn_ike_errors'), 'VPN: IKE errors');
  assert.equal(tableLabel('cpas_host_memory'), 'Active streaming (CPAS): memory');
  assert.equal(tableLabel('totally_unknown_thing'), 'Totally unknown thing');
});

test('columns: abbreviations spelled out, acronyms kept, no doubled words', () => {
  assert.equal(columnLabel('total_conn_rate'), 'Total connection rate');
  assert.equal(columnLabel('if_rx_drops'), 'Interface RX drops');
  assert.equal(columnLabel('conns_per_sec'), 'Connections per second');
  assert.equal(columnLabel('num_of_cpus'), 'Number of CPUs');
  assert.equal(columnLabel('referenced_skbufs_num'), 'Referenced socket buffers count');
  assert.equal(columnLabel('rkbs'), 'Read KB/s');
  assert.equal(columnLabel('Timestamp'), 'Time');
  assert.equal(columnLabel('DocSec_Protected_Attachments'), 'Document Security protected attachments');
});

import { dictionary, matches, explain } from '../../cpinfo_viewer/web/js/cpvdict.js';

test('dictionary: every table explained, grouped by area', () => {
  const d = dictionary();
  const all = d.flatMap((g) => g.tables);
  assert.ok(all.length >= 250);
  assert.ok(all.every((e) => e.text || d.find((g) => g.tables.includes(e)).about));
  assert.ok(d.find((g) => g.area === 'SecureXL').about.includes('SecureXL'));
  assert.match(explain('ppak_2_drops_category').text, /drops, for instance 2/);
});

test('dictionary filter: words in names, raw names, text or columns', () => {
  const g = dictionary().find((x) => x.area === 'System');
  const cpu = g.tables.find((e) => e.raw === 'UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE');
  assert.ok(matches(g, cpu, 'per core'));
  assert.ok(matches(g, cpu, 'um_cpu_ordered'));
  assert.ok(matches(g, cpu, 'system cpu'));
  assert.ok(!matches(g, cpu, 'ipsec'));
});
