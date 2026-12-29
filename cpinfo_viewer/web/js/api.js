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
    let debug;
    try { const j = await r.json(); if (j.error) msg = j.error; debug = j.debug; } catch {}
    const e = new Error(msg); e.status = r.status; e.debug = debug; throw e;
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
  buildFullIndex: (id) => req('POST', E(id) + '/full-index'),
  removeFullIndex: (id) => req('DELETE', E(id) + '/full-index'),
  upload(file, meta, onProgress) {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open('POST', '/api/entries?' + q({ filename: file.name, ...meta }));
      x.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
      x.onload = () => {
        let j = {}; try { j = JSON.parse(x.responseText); } catch {}
        if (x.status < 300) { resolve(j); return; }
        const e = new Error(j.error || x.statusText || `HTTP ${x.status}`); e.status = x.status; e.debug = j.debug; reject(e);
      };
      x.onerror = () => reject(new Error('Upload failed (network error).'));
      x.send(file);
    });
  },
  mirrorTime: (a, b, line, offset) => req('GET', '/api/mirror/time?' + q({ a: a.join(':'), b: b.join(':'), line, offset })),
  mirrorDiff: (a, b, numbers) => req('GET', '/api/mirror/diff?' + q({ a: a.join(':'), b: b.join(':'), numbers: String(numbers) })),
  caseOf: (id) => req('GET', E(id) + '/case'),
  tree: (id) => req('GET', E(id) + '/tree'),
  section: (id, sid, profile) => req('GET', `${E(id)}/sections/${sid}?` + q({ profile })),
  lines: (id, sid, start, count) => req('GET', `${E(id)}/sections/${sid}/lines?` + q({ start, count })),
  search: (id, params) => req('GET', `${E(id)}/search?` + q(params)),
  generalInfo: (id, profile, includeHidden) => req('GET', `${E(id)}/general-info?` + q({ profile, include_hidden: includeHidden ? 'true' : undefined })),
  setInfoHidden: (name, tab, label, hidden) => req('PUT', `/api/profiles/${encodeURIComponent(name)}/general-info/hidden`, { tab, label, hidden }),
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
  // one category; baseVersion: the profile version it was read at (a 409 means someone else saved since)
  putCategory: (name, catName, cat, baseVersion) => req('PUT', `/api/profiles/${encodeURIComponent(name)}/categories/${encodeURIComponent(catName)}?` + q({ base_version: baseVersion }), cat),
  deleteCategory: (name, catName, baseVersion) => req('DELETE', `/api/profiles/${encodeURIComponent(name)}/categories/${encodeURIComponent(catName)}?` + q({ base_version: baseVersion })),
  renameProfile: (name, newName) => req('PATCH', `/api/profiles/${encodeURIComponent(name)}`, { name: newName }),
  deleteProfile: (name) => req('DELETE', `/api/profiles/${encodeURIComponent(name)}`),
  history: (name) => req('GET', `/api/profiles/${encodeURIComponent(name)}/history`),
  restore: (name, v) => req('POST', `/api/profiles/${encodeURIComponent(name)}/restore/${v}`),
  importProfile: (name, files) => req('POST', `/api/profiles/${encodeURIComponent(name)}/import`, { files }),
  exportProfileUrl: (name) => `/api/profiles/${encodeURIComponent(name)}/export`,
  cpview: (id, source, profile) => req('GET', `${E(id)}/cpview?` + q({ source, profile })),
  cpviewSchema: (id, source) => req('GET', `${E(id)}/cpview/schema?` + q({ source })),
  cpviewSeries: (id, p) => req('GET', `${E(id)}/cpview/series?` + q(p)),
  cpviewMoment: (id, p) => req('GET', `${E(id)}/cpview/moment?` + q(p)),
  cpviewScreens: (id, source) => req('GET', `${E(id)}/cpview/screens?` + q({ source })),
  cpviewScreen: (id, p) => req('GET', `${E(id)}/cpview/screen?` + q(p)),
  cpviewSection: (name, sec) => req('GET', `/api/profiles/${encodeURIComponent(name)}/cpview/${encodeURIComponent(sec)}`),
  putCpviewSection: (name, sec, body) => req('PUT', `/api/profiles/${encodeURIComponent(name)}/cpview/${encodeURIComponent(sec)}`, body),
  deleteCpviewSection: (name, sec) => req('DELETE', `/api/profiles/${encodeURIComponent(name)}/cpview/${encodeURIComponent(sec)}`),
  restoreCpviewStarter: (name) => req('POST', `/api/profiles/${encodeURIComponent(name)}/cpview-starter`),
  policy: (id) => req('GET', `${E(id)}/policy`),
  topology: (id, domain) => req('GET', `${E(id)}/topology?` + q({ domain })),
  perfSummary: (id) => req('GET', `${E(id)}/perf-summary`),
  cloudguardAvailable: (id) => req('GET', `${E(id)}/cloudguard/available`),
  cloudguard: (id) => req('GET', `${E(id)}/cloudguard`),
  cloudguardObjects: (id) => req('GET', `${E(id)}/cloudguard/objects`),
  cloudguardLog: (id, key, f = {}) => req('GET', `${E(id)}/cloudguard/log?` + q({ object: key, problem: f.problem || '', type: f.type || '', how: f.how || '', q: f.q || '', limit: f.limit || 2000 })),
  renderUrl: (id, sid) => `${E(id)}/sections/${sid}/render`,
  attach: (id, file) => req('POST', `${E(id)}/attachments?` + q({ filename: file.name }), file),
  // Several log files at once: all but the last are only stored, the last re-indexes the entry once with all of them.
  // Returns the names that were refused, with why; when the last one is refused, the entry is re-indexed anyway.
  attachAll: async (id, files) => {
    const refused = [];   // "name: reason" per file; refused.details: the tracebacks (debug mode)
    refused.details = [];
    let stored = 0;
    for (const [i, f] of [...files].entries()) {
      const last = i === files.length - 1;
      try {
        await req('POST', `${E(id)}/attachments?` + q({ filename: f.name, reindex: last ? undefined : 'false' }), f);
        stored++;
      } catch (e) { refused.push(`${f.name}: ${e.message}`); if (e.debug) refused.details.push(`${f.name}\n${e.debug}`); if (last && stored) await req('POST', E(id) + '/reindex'); }
    }
    return refused;
  },
  detach: (id, n) => req('DELETE', `${E(id)}/attachments/${n}`),
  detachVs: (id, vsid) => req('POST', `${E(id)}/vs/${vsid}/detach`),
  policyObjects: (id, table, search) => req('GET', `${E(id)}/policy/objects?` + q({ table, q: search })),
  policyObject: (id, table, name) => req('GET', `${E(id)}/policy/object?` + q({ table, name })),
  policyDuplicates: (id) => req('GET', `${E(id)}/policy/duplicates`),
  policyRulebase: (id, name) => req('GET', `${E(id)}/policy/rulebase?` + q({ name })),
  settings: () => req('GET', '/api/settings'),
  actions: (lines) => req('GET', '/api/actions?' + q({ lines })),
  setDebug: (on) => req('PUT', '/api/actions/debug', { on }),
  createShare: (entry, state) => req('POST', '/api/shares', { entry, state }),
  share: (code) => req('GET', `/api/shares/${encodeURIComponent(code)}`),
};
