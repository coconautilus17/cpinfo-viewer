# cpinfo-viewer API

Everything the web page does goes through this JSON API, so a script or an AI agent can do anything a person
can: upload cpinfos, browse and search them, read general info and tables, query embedded databases, chart
CPView history, look at objects and policy, and edit categories and profiles.

Three ways to read this reference:

- **This file**: the guide, with workflows and examples.
- **The API tab** in the app (after How to): every endpoint of the running server, built from its own
  description, with a filter.
- **`/api/docs`** (interactive, try calls in the browser) and **`/api/openapi.json`** (machine-readable, for
  tools and agents that load OpenAPI).

The base URL is the server's address, for example `http://<server>:4434`. There are no logins: the tool is
meant for an internal network, and anyone who can reach it can use the whole API.

## Conventions

**Errors** are JSON `{"error": "message"}` with a status code:

| Status | Meaning |
|---|---|
| 400 | Bad input: an invalid rule or regex, an unknown search mode, a file that is not a cpinfo |
| 403 | Read-only: the `default` profile, or a `global` profile folder the server cannot write |
| 404 | No such cpinfo, section, profile, category or share |
| 408 | A regex search ran out of time (20 s): make the pattern more specific or narrow the scope |
| 409 | The cpinfo is still being indexed (retry shortly), or a `base_version` is stale (see Profiles) |
| 422 | A request body does not fit its schema; `detail` lists each field, `error` sums them up |

```json
{"error": "body.name: Field required",
 "detail": [{"type": "missing", "loc": ["body", "name"], "msg": "Field required", "input": {"members": []}}]}
```

**Ids.** `eid` is a cpinfo id from `GET /api/entries`. `sid` is a section id from the cpinfo's tree; section
ids are stable for a given upload.

**Profiles.** Calls that apply rules (categories, general info, tables, viewers, CPView presets) take
`profile`. It defaults to `default`, the built-in rules. The page uses `global` (the shared profile) unless a
person picked another one, so pass `profile=global` to see what people see.

**Regular expressions** are Python's (`re`), with DiagnosticsView's .NET named groups `(?<name>...)` accepted
too. They are case-sensitive unless they start with `(?i)`.

## Workflow: find a cpinfo and read it

```sh
curl -s http://<server>:4434/api/entries?q=6-0001          # filter on nickname, case, host, version, note
```

```json
[{"id": "c5c2eeba3ad04c1fa26a430d757c62dd", "filename": "gw.info", "nickname": "lab-gw", "case_number": "6-0001",
  "note": "", "status": "ready", "error": null, "progress": 1.0, "uploaded_at": "2026-12-03T18:41:19+00:00",
  "size_bytes": 17190, "disk_bytes": 92273,
  "facts": {"Hostname": "synthetic-gw", "Type": "Management", "Version": "R82", "Model": "Check Point Open Server"},
  "extras": [], "search_status": "ready", "search_progress": 1.0, "kind": "cpinfo", "cpview": [],
  "keep": false, "full_status": "", "full_progress": 0.0, "full_bytes": 0,
  "expires_at": "2026-12-18T18:41:19+00:00"}]
```

`status` is `indexing`, `ready` or `failed`: sections can be read once it is `ready`. `search_status` turns
`ready` a little later; until then search answers 409. `kind` is `cpview` for a CPView history database
uploaded on its own (no sections, only CPView calls). `full_status` is the optional full index (see Search):
empty when there is none, then `building`, `ready` or `failed`; `full_bytes` is its size on disk.

Then the tree, and lines of a section:

```sh
curl -s http://<server>:4434/api/entries/<eid>/tree
curl -s 'http://<server>:4434/api/entries/<eid>/sections/2/lines?start=1&count=2000'
```

```json
[{"id": 0, "name": "General Info", "kind": "section", "lines": 7, "uue": false, "children": []},
 {"id": 2, "name": "CP Status", "kind": "section", "lines": 4, "uue": false, "children": [
   {"id": 3, "name": "CP Status - FW", "kind": "subsection", "lines": 4, "uue": false, "children": []}]},
 {"id": null, "name": "Files", "kind": "folder", "children": [
   {"id": null, "name": "var", "kind": "folder", "children": ["..."]}]}]
```

```json
{"start": 1, "total": 4, "lines": ["==========", "CP Status", "=========="]}
```

