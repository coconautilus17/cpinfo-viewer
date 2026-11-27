// Thin client for the JSON API. Errors become Error(message) with the server's text.
async function req(method, url, body, raw = false) {
  const opt = { method, headers: {} };
  if (body !== undefined) {
    if (typeof body === 'string' || body instanceof Blob) opt.body = body;
    else { opt.body = JSON.stringify(body); opt.headers['Content-Type'] = 'application/json'; }
  }
  const r = await fetch(url, opt);
  if (!r.ok) {
    let msg = r.status + ' ' + r.statusText;
    try { const j = await r.json(); if (j.error) msg = j.error; } catch {}
    const e = new Error(msg); e.status = r.status; throw e;
  }
  if (raw) return r;
  if (r.status === 204) return null;
  return r.json();
}
const q = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== '')).toString();
const E = (id) => `/api/entries/${encodeURIComponent(id)}`;

export const api = {
  health: () => req('GET', '/api/health'),
  usage: () => req('GET', '/api/usage'),
  entries: (search = '') => req('GET', '/api/entries?' + q({ q: search })),
  entry: (id) => req('GET', E(id)),
  patchEntry: (id, body) => req('PATCH', E(id), body),
  deleteEntry: (id) => req('DELETE', E(id)),
  reindex: (id) => req('POST', E(id) + '/reindex'),
  upload(file, meta, onProgress) {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open('POST', '/api/entries?' + q({ filename: file.name, ...meta }));
      x.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
      x.onload = () => {
        let j = {}; try { j = JSON.parse(x.responseText); } catch {}
        x.status < 300 ? resolve(j) : reject(new Error(j.error || x.statusText));
      };
      x.onerror = () => reject(new Error('Upload failed (network error).'));
      x.send(file);
    });
  },
  tree: (id) => req('GET', E(id) + '/tree'),
  section: (id, sid, profile) => req('GET', `${E(id)}/sections/${sid}?` + q({ profile })),
  lines: (id, sid, start, count) => req('GET', `${E(id)}/sections/${sid}/lines?` + q({ start, count })),
  search: (id, params) => req('GET', `${E(id)}/search?` + q(params)),
  generalInfo: (id, profile) => req('GET', `${E(id)}/general-info?` + q({ profile })),
  categories: (id, profile) => req('GET', `${E(id)}/categories?` + q({ profile })),
  previewCategory: (id, cat) => req('POST', `${E(id)}/categories/preview`, cat),
  table: (id, sid, profile) => req('GET', `${E(id)}/sections/${sid}/table?` + q({ profile })),
  sqliteStructure: (id, sid) => req('GET', `${E(id)}/sections/${sid}/sqlite/structure`),
  sqliteQuery: (id, sid, sql) => req('POST', `${E(id)}/sections/${sid}/sqlite/query`, { sql }),
  exportUrl: (id, sid) => `${E(id)}/sections/${sid}/export`,
  downloadUrl: (id, sid) => `${E(id)}/sections/${sid}/download`,
  originalUrl: (id) => `${E(id)}/original`,
  extraUrl: (id, name) => `${E(id)}/extras/${encodeURIComponent(name)}`,
  exportEdited: (id, sid, text) => req('POST', `${E(id)}/sections/${sid}/export`, text, true),
  profiles: () => req('GET', '/api/profiles'),
  profile: (name) => req('GET', `/api/profiles/${encodeURIComponent(name)}`),
  createProfile: (name, copyFrom) => req('POST', '/api/profiles', { name, copy_from: copyFrom }),
  saveProfile: (name, overrides) => req('PUT', `/api/profiles/${encodeURIComponent(name)}`, overrides),
  renameProfile: (name, newName) => req('PATCH', `/api/profiles/${encodeURIComponent(name)}`, { name: newName }),
  deleteProfile: (name) => req('DELETE', `/api/profiles/${encodeURIComponent(name)}`),
  history: (name) => req('GET', `/api/profiles/${encodeURIComponent(name)}/history`),
  restore: (name, v) => req('POST', `/api/profiles/${encodeURIComponent(name)}/restore/${v}`),
  importProfile: (name, files) => req('POST', `/api/profiles/${encodeURIComponent(name)}/import`, { files }),
  exportProfileUrl: (name) => `/api/profiles/${encodeURIComponent(name)}/export`,
  cpview: (id, source, profile) => req('GET', `${E(id)}/cpview?` + q({ source, profile })),
  cpviewSchema: (id, source) => req('GET', `${E(id)}/cpview/schema?` + q({ source })),
  cpviewSeries: (id, p) => req('GET', `${E(id)}/cpview/series?` + q(p)),
  policy: (id) => req('GET', `${E(id)}/policy`),
  policyObjects: (id, table, search) => req('GET', `${E(id)}/policy/objects?` + q({ table, q: search })),
  policyObject: (id, table, name) => req('GET', `${E(id)}/policy/object?` + q({ table, name })),
  policyDuplicates: (id) => req('GET', `${E(id)}/policy/duplicates`),
  policyRulebase: (id, name) => req('GET', `${E(id)}/policy/rulebase?` + q({ name })),
  settings: () => req('GET', '/api/settings'),
  createShare: (entry, state) => req('POST', '/api/shares', { entry, state }),
  share: (code) => req('GET', `/api/shares/${encodeURIComponent(code)}`),
};
