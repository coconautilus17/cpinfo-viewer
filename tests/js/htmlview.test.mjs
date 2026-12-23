import assert from 'node:assert/strict';
import { isHtml } from '../../cpinfo_viewer/web/js/htmlview.js';

assert.ok(isHtml('/opt/CPrt-R82/bin/cpm_doctor_report23_12_2026-22_57_29.html'));
assert.ok(isHtml('report.HTM'));
assert.ok(isHtml('/sources/1/report.html@src1'));
assert.ok(!isHtml('/var/log/messages'));
assert.ok(!isHtml('fw ctl pstat'));
assert.ok(!isHtml('page.html.bak'));
console.log('htmlview ok');