Embedded files sit under `Files` by path; their node has `path` (the full path, which is the section's name).
Folders have `id: null`. `lines` returns at most 5000 lines per call; page with `start`. `uue: true` marks an
embedded binary (for example a SQLite database): download it decoded, or query it (below).

`GET /api/entries/<eid>/general-info?profile=global` sums up the machine by tab:

```json
{"Device": [["Hostname", "synthetic-gw"], ["Type", "MGMT"], ["Version", "R82 - Build 777"]],
 "Hardware": [["Platform", "VMware Virtual Platform"], ["Cores", "4"]]}
```

A profile can hide lines (the shipped `global` profile hides "Management Version", which repeats Version on a
management server). `include_hidden=true` lists every line as `[label, value, hidden]`; hide or show one with:

```sh
curl -s -X PUT -H 'Content-Type: application/json' \
  -d '{"tab": "Device", "label": "Management Version", "hidden": false}' \
  'http://<server>:4434/api/profiles/global/general-info/hidden?base_version=7'
```

Showing a line again removes an override that only hid a built-in line, so the built-in rule applies again.

## Workflow: search

One cpinfo:

```sh
curl -s 'http://<server>:4434/api/entries/<eid>/search?q=synthetic-gw&mode=contains&limit=500'
```

```json
{"hits": [{"section_id": 11, "line": 7, "snippet": "\u0002synthetic-gw\u0003", "section": "hostname"},
          {"section_id": 13, "line": 8, "snippet": "Linux \u0002synthetic-gw\u0003 4.18.0 ...", "section": "uname -a"}],
 "truncated": false}
```

- `mode`: `word` (whole words, the default), `contains` (any text, case-insensitive) or `regex` (a regular
  expression, Python syntax, matched against each line, case-sensitive unless it starts with `(?i)`). These are
  the Viewer's Word, Contains and Regex buttons.
- Scope: `section=<sid>`, `sections=<sid>,<sid>,...` (ranges allowed: `sections=4,10-250`), or `category=<name>` (with `profile`).
- `line` is the line number in the section (the same numbering as `lines`). Each match in `snippet` is wrapped
  in `\x02` ... `\x03`. `truncated` is true when `limit` (at most 5000) was reached.

**Full index.** `word` searches are always fast. `contains` and `regex` read every line of the cpinfo, unless
the cpinfo has the optional full index: then they read only the parts that contain the search text (for a
regex, the plain text it must contain, such as `Take:` in `Take:\s*(\d+)`). The answers are the same either
way. The full index takes extra disk, a sixth to a quarter of the uncompressed cpinfo, so it is built only on request:

```sh
curl -s -X POST 'http://<server>:4434/api/entries/<eid>/full-index'     # 202; full_status "building", then "ready"
curl -s -X DELETE 'http://<server>:4434/api/entries/<eid>/full-index'   # removes it; 409 while building
```

A regex with no plain text of 3 or more characters that every match needs (`\d+`, `(eth|bond)\d`) still reads
every line.

Every cpinfo at once (or the ones in `entries`), `limit` per cpinfo:

```sh
curl -s 'http://<server>:4434/api/search?q=(?i)fwk_.*crash&mode=regex&limit=50'
curl -s 'http://<server>:4434/api/search?q=sim_dbg&entries=<eid1>,<eid2>'
```

```json
{"results": [{"entry": "c5c2...", "nickname": "lab-gw", "case_number": "6-0001", "filename": "gw.info",
              "hits": [{"section_id": 11, "line": 7, "snippet": "...", "section": "hostname"}], "truncated": false},
             {"entry": "9f1e...", "nickname": "", "case_number": "", "filename": "other.info",
              "hits": [], "truncated": false, "error": "The search index is still being built (40%). ..."}]}
```

A cpinfo that cannot be searched (still indexing, a CPView database on its own, no such category) gets an
`error` and no hits; the others still answer. CPView-only uploads are left out unless named in `entries`.

## Workflow: categories

`GET /api/entries/<eid>/categories?profile=global` gives every category with the section ids it holds:

```json
{"Memory": [16, 17], "Networking": [18, 19, 20, 21], "VPN": [30]}
```

**Try a category before saving it**, on a real cpinfo:

```sh
curl -s -X POST -H 'Content-Type: application/json' \
  -d '{"name": "Eth", "members": [{"name": "^ethtool eth\\d$", "regex": true}]}' \
  http://<server>:4434/api/entries/<eid>/categories/preview
```

```json
{"ids": [19, 20], "why": {"19": "regex: ^ethtool eth\\d$", "20": "regex: ^ethtool eth\\d$"},
 "names": {"19": "ethtool eth0", "20": "ethtool eth1"}, "excluded": []}
```

A category:

```json
{"name": "Eth",
 "members": [{"name": "ethtool eth0", "regex": false}, {"name": "^ethtool eth\\d$", "regex": true}],
 "auto": {"keywords": ["ethtool"], "words": ["sic"], "match_content": false, "min_hits": 3},
 "exclude": ["ethtool lo"],
 "replace": true, "hidden": false}
```

- `members`: sections added by hand. With `regex: false` the name is matched exactly first, then
  tolerantly (case and spacing, a shorter prefix, small typos); with `regex: true` it is a regular expression searched in each section name.
- `auto` (or `null`): picks sections automatically: `keywords` anywhere in the name or path, `words` as whole
  words, optionally content with at least `min_hits` hits per section.
- `exclude`: section names the automatic pickers leave out (members added by hand are never excluded).
- `replace`: in a profile, replace a built-in category of the same name instead of adding to it. `hidden`:
  hide the built-in category of that name.

**Save one category** in a profile (create, change or rename):

```sh
curl -s -X PUT -H 'Content-Type: application/json' -d @eth.json \
  'http://<server>:4434/api/profiles/global/categories/Eth?base_version=7'
```

```json
{"profile": "global", "category": "Eth", "version": 8}
```

The path names the category being saved. A different `name` in the body renames it. `GET` on the same path
returns `effective` (what applies) and `override` (what the profile stores), and `DELETE` removes the
override.

**Lost updates.** Every profile save makes a new version. Read the profile's `version` (from
`GET /api/profiles/<name>` or `GET /api/profiles/<name>/categories/<category>`) and send it back as
`base_version`: if someone saved in between, the call is refused with 409 and nothing changes. Read again and
redo the change. Without `base_version` the last save wins.

## Workflow: tables, databases, CPView, policy

- `GET /api/entries/<eid>/sections/<sid>/table?profile=global`: a section as table blocks, by its table rule
  (or a detected layout).
