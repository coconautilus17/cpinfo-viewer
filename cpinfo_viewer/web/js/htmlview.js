// HTML sections (cpm_doctor's report and the like) shown rendered, in a sandboxed frame: the report's own script runs,
// but without allow-same-origin it cannot reach the viewer's storage, cookies or API (the server sends the same
// sandbox as a CSP). Links open in a new tab.
import { h } from './util.js';

/** Whether a section path is an HTML file (an added log's @srcN suffix ignored). */
export function isHtml(path) {
  return /\.html?$/i.test(String(path || '').replace(/@src\d+$/, ''));
}

export function renderedFrame(url, title) {
  return h('iframe', { class: 'html-frame', src: url, title: title || 'Rendered report',
    sandbox: 'allow-scripts allow-popups allow-popups-to-escape-sandbox', referrerpolicy: 'no-referrer' });
}
