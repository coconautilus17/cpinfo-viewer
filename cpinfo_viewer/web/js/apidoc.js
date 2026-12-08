// API: the server's own OpenAPI description, browsable in the app's style. Built from /api/openapi.json, so it
// always matches the running server; docs/api.md in the repository is the long-form guide with examples.
import { h, clear } from './util.js';
import { guidePage } from './howto.js';

const code = (s) => h('code', {}, s);
const pre = (s) => h('pre', { class: 'howto-pre' }, s);

// The API description is a little Markdown: paragraphs, "- " bullets, **bold** and `code`.
function inline(text) {
  const out = [];
  const rx = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  for (const m of text.matchAll(rx)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(m[0].startsWith('**') ? h('b', {}, m[0].slice(2, -2)) : code(m[0].slice(1, -1)));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function markdown(text) {
  const nodes = [];
  let list = null, para = null;
  const flush = () => { para = null; list = null; };
  for (const raw of (text || '').split('\n')) {
    const line = raw.trimEnd();
    if (!line.trim()) { flush(); continue; }
    if (/^- /.test(line)) {
      para = null;
      if (!list) { list = h('ul', {}); nodes.push(list); }
      list.append(h('li', {}, ...inline(line.slice(2))));
    } else if (list && /^\s+\S/.test(line)) {
      list.lastChild.append(' ', ...inline(line.trim()));
    } else {
      list = null;
      if (!para) { para = h('p', {}); nodes.push(para); } else para.append(' ');
      para.append(...inline(line.trim()));
    }
  }
  return nodes;
}

// A JSON schema as a compact, readable shape: { name: string, members: [{ name: string, regex: boolean }] }
export function shape(schema, spec, depth = 0, seen = new Set()) {
  if (!schema) return 'any';
  if (schema.$ref) {
    const name = schema.$ref.split('/').pop();
    if (seen.has(name) || depth > 5) return name;
    return shape(spec.components.schemas[name], spec, depth, new Set([...seen, name]));
  }
  const alts = schema.anyOf || schema.oneOf;
  if (alts) return alts.map((s) => shape(s, spec, depth, seen)).join(' | ');
  if (schema.enum) return schema.enum.map((v) => JSON.stringify(v)).join(' | ');
  if (schema.const !== undefined) return JSON.stringify(schema.const);
  if (schema.type === 'array') {
    if (schema.prefixItems) return '[' + schema.prefixItems.map((s) => shape(s, spec, depth, seen)).join(', ') + ']';
    return '[' + shape(schema.items, spec, depth, seen) + ']';
  }
  if (schema.type === 'object' || schema.properties) {
    const props = Object.entries(schema.properties || {});
    if (!props.length) {
      return schema.additionalProperties && schema.additionalProperties !== true
        ? `{ <key>: ${shape(schema.additionalProperties, spec, depth, seen)} }` : 'object';
    }
    const req = new Set(schema.required || []);
    const pad = '  '.repeat(depth + 1);
    const rows = props.map(([k, v]) => `${pad}${k}${req.has(k) ? '' : '?'}: ${shape(v, spec, depth + 1, seen)}`);
    return '{\n' + rows.join(',\n') + '\n' + '  '.repeat(depth) + '}';
  }
  if (schema.type === 'string' && schema.format === 'binary') return 'bytes';
  return schema.type || 'any';
}

const METHODS = ['get', 'post', 'put', 'patch', 'delete'];

export function operations(spec) {
  const out = [];
  for (const [path, ops] of Object.entries(spec.paths || {})) {
    for (const m of METHODS) if (ops[m]) out.push({ method: m, path, op: ops[m], tag: (ops[m].tags || ['Other'])[0] });
  }
  return out;
}

function bodyOf(op, spec) {
  const content = op.requestBody?.content;
  if (!content) return null;
  const [type, media] = Object.entries(content)[0];
  return { type, text: shape(media.schema, spec), description: op.requestBody.description };
}

function endpoint({ method, path, op }, spec) {
  const params = op.parameters || [];
  const body = bodyOf(op, spec);
  return h('div', { class: 'api-op', 'data-search': `${method} ${path} ${params.map((p) => p.name).join(' ')} ${op.summary || ''} ${op.description || ''}`.toLowerCase() },
    h('div', { class: 'api-op-head' }, h('span', { class: `api-method api-${method}` }, method.toUpperCase()), h('code', { class: 'api-path' }, path)),
    op.description ? h('p', {}, op.description) : op.summary ? h('p', { class: 'muted' }, op.summary) : null,
    params.length ? h('table', { class: 'api-params' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Parameter'), h('th', {}, 'In'), h('th', {}, 'Type'), h('th', {}, ''))),
      h('tbody', {}, params.map((p) => h('tr', {},
        h('td', {}, code(p.name)), h('td', {}, p.in), h('td', {}, code(shape(p.schema, spec))),
        h('td', { class: 'muted' }, p.required ? 'required' : p.schema && p.schema.default !== undefined ? `default ${JSON.stringify(p.schema.default)}` : 'optional'))))) : null,
    body ? h('div', {}, h('div', { class: 'muted api-body-label' }, `Body (${body.type})${body.description ? ': ' + body.description : ''}`), pre(body.text)) : null);
}

const QUICK = `# list the library, then search one cpinfo
curl -s http://<server>:4434/api/entries
curl -s 'http://<server>:4434/api/entries/<eid>/search?q=fwk&mode=contains'

# search every cpinfo with a regular expression
curl -s 'http://<server>:4434/api/search?q=(?i)fwk_.*crash&mode=regex'

# upload (raw bytes, not multipart), then poll until status and search_status are "ready"
curl -s -X POST --data-binary @gw.info 'http://<server>:4434/api/entries?filename=gw.info&nickname=lab'
curl -s http://<server>:4434/api/entries/<eid>

# change one category in a profile, failing with 409 if someone saved since version 7
curl -s -X PUT -H 'Content-Type: application/json' \\
  -d '{"name":"Logs","members":[{"name":"^/var/log/messages(\\\\.\\\\d+)?$","regex":true}],"replace":true}' \\
  'http://<server>:4434/api/profiles/global/categories/Logs?base_version=7'`;

export async function render(root) {
  clear(root).append(h('div', { class: 'empty' }, 'Loading the API description...'));
  let spec;
  try { spec = await (await fetch('/api/openapi.json')).json(); } catch (e) { clear(root).append(h('div', { class: 'empty' }, 'Could not load /api/openapi.json: ' + e.message)); return; }
  const ops = operations(spec);
  const tags = (spec.tags || []).map((t) => t.name).filter((t) => ops.some((o) => o.tag === t));
  for (const o of ops) if (!tags.includes(o.tag)) tags.push(o.tag);
  const find = h('input', { class: 'field', placeholder: 'Filter endpoints (path or words)', 'aria-label': 'Filter endpoints', style: { maxWidth: '420px', width: '100%' } });
  const sections = [
    ['api-start', 'Start here', () => [
      ...markdown(spec.info.description),
      h('p', {}, 'Interactive version (try calls in the browser): ', h('a', { href: '/api/docs', target: '_blank' }, '/api/docs'),
        '. Machine-readable description for tools and agents: ', h('a', { href: '/api/openapi.json', target: '_blank' }, '/api/openapi.json'), '.'),
      h('h3', {}, 'Examples'), pre(QUICK)]],
    ...tags.map((t) => ['api-' + t.toLowerCase().replace(/[^a-z]+/g, '-'), t,
      () => ops.filter((o) => o.tag === t).map((o) => endpoint(o, spec))]),
  ];
  const { body } = guidePage(root, { route: '#/api', heading: `API (cpinfo-viewer ${spec.info.version})`, intro: [find], sections });
  find.oninput = () => {
    const words = find.value.toLowerCase().split(/\s+/).filter(Boolean);
    for (const el of body.querySelectorAll('.api-op')) el.classList.toggle('hidden', !words.every((w) => el.dataset.search.includes(w)));
  };
}
