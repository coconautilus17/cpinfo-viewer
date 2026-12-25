import test from 'node:test';
import assert from 'node:assert/strict';
import { objMatches, idSummary, sortObjects } from '../../cpinfo_viewer/web/js/cloudguard.js';

const WEB = {
  key: 'A', kind: 'imported', name: 'DC web-tier', type: 'Generic Data Object', datacenter: 'dc-feed', uid: 'A',
  ips: ['192.0.2.10'], props: [['Description', 'Web tier']], ids: [{ label: 'AWS VPC', value: 'vpc-0abc1234def567890' }],
  error_types: [{ text: 'Failed to get object by id: <id> from DCRepository' }], errors: 1, appearances: 3, last_seen: '2026-12-24 19:48:12',
};
const DC = { key: 'B', kind: 'datacenter', name: 'dc-feed', type: 'GenericDataCenter', datacenter: '', uid: 'B', ips: [], props: [],
  ids: [], error_types: [], errors: 0, appearances: 9, last_seen: '2026-12-24 20:00:00' };

test('an object is found by any word of its name, IDs, addresses, properties or errors', () => {
  assert.ok(objMatches(WEB, ''));
  assert.ok(objMatches(WEB, 'vpc-0abc'));
  assert.ok(objMatches(WEB, '192.0.2.10'));
  assert.ok(objMatches(WEB, 'web tier'));
  assert.ok(objMatches(WEB, 'DCRepository dc-feed'));
  assert.ok(!objMatches(WEB, 'azure'));
});

test('objects sort by errors, name, last seen or appearances', () => {
  assert.deepEqual(sortObjects([DC, WEB], 'errors').map((o) => o.key), ['A', 'B']);
  assert.deepEqual(sortObjects([DC, WEB], 'name').map((o) => o.key), ['A', 'B']);   // 'DC web-tier' before 'dc-feed'
  assert.deepEqual(sortObjects([WEB, DC], 'last').map((o) => o.key), ['B', 'A']);
  assert.deepEqual(sortObjects([WEB, DC], 'appearances').map((o) => o.key), ['B', 'A']);
});

test('identifiers seen in the log are summed up by kind, scanner sightings apart', () => {
  const ids = [
    { label: 'AWS security group', value: 'sg-1', how: 'named' }, { label: 'AWS security group', value: 'sg-2', how: 'named' },
    { label: 'AWS network interface', value: 'eni-1', how: 'named' }, { label: 'AWS VPC', value: 'vpc-1', how: 'thread' },
  ];
  assert.equal(idSummary(ids, 'named'), 'AWS security group (2) · AWS network interface (1)');
  assert.equal(idSummary(ids, 'thread'), 'AWS VPC (1)');
  assert.equal(idSummary([], 'named'), '');
});

test('an object is also found by an identifier only the log mentions', () => {
  assert.ok(objMatches({ ...WEB, log_ids: [{ label: 'AWS network interface', value: 'eni-0aaaabbbbccccdddd' }] }, 'eni-0aaaa'));
});
