import test from 'node:test';
import assert from 'node:assert/strict';
import { sharedText } from '../../cpinfo_viewer/web/js/dev.js';

test('the shared text tile says both what it saves on disk and in text, and the store note does not count it twice', () => {
  const s = sharedText({ pieces: 10, uses: 30, raw_bytes: 4e9, stored_bytes: 1e9, raw_bytes_unshared: 9e9, stored_bytes_unshared: 2.5e9 });
  assert.match(s.value, /^1\.[45] GB on disk$/);
  assert.match(s.note, /^4\.[67] GB of text · 10 stored pieces, 30 uses$/);
  assert.match(s.storeNote, /section store is 954 MB, would be 2\.3 GB unshared/);
  assert.match(s.storeNote, /would be .* unshared/);
});