- `GET /api/entries/<eid>/sections/<sid>/sqlite/structure` and
  `POST /api/entries/<eid>/sections/<sid>/sqlite/query` with `{"sql": "select * from t", "limit": 100}`: an
  embedded SQLite database, read-only (at most 1000 rows, 10 s).
- `GET /api/entries/<eid>/policy`: object tables, legacy rulebases and duplicate IP count from
  `objects_5_0.C` / `rulebases_5_0.fws` (`available: false` when the cpinfo has none). Then
  `policy/objects?table=network_objects&q=...`, `policy/object?table=...&name=...`, `policy/duplicates`,
  `policy/rulebase?name=...`.

## Workflow: CPView history and sections

A cpinfo's CPView history databases are listed in its record (`cpview`). The overview gives the time range and
the profile's sections, each resolved for this database (only series whose table has data):

```sh
curl -s 'http://<server>:4434/api/entries/<eid>/cpview?profile=global'
```

```json
{"sources": ["gw_3_12_2026_20_52.CPViewDB.dat.gz"], "source": "gw_3_12_2026_20_52.CPViewDB.dat.gz",
 "range": [1796330742, 1796331120], "samples": 8,
 "presets": [{"name": "Performance", "user": false, "series": [{"name": "Overall", "table": "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE",
               "axis_x": "Timestamp", "axis_y": "cpu_usage", "identifier": "name_of_cpu", "type": "Line", "color": null, "available": true}]},
             {"name": "Disk I/O", "user": true, "series": ["..."]}],
 "starter_missing": ["VPN health"]}
```

`user: false` is a predefined section (built-in rules), `user: true` one saved in the profile. `source=` picks
another database when there are several. Then:

- `GET /api/entries/<eid>/cpview/schema`: every table with its columns (`enum` marks a column of named values)
  and row count. Use it to find what to chart.
- `GET /api/entries/<eid>/cpview/series?table=...&y=...&identifier=...&start=...&end=...&points=2000`: the
  points of one chart, one line per `identifier` value (per core, interface, device). Times are Unix seconds;
  `points` thins long ranges.

**Make a section** (what Save charts as section does): a name and its charts, saved in a profile.

```sh
curl -s -X PUT -H 'Content-Type: application/json' -d '{"name": "Disk I/O", "series": [
    {"name": "Utilization %", "table": "UM_STAT_UM_IOSTAT_UM_IOSTAT_TABLE", "axis_y": "util", "identifier": "device_name"},
    {"name": "Latency (await ms)", "table": "UM_STAT_UM_IOSTAT_UM_IOSTAT_TABLE", "axis_y": "await", "identifier": "device_name"}]}' \
  'http://<server>:4434/api/profiles/global/cpview/Disk%20I%2FO?base_version=12'
```

```json
{"profile": "global", "section": "Disk I/O", "version": 13}
```

A series names a `table` and an `axis_y` column (`axis_x` is `Timestamp`); `identifier` splits it per core,
interface or device, and `type` is `Line` (default), `Scatter` or `Marker`. A database that lacks a series'
table or columns, or whose table is empty, leaves that chart out. Predefined section names are refused (400).
To add charts to a section, `GET /api/profiles/<name>/cpview/<section>`, append to `series`, and `PUT` it
back; an edited section keeps its place. A different `name` in the body renames it. `DELETE` on the same path
removes it.

**Starter sections.** The shared profile ships sections for drops, acceleration paths, kernel memory, CPU
interrupts and spikes, disk I/O, process leaks, VPN health and the management server. `starter_missing` in the
overview lists those a profile lacks, and this adds them back (sections it still has are left as they are):

```sh
curl -s -X POST 'http://<server>:4434/api/profiles/global/cpview-starter'
```

```json
{"profile": "global", "restored": ["VPN health"], "version": 14}
```

The order of user-defined sections on the page is kept by each browser, not in the profile, so the API has no
order to set.

## Workflow: performance

`GET /api/entries/{eid}/perf-summary` reads acceleration, CoreXL, firewall memory, connections, licenses and
Identity Awareness from the upload's command output (cpinfo or cpdata_collector names), and on a management server
the cpm_doctor JSON report. `checks` lists the health check and cpm_doctor results, errors and warnings first. Every
row and check carries `source`, the section to read with `/sections/{sid}/lines`. Rows whose command is not in the
upload are left out. `snapshots` holds one moment's values as tables and bars (`title`, `kind` table or bars,
`columns`, `rows`, `source`, `note`, `group`): cpview -p per CPView area, vmstat, top's busiest threads and
cpm_doctor's slowest tests.

```bash
curl -s 'http://<server>:4434/api/entries/<eid>/perf-summary' | jq '.rows[] | select(.status != "ok")'
```

## Workflow: CloudGuard Controller

