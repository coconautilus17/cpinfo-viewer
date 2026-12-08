import assert from 'node:assert/strict';
import { shape, operations } from '../../cpinfo_viewer/web/js/apidoc.js';

const spec = {
  components: { schemas: {
    M: { type: 'object', properties: { name: { type: 'string' }, regex: { type: 'boolean', default: false } }, required: ['name'] },
    C: { type: 'object', properties: { name: { type: 'string' }, members: { type: 'array', items: { $ref: '#/components/schemas/M' } },
      auto: { anyOf: [{ type: 'object', properties: { keywords: { type: 'array', items: { type: 'string' } } }, required: ['keywords'] }, { type: 'null' }] },
      self: { $ref: '#/components/schemas/C' } }, required: ['name'] },
  } },
  paths: { '/a': { get: { tags: ['T'] }, put: { tags: ['T'] } }, '/b': { post: {} } },
};
assert.equal(shape({ $ref: '#/components/schemas/M' }, spec), '{\n  name: string,\n  regex?: boolean\n}');
const c = shape({ $ref: '#/components/schemas/C' }, spec);
assert.match(c, /members\?: \[\{\n {4}name: string,/);
assert.match(c, /auto\?: \{\n {4}keywords: \[string\]\n {2}\} \| null/);
assert.match(c, /self\?: C/);   // recursion stops at the type name
assert.equal(shape({ type: 'object', additionalProperties: { type: 'string' } }, spec), '{ <key>: string }');
assert.equal(shape({ type: 'string', format: 'binary' }, spec), 'bytes');
assert.equal(shape({ type: 'array', prefixItems: [{ type: 'integer' }, { type: 'integer' }] }, spec), '[integer, integer]');
assert.deepEqual(operations(spec).map((o) => `${o.method} ${o.path} ${o.tag}`), ['get /a T', 'put /a T', 'post /b Other']);
console.log('apidoc ok');
