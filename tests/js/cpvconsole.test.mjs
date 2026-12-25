import test from 'node:test';
import assert from 'node:assert/strict';
import { chain, cpvViewOf, fmtCpview, fmtMoment, headerPath, leafOf, navigate, numericColumns, pathOf } from '../../cpinfo_viewer/web/js/cpvconsole.js';

const MENUS = [
  { name: 'Overview', view: 'TOP-Overview' },
  { name: 'Network', children: [{ name: 'Interfaces', children: [{ name: 'Overview', view: 'If-Ov' }, { name: 'Traffic', view: 'If-Tr' }] }] },
  { name: 'CPU', children: [{ name: 'Overview', children: [{ name: 'Host', view: 'CPU-Ov' }] }, { name: 'Processes', view: 'TOP-Process' }] },
];

test('the console view is the default in the Console theme only, and a choice made sticks in every theme', () => {
  assert.equal(cpvViewOf(undefined, 'console'), 'console');
  assert.equal(cpvViewOf(undefined, 'panes'), 'charts');
  assert.equal(cpvViewOf('charts', 'console'), 'charts');
  assert.equal(cpvViewOf('console', 'studio'), 'console');
});

test('a menu shows the chain of first items down to a view, as CPView does', () => {
  const rows = chain(MENUS, [1]);
  assert.deepEqual(rows.map((r) => r.items[r.sel].name), ['Network', 'Interfaces', 'Overview']);
  assert.equal(leafOf(MENUS, [1]), 'If-Ov');
  assert.equal(headerPath(MENUS, [1], 0), 'CPVIEW.Network');
  assert.equal(headerPath(MENUS, [1, 0, 1], 2), 'CPVIEW.Network.Interfaces.Traffic');
});

test('arrows move along the cursor level and in and out of submenus; Home goes back to the top', () => {
  let nav = { path: [0], depth: 0, mode: 'menu' };
  nav = navigate(MENUS, nav, 'ArrowRight'); nav = navigate(MENUS, nav, 'ArrowRight');
  assert.equal(headerPath(MENUS, nav.path, nav.depth), 'CPVIEW.CPU');
  assert.equal(leafOf(MENUS, nav.path), 'CPU-Ov');
  nav = navigate(MENUS, nav, 'ArrowDown');
  nav = navigate(MENUS, nav, 'ArrowRight');
  assert.equal(leafOf(MENUS, nav.path), 'TOP-Process');
  assert.deepEqual(navigate(MENUS, nav, 'ArrowDown'), nav);                // a view has nothing below
  nav = navigate(MENUS, nav, 'ArrowRight');                                // wraps
  assert.equal(headerPath(MENUS, nav.path, nav.depth), 'CPVIEW.CPU.Overview');
  nav = navigate(MENUS, nav, 'ArrowUp');
  assert.equal(nav.depth, 0);
  nav = navigate(MENUS, nav, 'ArrowLeft'); nav = navigate(MENUS, nav, 'ArrowLeft'); nav = navigate(MENUS, nav, 'ArrowLeft');
  assert.equal(headerPath(MENUS, nav.path, nav.depth), 'CPVIEW.CPU');           // wraps left
  assert.deepEqual(navigate(MENUS, nav, 'Home'), { path: [0], depth: 0, mode: 'menu' });
});

test('Enter scrolls the screen (arrows stop moving the menus) until Esc; Tab still moves sideways', () => {
  let nav = navigate(MENUS, { path: [2], depth: 0, mode: 'menu' }, 'Enter');
  assert.equal(nav.mode, 'view');
  assert.deepEqual(navigate(MENUS, nav, 'ArrowRight'), nav);
  assert.equal(headerPath(MENUS, navigate(MENUS, nav, 'Tab').path, 0), 'CPVIEW.Overview');
  assert.equal(navigate(MENUS, nav, 'Escape').mode, 'menu');
});

test('a saved path by names comes back as far as it still exists', () => {
  assert.deepEqual(pathOf(MENUS, ['CPU', 'Processes']), [2, 1]);
  assert.deepEqual(pathOf(MENUS, ['CPU', 'Gone', 'X']), [2]);
});

test('times as the page and as CPView print them', () => {
  assert.equal(fmtMoment(1798134771, 'UTC'), '2026-12-24 17:52:51');
  assert.equal(fmtCpview(1798134771, 'UTC'), '24Dec2026 17:52:51');
  assert.equal(fmtMoment(null, 'UTC'), '');
});

test('number columns are the ones whose cells (blanks aside) are all numbers as CPView prints them', () => {
  const c = (t) => ({ text: t });
  assert.deepEqual(numericColumns(['Name', 'Rate', 'Used', 'State'],
    [[c('eth0'), c('1,234'), c('43.29%'), c('up')], [c('eth1'), c('N/A'), c('4,620MB'), c('-')]]), [false, true, true, false]);
  assert.deepEqual(numericColumns(['x'], [[c('-')]]), [false]);
});
