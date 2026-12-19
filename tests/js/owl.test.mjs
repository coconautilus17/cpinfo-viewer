import test from 'node:test';
import assert from 'node:assert/strict';
import { isSearchField, prefixIds } from '../../cpinfo_viewer/web/js/owl.js';

test('search fields are the boxes that find, search or filter', () => {
  assert.ok(isSearchField({ tagName: 'INPUT', type: 'search', placeholder: '' }));
  assert.ok(isSearchField({ tagName: 'INPUT', type: 'text', placeholder: 'Search all sections' }));
  assert.ok(isSearchField({ tagName: 'INPUT', type: 'text', placeholder: 'Find in section' }));
  assert.ok(isSearchField({ tagName: 'INPUT', type: 'text', placeholder: 'Filter rows' }));
  assert.ok(!isSearchField({ tagName: 'INPUT', type: 'text', placeholder: 'Nickname' }));
  assert.ok(!isSearchField({ tagName: 'SELECT', type: '', placeholder: 'Find' }));
  assert.ok(!isSearchField(null));
});

test('the inline owl gets its own ids so it cannot clash with the page', () => {
  const svg = '<svg><title>x</title><defs><g id="eye"/><linearGradient id="ink"/></defs>'
    + '<path fill="url(#ink)"/><use xlink:href="#eye"/><use href="#eye"/></svg>';
  const out = prefixIds(svg, 'owl-');
  assert.equal(out, '<svg><defs><g id="owl-eye"/><linearGradient id="owl-ink"/></defs>'
    + '<path fill="url(#owl-ink)"/><use xlink:href="#owl-eye"/><use href="#owl-eye"/></svg>');
});