`GET /api/entries/{eid}/cloudguard` reads `cpstat vsec` (the state of each data center now) and every
`cloud_proxy.elg` in the upload (the history: mapping runs that finished or failed, why, since when, and the
scanner's own errors). `available` is false when the upload has neither. Times are the machine's local time.
Every rotation (`cloud_proxy.elg.N.gz`, a controller collection keeps about 100) is read once while the entry is
indexed, into `cloudguard.db` in the entry folder, so these calls answer at once whatever the log's size. An entry
indexed before that reads its log in the background on the first call: until it is done, `/cloudguard` and
`/cloudguard/objects` answer `{"available": false, "building": {"bytes", "files", "progress", "started",
"estimate_s", "estimate", "remaining"}}` (poll them). Each build adds a line to `cloudguard_builds.jsonl` in the data
folder (sizes, seconds, the estimate given; no names).

```bash
curl -s 'http://<server>:4434/api/entries/<eid>/cloudguard' | jq '.datacenters[] | select(.health == "bad") | {name, status, failing_since, reasons}'
```

## Workflow: topology

`GET /api/entries/{eid}/topology` describes the Check Point machines the cpinfo knows and how they connect. It is
built from the cpinfo's own files only and returns `{"available": false}` when there is nothing to draw.

```bash
curl -s 'http://<server>:4434/api/entries/<eid>/topology'
curl -s 'http://<server>:4434/api/entries/<eid>/topology?domain=Domain_A_Server'   # one domain of an MDS collection
```

An MDS entry uploaded from `cpinfo_collect.sh` (or any MDS cpinfo holding `/customers/<domain server>/` file sections)
adds `"domains": [{"name": "Domain_A_Server", "collected": true}, ...]` to the MDS map (every domain server the MDS
hosts; `collected` is false when no files of it were collected), and each `domain_server` node carries
`"collected"` and `"summary": {"gateways": 1, "clusters": 0, "findings": 1}` (from that domain's own map).
`?domain=<server>` returns that domain's map, built from its collected files (objects, its own registry for the SIC
check, its logs); 404 for a domain with no collected files.

```json
{"available": true, "kind": "management", "title": "Management sandbox-lab-gaia", "this": "sandbox-lab-gaia",
 "nodes": [{"id": "lab-gw", "name": "lab-gw", "roles": ["cluster_member"], "tier": "gateways",
            "cls": "cluster_member", "ip": "192.168.138.30", "version": "R82", "cluster": "lab-cluster",
            "state": "", "is_global": false, "this": false, "missing": false, "label": "",
            "sic": {"name": "CN=lab-gw,O=sandbox-lab-gaia..9woj3u", "state": "communicating", "error_code": "48",
                    "last_modified": "Mon Dec 7 10:56:25 2026", "state_source": "object",
                    "evidence": {"kind": "ok", "text": "policy installed successfully at 10/12/26 15:06:46",
                                 "source": "/opt/CPsuite-R82/fw1/log/install_policy.elg"},
                    "session_cert": "CN=lab-gw,O=sandbox-lab-gaia..9woj3u"},
            "findings": [{"level": "note", "check": 1, "text": "Stale SIC error code 48 on the object: SIC worked after it was recorded (policy installed successfully at 10/12/26 15:06:46)",
                          "source": "/opt/CPsuite-R82/fw1/log/install_policy.elg"}],
            "members": [], "source": "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"}],
 "edges": [{"from": "lab-cluster", "to": "lab-logserver", "kind": "logs",
            "source": "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"}],
 "findings_count": {"error": 1, "warn": 0, "note": 3},
 "sources": ["/opt/CPsuite-R82/fw1/conf/objects_5_0.C", "/opt/CPshrd-R82/registry/HKLM_registry.data"],
 "notes": []}
```

- `title`: this machine's role and name ("Log server lab-logserver"), or the map kind for MDS and domain maps.
- `kind`: `management` (objects_5_0.C), `gateway` (the gateway's own objects.C, masters file, cphaprob),
  `mds` (an MDS, secondary MDS or MLM; which one comes from the registry PROVIDER-1 `Primary` and `LoginServer`
  keys: primary MDS `Primary [4]1`, secondary `[4]0` with `LoginServer [4]1`, MLM both `[4]0`) or `domain` (a
  `cpinfo -c <domain server>`) or `log_server` (a dedicated log server or SmartEvent server: from its installed
  database `$FWDIR/database/objects.C`, the gateways and clusters that send it logs, as main (`logs`) or backup
  (`backup_logs`) log server, or alerts, and the management that manages it; their other lines are left out). An
  MDS-level map shows the domain servers it hosts (webservices_cmas_ports.conf),
  global objects, and other MDS servers seen in its SIC session cache (`cp_mgmt_<host>`, shown as `mds_server`
  because their type is not in the cpinfo). An MLM's map shows the domain log servers it hosts, each one's domain
  server (from that log server's SIC session cache) and the primary MDS (registry ICAdn / ICAip).
  `vsx`: a VSX capture (a `VSX Information (CTX n)` section or the box's `local.vsall`): the inside of the box, see
  VSX maps below.
- `this`: the machine the cpinfo was taken on (its registry SIC name, else its host name).
- Node `roles` (main one first): `mds`, `secondary_mds`, `mlm`, `mds_server`, `domain_server`, `domain_log_server`,
  `primary_management`, `secondary_management`,
  `smartevent`, `log_server`, `cluster`, `cluster_member`, `gateway`, `copy` (on a dedicated log server's map: a
  `COPY_._._` object the log server keeps, whose role flags are not in the file; the management among them is
  recognised by its `cn=cp_mgmt` SIC name), `other` (an object with SIC that is none of these, such as an OPSEC
  application). Plain hosts are left out. `tier` places it on the map: `mds`,
  `management`, `servers`, `gateways`, `other`. `missing: true` marks a machine that a link names but the cpinfo
  has no object for. `state` is the member's cphaprob state on a gateway map.
- Edge `kind`: `policy` (gets policy from), `logs`, `alerts`, `backup_logs`, `managed_by`, `hosted_on` (a domain
  server or domain log server on its MDS or MLM, a VSX virtual device on its box), `opsec_host`, `wrp` (VSX: a
  virtual system's WRP link to a virtual switch or router; `label` is the WRP name and IP).
- VSX on management and domain maps: a VSX box (`vsx_cluster_netobj`, `vsx_netobj`) and its members have
  `vsx: true`; each virtual device has role `virtual_system`, `vs_bridge`, `virtual_router` or `virtual_switch`,
  `vsid` and `domain` (from the box's `vs_slot_objects`), and a `hosted_on` line to its box; per-member copies
  (`vs_cluster_member`) are not machines, they are listed in the device's `members`. `foreign: true` marks a device
  or box managed in another domain: a device known only from this domain's slots, or, on a domain map of an MDS
  collection, the box found in another domain's objects file (drawn `missing`, `label` "<box>, in <domain>").
- VSX maps (`kind: "vsx"`): nodes `vsx_box` (the box, tier `management`, with `members`), `virtual_switch`,
  `virtual_router` (tier `servers`), `virtual_system`, `vs_bridge` (tier `gateways`), each with `vsid`, `domain`,
  `foreign`, `policy`, `interfaces` `[{dev, ip, mask, vlan}]`, `wrps` `[{dev, peer, to (vsid), ip, mask}]`,
  `routes` `[{dest, mask, dev}]` and `collected` (the entry holds that VS's own capture). Findings: SIC not `Trust`
  in `vsx stat` (error), a virtual system with no policy (warn), configured in local.vsall but not in `vsx stat`
  or the reverse (warn). A VS capture alone has no local.vsall: its devices come from `vsx stat` and `notes` say
  so.
- `sic`: the object's `name` (sic_name), `state` (connection_state), `error_code` and `last_modified` (its
  LastModified time); `state_source` `object` when state or code came from the object; `evidence`
  `{kind, text, source}`, the newest log event about the machine's SIC dated at or after `last_modified`
  (`ok` policy installed, `fail` policy install failed for a SIC reason, `reply` answered a management command,
  `state` SIC state changed to communicating); `registry` (MySICname) on
  the machine itself; `session_cert` when this machine's SIC session cache (`SessionCache_N` folders, the
  certificate names of peers it held SIC sessions with) has that name.
- Findings (`level` error, warn or note), by `check`:
  Both object fields are written only when SIC is set up or reset (not by policy installs, test SIC status or
  outages), so a working machine can keep an old or meaningless code. They are weighed against the logs next to
  the objects file: `install_policy.elg` results and `cpm.elg` gateway replies and state changes, counted only
  when dated at or after the object's LastModified.
  1. A policy install that failed for a SIC reason is the newest such event: error. Otherwise a non-zero
     `sic_error_code`: a note when a later event shows SIC working, else a warning.
  2. `connection_state` is not `communicating`: a warning, or a note when a later event shows SIC working.
     `SIC not set up` (uninitialized, no SIC name) is a note, a warning on a secondary management (HA needs SIC).
  3. A Check Point machine with no SIC name (interoperable devices and objects without Check Point products are
     skipped; SmartLSM profiles get no SIC checks at all).
  On a dedicated log server, checks 1-3 read its copy of the management database and say so in the text.
  4. The SIC name's `O=` is not this management's CA (objects from the Global domain may carry the MDS CA).
  5. The SIC names disagree: registry MySICname vs the object, or registry ICAdn vs the object's CA (errors); on
     the primary management, no session in its SIC session cache with the object's name (a warning, since a cache
     only proves what was seen). Names compare case-insensitively.
  6. A link names a server the cpinfo has no object for.
  7. The cluster members in the objects differ from what cphaprob shows, or a member's policy/log settings differ
     from its cluster's.

## Workflow: profiles

```sh
curl -s http://<server>:4434/api/profiles
curl -s -X POST -H 'Content-Type: application/json' -d '{"name": "tamir", "copy_from": "global"}' \
  http://<server>:4434/api/profiles
```

`copy_from` is any profile: `global`, a personal one, or `default` (the default: an empty profile, built-in
rules only). The copy takes all of that profile's overrides (categories, general info lines, tables, viewers,
facts and CPView sections); afterwards the two are independent. Personal profiles can be renamed
(`PATCH` with `{"name": ...}`) and deleted; `default` is read-only, and `global` can be neither renamed nor
deleted. `GET /api/profiles/<name>/history` lists saved versions and `POST .../restore/<version>` brings one
back as a new version.

## Upload

The body is the file's raw bytes (not multipart), the file name in the query:

```sh
curl -s -X POST --data-binary @gw_cpinfo.info.gz \
  'http://<server>:4434/api/entries?filename=gw_cpinfo.info.gz&nickname=lab-gw&case_number=6-0001'
```

It answers at once (201) with `status: "indexing"`. Poll `GET /api/entries/<eid>` until `status` is `ready`
(sections) and `search_status` is `ready` (search). Accepted: `.info`, `.cpinfo`, `.info.gz`, `.info.tar.gz`,
CPView databases (`CPViewDB.dat`), and a plain `.tar` holding one of those, such as the output of `cpinfo_collect.sh`
(the MDS cpinfo plus `domains.tgz`, whose files are added as sections under their original paths). Anything
else with text in it (a log collection, a zip, a log file) becomes a `collection` entry (see Log collections).

## Log collections

`POST /api/entries/{eid}/attachments?filename=<name>` with the archive's bytes as the raw body adds a log
collection to an entry (a cpinfo or a collection). Any tar, tar.gz, zip, gz or text file. Its kind is detected
from the file name and member names: `smecollect` (SmartEventCollectLogs), `api_data` (`api status -s`),
`da_logs` (`da_cli collect_logs`), `cpm_doctor`, `sho_debug`, `vsec_controller` (`cgcontroller_info.sh`), else
`generic`. `kind=<kind>` forces one and refuses an archive that is not it (400); `host=<name>` overrides the
detected host.

- Nested archives are expanded into `<member>.d/` up to 3 levels, except database exports and backups
  (`upgrade-export*`, `migrate-export*`, `*_backup*.tgz`, `my_trans.tgz`) and members over 300 MB, which are kept
  as they are and listed. A single-file `.gz` member becomes the file without `.gz`. Binary files are skipped.
  Same size limit as uploads (`CPV_MAX_RATIO`), at most 50,000 files.
- Section names: SmartEventCollectLogs under `/SmartEventCollectLogs/<path>` (`/SmartEventCollectLogs/<n>/` from
  the second one); files of the entry's own host at `/<path>`; another host's at `/hosts/<host>/<path>`; an unknown
  host's at `/sources/<n>/<path>`; the CloudGuard Controller's flat files under `CloudGuardController/`. The host
  comes from `.elg` lines (`]@host[`) or `var/log/messages`; a source that names none takes the host of the files
  it shares byte for byte (4 KB or more) with one host. A different file at a path already taken gets `@src<n>`.
- Deduplication: a file byte-identical to one the same host already has (the cpinfo's own first) is not added;
  nor is a log whose lines are a contiguous run of a longer copy of the same log (same base name without `.N` /
  `.gz`). Each source gets a level-1 section `Source <n>: <kind title> <file> (<host>)` listing its counts, every
  file left out and why (`same as <section>`, `lines a-b of <section>`), its empty files and kept nested archives.
- The entry re-indexes (status `indexing`, then `ready`). `attachments` lists each source:
  `{"kind": "api_data", "title": "Management API data", "n": 1, "name": "...", "host": "...", "host_inferred": false,
  "added_at": "...", "files": 22, "bytes": 30000000, "added": 18, "dupes": 4, "dupe_bytes": 21000000,
  "nested_kept": [], "facts": {...}}`.
- `reindex=false` only stores the source (the entry stays `ready` and unchanged). To add several, send all but the
  last that way: the entry re-indexes once, with all of them.
- 409 while the entry is still indexing. `DELETE /api/entries/{eid}/attachments/{n}` removes one and re-indexes
  (400 for `n` 0).

An upload with no cpinfo in it sent with a `case_number` that already has an entry joins that entry as a source
(the entry of the same host when the case has several, else the case's newest cpinfo, else its newest entry; case
numbers compare without spaces or letter case); the answer is that entry with `"joined": true`, and it re-indexes,
after its current index if one is running. A cpinfo never joins. Otherwise it becomes an entry of `kind`
`collection`: its upload is source 0 (`n` 0), its
sections are the sources' files, and its facts (`Type`, `Hostname`, `Version`, `Jumbo take`, `Date`, `Role`, and
`Sources` once there are several) come from them. A binary file with no text in it fails.

## VSX

A cpinfo sees one virtual device (vsenv). A VSX box's captures become one entry, kept by its VS0 capture:

- The tar `cpinfo_collect.sh` makes on a VSX is one upload: VS0's cpinfo plus `vs.tgz`, which holds per VS
  `vs/<id>/cmd/NN.txt` (first line the command, then its output in that VS's context) and `vs/<id>/files/<path>`
  (its own logs and registry). Each command becomes a section `[VS <id> <name>] <command>`, each file
  `/vs/<id>/<path>`; names and types come from the box's `vsx stat`. These parts are listed with `"lean": true` and
  cannot be detached (they are not cpinfos).
- A tar of full cpinfos (one per VS, as older scripts made) is one upload too. Its VS0 cpinfo is the entry, wherever
  it is in the tar.
- A VS capture uploaded on its own stands alone, and moves into the VS0 entry of its box when that is (or was)
  added. It joins when the hostname, the box name and the device list (`vsx stat -l`) match and the two were taken
  within 7 days of each other. Its nickname, case number and note go with it; the box takes the case number if
  it has none.
- A second capture of a VS the box already has stays its own entry, with a note saying so.
- Each part is listed in `attachments` as `{"kind": "vs", "vsid", "name", "type", "filename", "nickname",
  "case_number", "note"}`. Its sections are named `[VS <id> <name>] <title>` and its files `/vs/<id>/<path>`.
- `POST /api/entries/{eid}/vs/{vsid}/detach` takes a part out: it becomes its own entry again (returned) and does
  not join back on its own. The box re-indexes without it.

## Watchdog

If the server stops responding for 30 seconds (setting `CPV_WATCHDOG_SECONDS`, `0` turns it off), it is
restarted automatically, and `watchdog.log` in the data folder records the requests that were running and
where each thread was stuck. `GET /api/health` lists the restarts of the last 7 days, newest first:

```json
{"ok": true, "builtin": "checkpoint", "storage": [],
 "incidents": [{"id": "434a28e1a985", "kind": "hang", "time": "2026-12-04T11:52:55+00:00", "seconds": 30,
                "back_at": "2026-12-04T11:52:59+00:00", "down_s": 34, "exit_code": 1, "uptime_s": 5120,
                "requests": [{"method": "GET", "target": "/api/entries/<eid>/search?q=...&mode=regex", "running_s": 31}],
                "log": "/data/watchdog.log"}]}
```

`kind` is `hang` (stopped responding) or `crash` (ended unexpectedly; `exit_code` says how). `back_at` is
when it answered again (`null` until then). A script that gets no answer, or a connection reset, during
those seconds can retry once the server answers again.

## Endpoint reference

The API tab and `/api/docs` describe each parameter and body; this list is the map.

### Server

| Endpoint | What it does |
|---|---|
| `GET /api/health` | Liveness, where the built-in rules come from, data folder problems, watchdog restarts (last 7 days) |
| `GET /api/usage` | Disk used and number of cpinfos |
| `GET /api/settings` | Server settings a client needs (retention days) |
| `GET /api/actions` | The action log: last lines of `actions.log` (uploads, attaches, indexing, deletes, failures with their reason) and whether debug mode is on |
| `PUT /api/actions/debug` | Debug mode on or off (`{"on": true}`): failures name the file, where the error was raised and a traceback; error answers carry `debug` |

### Library

| Endpoint | What it does |
|---|---|
| `GET /api/entries` | Every cpinfo, newest first; `q` filters |
| `POST /api/entries` | Upload (raw body, `filename` in the query) |
| `GET /api/entries/{eid}` | One cpinfo's record and status |
| `PATCH /api/entries/{eid}` | Change `nickname`, `case_number`, `note`, `keep` |
| `DELETE /api/entries/{eid}` | Delete a cpinfo |
| `POST /api/entries/{eid}/reindex` | Rebuild its index from the stored original |
| `POST /api/entries/{eid}/attachments` | Add a log collection (raw body, `filename`, optional `kind` and `host` in the query); re-indexes |
| `DELETE /api/entries/{eid}/attachments/{n}` | Remove attachment `n` and re-index |
| `POST /api/entries/{eid}/vs/{vsid}/detach` | Take a VSX box's VS capture out into its own entry |
| `POST /api/entries/{eid}/full-index` | Build the optional full index (faster contains and regex search, more disk) |
| `DELETE /api/entries/{eid}/full-index` | Remove the full index |
| `GET /api/entries/{eid}/original` | Download the original file |
| `GET /api/entries/{eid}/extras/{name}` | Download a file that came with the upload (read out of the upload, so one deep in a large archive takes a moment to start) |

### Sections

| Endpoint | What it does |
|---|---|
| `GET /api/entries/{eid}/case` | The entries with the same case number, this one first: `id`, `hostname`, `name`, `type`, `date`, `kind`, `status` |
| `GET /api/mirror/time?a=&b=&line=&offset=` | The line of log `b` at the time of line `line` of log `a` (each `<entry id>:<section id>`), whatever their formats and time zones; `offset`: seconds to add to a's clock. `time`, `line`; `without`: `from` or `to` when that side has no times |
| `GET /api/mirror/diff?a=&b=&numbers=` | Differences between two sections: `blocks` of `[a from, a to, b from, b to]`, lines from 1, `to` not included. `numbers=false` ignores digits. `too_big` over 200,000 lines a side |
| `GET /api/entries/{eid}/tree` | Section tree |
| `GET /api/entries/{eid}/sections/{sid}` | Section record, viewer, table rule |
| `GET /api/entries/{eid}/sections/{sid}/lines` | Lines (`start`, `count` up to 5000) |
| `GET /api/entries/{eid}/sections/{sid}/viewer` | The viewer the profile picks |
| `GET /api/entries/{eid}/sections/{sid}/table` | Section as table blocks |
| `GET /api/entries/{eid}/sections/{sid}/export` | Download the section's text |
| `POST /api/entries/{eid}/sections/{sid}/export` | Send edited text back as a download |
| `GET /api/entries/{eid}/sections/{sid}/download` | Download an embedded file, decoded |
| `GET /api/entries/{eid}/sections/{sid}/sqlite/structure` | Embedded SQLite: tables, views, indices |
| `POST /api/entries/{eid}/sections/{sid}/sqlite/query` | Embedded SQLite: read-only query |

### Search

| Endpoint | What it does |
|---|---|
| `GET /api/entries/{eid}/search` | Search one cpinfo (`word`, `contains`, `regex`) |
| `GET /api/search` | Search several or all cpinfos |

### Rules

| Endpoint | What it does |
|---|---|
| `GET /api/entries/{eid}/general-info` | General info by tab |
| `GET /api/entries/{eid}/categories` | Categories with their section ids |
| `POST /api/entries/{eid}/categories/preview` | Try a category without saving |

### CPView

| Endpoint | What it does |
|---|---|
| `GET /api/entries/{eid}/cpview` | Databases, time range, presets |
| `GET /api/entries/{eid}/cpview/schema` | Tables and columns |
| `GET /api/entries/{eid}/cpview/series` | Points for one chart |
| `GET /api/entries/{eid}/cpview/moment` | Console view: `tables` (comma separated) at `t` (Unix seconds): `at` (the last sample at or before t), `prev`, `next`, and per table `name`, `at`, `columns`, `rows` (enum values resolved) |
| `GET /api/entries/{eid}/cpview/screens` | CPView's menu as the machine shows it, from the entry's `cpview_conf.xml` (`from: cpview_conf.xml`), pruned by machine type (`flags`) and the database: `menus` of `{name, children}` and `{name, view}`. Without the file (`from: tables`) every table is a screen, under menus named by its first word |
| `GET /api/entries/{eid}/cpview/screen` | One screen (`view` from cpview/screens) at `t` (Unix seconds): `at`, `prev`, `next`, `blocks` of `{heading, items}`; an item is `{kind: stat, name, value, hot}` or `{kind: table, columns, rows}` of `{text, hot}` cells, values formatted as CPView prints them; `epoch` marks a time for the browser to show in its zone |

### Objects & policy

| Endpoint | What it does |
|---|---|
| `GET /api/entries/{eid}/policy` | Overview (tables, rulebases, duplicates) |
| `GET /api/entries/{eid}/policy/objects` | Objects of a table |
| `GET /api/entries/{eid}/policy/object` | One object with references both ways |
| `GET /api/entries/{eid}/policy/duplicates` | Objects sharing an IP address |
| `GET /api/entries/{eid}/policy/rulebase` | Rules of a legacy rulebase |
| `GET /api/entries/{eid}/topology` | Topology map: machines, links and SIC findings (`available: false` when none); `?domain=<server>` for one domain of an MDS collection |
| `GET /api/entries/{eid}/sections/{sid}/render` | An `.html` section as a page for a sandboxed frame (its inline script and styles only, no same-origin, links open in a new tab); 404 for other sections |
| `GET /api/entries/{eid}/perf-summary` | Performance tab: `rows` (`group`, `label`, `value`, `status` ok, info, warn or bad, `source` section id) read from the command output, and `checks` (health check and cpm_doctor results, errors first) |
| `GET /api/entries/{eid}/cloudguard` | CloudGuard tab: `controller` (status, counts, starts), `datacenters` (`name`, `type`, `url`, `status`, `since`, `health` ok, bad or unknown, `failures`, `first_failure`, `last_failure`, `last_success`, `failing_since`, `recovered_after`, `reasons`, `errors`, `timeline`), `gateways`, `sources` |
| `GET /api/entries/{eid}/cloudguard/available` | Whether the entry has a data center to report on: `available`, `first_read` (its big log was never read; opening the tab reads it). Never starts a long read |
| `GET /api/entries/{eid}/cloudguard/objects` | CloudGuard data center objects from cmsDump.C, cloudShadowObjectsDump.C, DataCenterQueryObjectsDump.C and CloudApplication.C: per object `key`, `kind` (datacenter, imported, query, application), `name`, `uid`, `type`, `datacenter`, `cloud_id`, `ips`, `props`, `ids` (UIDs, feed IDs, AWS, Azure, GCP and vCenter IDs), `children`, and from cloud_proxy.elg `appearances`, `errors`, `warnings`, `first_seen`, `last_seen`, `last_problem`, `error_types` (`text`, `problem`, `count`, `first`, `last`), `log_ids` (identifiers only the log mentions: `label`, `value`, `count`, `first`, `last`, `how` named or thread; from lines naming just this object, or for a data center its scanner's lines naming no object; at most 5000, `log_ids_more` counts the rest). Secrets are never returned; `available` false when there is nothing to read |
| `GET /api/entries/{eid}/cloudguard/log` | One object's lines in cloud_proxy.elg (`object` = its `key`), oldest first: the newest `limit` (default 2000, at most 5000) matching `problem` (error, warning, problems), `type` (an error type), `how` (named, thread) and `q` (every word, any case, in the line or its trace). Every problem line is kept, of the others the newest 20000. `total` counts all its lines. Each line: `time`, `level`, `logger`, `thread`, `text`, `detail` (its trace), `problem` (error, warning or null), `type`, `how` (named, or thread: its data center's scanner), `sid` and `line` (from 1) to open it |

### Profiles

| Endpoint | What it does |
|---|---|
| `GET /api/profiles` | Profiles with version counts |
| `POST /api/profiles` | New personal profile, empty or a copy of any profile (`name`, `copy_from`) |
| `GET /api/profiles/{name}` | Overrides, effective rules, `version` |
| `PUT /api/profiles/{name}` | Replace all overrides (`base_version` optional) |
| `PATCH /api/profiles/{name}` | Rename a personal profile |
| `DELETE /api/profiles/{name}` | Delete a personal profile |
| `GET /api/profiles/{name}/categories/{category}` | One category: effective and override |
| `PUT /api/profiles/{name}/categories/{category}` | Save one category (`base_version` optional) |
| `DELETE /api/profiles/{name}/categories/{category}` | Remove one category override |
| `PUT /api/profiles/{name}/general-info/hidden` | Hide or show one General info line |
| `GET /api/profiles/{name}/cpview/{section}` | One user-defined CPView section |
| `PUT /api/profiles/{name}/cpview/{section}` | Save a user-defined CPView section (`base_version` optional) |
| `DELETE /api/profiles/{name}/cpview/{section}` | Remove a user-defined CPView section |
| `POST /api/profiles/{name}/cpview-starter` | Add back missing starter CPView sections |
| `GET /api/profiles/{name}/history` | Saved versions |
| `POST /api/profiles/{name}/restore/{version}` | Restore an old version (as a new one) |
| `POST /api/profiles/{name}/import` | Replace overrides with DiagnosticsView .user.xml files |
| `GET /api/profiles/{name}/export` | Overrides as .user.xml files in a zip |

### Shares

| Endpoint | What it does |
|---|---|
| `POST /api/shares` | Short link that reopens a cpinfo in a page state |
| `GET /api/shares/{code}` | What a share link points to |
